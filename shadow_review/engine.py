"""Engine – single-shot review orchestration for shadow_review."""
import random
import time

from . import analysis, verify, actions
from .model import GatewayError


def process(cfg, db, client, change, api_key=None):
    """Process a single change through the review pipeline.

    Returns the job dict (possibly updated).  Never loops or sleeps.
    """
    # ── 1. Snapshot ──────────────────────────────────────────────
    if not isinstance(change, int) or isinstance(change, bool) or change <= 0:
        raise ValueError("change must be int > 0")
    snap = client.snapshot(change)
    if snap is None:
        raise ValueError(f"snapshot unavailable for change {change}")
    if snap.get("project") != cfg["project"]:
        raise ValueError("project mismatch")
    if snap.get("change") != change:
        raise ValueError("change mismatch")

    # ── 2. Route ─────────────────────────────────────────────────
    uploader = snap.get("uploader_id")
    route = "EXEMPT" if (
        isinstance(uploader, int) and not isinstance(uploader, bool) and uploader > 0
        and uploader in cfg.get("exempt_ids", [])
    ) else "STANDARD"

    # ── 3. Observe / create job ──────────────────────────────────
    job = db.observe(snap, route, cfg)
    jid = job["id"]

    # ── 4. Terminal / non-actionable states ──────────────────────
    terminal = {
        "PAUSED", "CLOSED", "SUPERSEDED", "SHADOW_DONE",
        "APPROVED", "HOLD", "HUMAN_REVIEW", "MERGED",
    }
    if job["state"] in terminal or snap.get("wip"):
        return job

    # ── 5. UNKNOWN / MERGING – reconcile only ────────────────────
    if job["state"] in ("UNKNOWN", "MERGING"):
        if cfg.get("mode") == "live" and cfg.get("db") not in (None, "", ":memory:"):
            new_state = actions.execute(cfg, db, client, job, snap)
            job["state"] = new_state
            job = db.save(job)
        return job

    # ── 6. Effective policy (deploy cap ∩ db policy) ─────────────
    pol = db.policy()
    pv = pol.get("policy_version", 1)
    eff = dict(cfg)
    eff["auto_merge"] = cfg.get("auto_merge", False) and pol.get("auto_merge", True)
    eff["writeback"] = cfg.get("writeback", False) and pol.get("writeback", True)
    eff["policy_version"] = pv

    # ── 7. Checks with CAS-safe save callback ────────────────────
    checks = job.get("checks") or {}
    if "deadline" not in checks:
        checks["deadline"] = job["deadline"]

    if db.taken(change):
        return job

    def _save_checks(cks):
        nonlocal job, checks
        checks = cks
        job["checks"] = cks
        job = db.save(job)

    eff["_save_checks"] = _save_checks

    # ── 8. Deadline guard ────────────────────────────────────────
    now = time.time()
    if now >= checks["deadline"]:
        result = analysis.fallback(eff, snap, checks, "deadline")
        for f in result.get("findings", []):
            f.pop("quote", None)
        job["result"] = result
        if eff.get("mode") == "shadow":
            job["state"] = "SHADOW_DONE"
        else:
            job["state"] = "HUMAN_REVIEW"
        job = db.save(job)
        return job

    # ── 9. Model assessment (STANDARD only) ──────────────────────
    if route == "STANDARD":
        cooldown_until = db.cooldown()
        if cooldown_until and now < cooldown_until:
            job["state"] = "WAITING_MODEL"
            job = db.save(job)
            return job
        if job.get("retry_at") and now < job["retry_at"]:
            job["state"] = "RETRYING"
            job = db.save(job)
            return job

        if job.get("result") and job["state"] in ("WAITING_CI", "REVIEWING") and not eff.get("context_dir"):
            result = job["result"]
        else:
            job["state"] = "REVIEWING"
            job["checks"] = checks
            job = db.save(job)
            try:
                result = analysis.assess(eff, snap, checks, api_key=api_key)
            except GatewayError as exc:
                kind = getattr(exc, "kind", None)
                if kind in ("rate", "temporary"):
                    attempts = job.get("attempts", 0) + 1
                    job["attempts"] = attempts
                    retry_after = getattr(exc, "retry_after", 0) or 0
                    exc_now = time.time()
                    interval = max(
                        retry_after,
                        min(300, 10 * 2 ** (attempts - 1) + random.uniform(0, 2)),
                    )
                    if kind == "rate":
                        db.cooldown(until=exc_now + interval)
                    if attempts <= eff.get("max_retries", 3) and (exc_now + interval) < checks["deadline"]:
                        job["retry_at"] = exc_now + interval
                        job["checks"] = checks
                        job["state"] = "WAITING_MODEL" if kind == "rate" else "RETRYING"
                        job = db.save(job)
                        return job
                    # exhausted retries or past deadline
                    result = analysis.fallback(eff, snap, checks, kind)
                else:
                    result = analysis.fallback(eff, snap, checks, "unrecoverable")
            else:
                job["checks"] = checks
    else:
        # EXEMPT – skip model
        result = {"verdict": None, "risk": "LOW", "findings": [], "reasons": []}

    # ── 10. Post-model deadline check ────────────────────────────
    if time.time() >= checks["deadline"]:
        result = analysis.fallback(eff, snap, checks, "deadline")

    # ── 11. Verify ───────────────────────────────────────────────
    v = verify.verify(eff, snap)
    result["ci_ok"] = v.get("ok") is True

    # ── 12. Eligibility ──────────────────────────────────────────
    for f in result.get("findings", []):
        f.pop("quote", None)
    job["result"] = result
    result["would_submit"] = actions.eligible(eff, job, snap) and time.time() < checks["deadline"]

    # ── 13. Persist result ───────────────────────────────────────
    job["result"] = result
    job["checks"] = checks

    # ── 14. CI pending gate ──────────────────────────────────────
    if v.get("pending") and result.get("verdict") in (None, "PASS") and db.current(jid) and time.time() < checks["deadline"]:
        job["state"] = "WAITING_CI"
        job = db.save(job)
        return job

    # ── 15. Shadow mode ──────────────────────────────────────────
    if eff.get("mode") == "shadow":
        job["state"] = "SHADOW_DONE"
        job = db.save(job)
        return job

    # ── 16. Live – execute actions ───────────────────────────────
    if not eff.get("writeback"):
        job["state"] = "SHADOW_DONE"
        job = db.save(job)
        return job

    if not db.current(jid):
        job["state"] = "HUMAN_REVIEW"
        job = db.save(job)
        return job

    # Persist result/checks before actions
    job["result"] = result
    job["checks"] = checks
    job = db.save(job)

    new_state = actions.execute(eff, db, client, job, snap)
    job["state"] = new_state
    job = db.save(job)

    # Auto-takeover for HUMAN_REVIEW if not already taken
    if job["state"] == "HUMAN_REVIEW" and not db.taken(snap.get("change", change)):
        try:
            db.control(jid, "takeover", job.get("version", 1),
                       f"auto-{jid}-stable", "engine", "auto takeover")
        except ValueError:
            pass

    return db.get(jid)
