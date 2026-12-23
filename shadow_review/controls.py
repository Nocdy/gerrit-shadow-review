"""Controls mixin for Ledger — control and configure actions."""
import hashlib
import json
import time

_ACTIONS = frozenset({
    "takeover", "release", "retry", "explain",
    "PASS", "HOLD", "ESCALATE",
})
_VERDICT_ACTIONS = frozenset({"PASS", "HOLD", "ESCALATE"})
_REQUEUE_BLOCKED = frozenset({"UNKNOWN", "MERGING", "MERGED"})


class Controls:
    """Mixin providing control() and configure(). Ledger inherits this."""

    # ------------------------------------------------------------------ control
    def control(self, id, action, version, request_id, actor, reason):
        # --- strict type checks ---
        for name, val in [("id", id), ("action", action),
                          ("request_id", request_id), ("actor", actor),
                          ("reason", reason)]:
            if not isinstance(val, str) or not val.strip() or len(val) > 512:
                raise ValueError(f"{name} must be a non-empty short string")
        if action not in _ACTIONS:
            raise ValueError(f"invalid action: {action}")
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError("version must be a positive integer")

        req_key = f"req:{request_id}"

        with self.tx():
            # --- request dedup ---
            existing = self.meta(req_key)
            if existing is not None:
                digest = hashlib.sha256(json.dumps(
                    {"id": id, "action": action, "actor": actor,
                     "version": version, "reason": reason},
                    sort_keys=True,
                ).encode()).hexdigest()
                if existing.get("digest") == digest:
                    return existing["receipt"]
                raise ValueError("request_id conflict")

            job = self.get(id)
            if job is None:
                raise ValueError(f"job {id} not found")

            # --- version conflict ---
            if job["version"] != version:
                raise ValueError("version conflict")

            # --- action-specific guards ---
            if action in _VERDICT_ACTIONS:
                if job.get("mode") == "live":
                    raise ValueError("verdict actions forbidden in live mode")
                if job.get("human") is not None:
                    raise ValueError("human verdict already locked")
                if job.get("route") != "EXEMPT" and job.get("state") not in (
                    "SHADOW_DONE", "HOLD", "HUMAN_REVIEW",
                ):
                    raise ValueError("verdict requires completed analysis or EXEMPT")
                job["human"] = action
            elif action == "explain":
                if not job.get("result"):
                    raise ValueError("explain requires non-empty result")
                if job.get("mode") != "live" and job.get("human") is None:
                    raise ValueError("non-live explain requires a locked verdict")
            elif action == "takeover":
                if self.latest(job["change"])["id"] != id:
                    raise ValueError("not the latest job for this change")
                self.put_meta(f"taken:{job['change']}", True)
                job["taken"] = True
            elif action == "release":
                if self.latest(job["change"])["id"] != id:
                    raise ValueError("not the latest job for this change")
                if not self.meta(f"taken:{job['change']}"):
                    raise ValueError("job is not currently taken over")
                if job["state"] in _REQUEUE_BLOCKED:
                    raise ValueError(f"cannot release state {job['state']}")
                pending = self.conn.execute(
                    "SELECT 1 FROM gr_intents WHERE jid=? AND status!='ACK' LIMIT 1",
                    (id,),
                ).fetchone()
                if pending:
                    raise ValueError("pending write intent exists")
                self.put_meta(f"taken:{job['change']}", False)
                job["taken"] = False
                job["state"] = "REQUEUE"
            elif action == "retry":
                if self.latest(job["change"])["id"] != id:
                    raise ValueError("not the latest job for this change")
                if job["state"] in _REQUEUE_BLOCKED:
                    raise ValueError(f"cannot retry state {job['state']}")
                if job["state"] in ("PAUSED", "CLOSED", "SUPERSEDED", "REQUEUE"):
                    raise ValueError(f"cannot retry state {job['state']}")
                if job.get("taken"):
                    raise ValueError("cannot retry while taken over")
                pending = self.conn.execute(
                    "SELECT 1 FROM gr_intents WHERE jid=? AND status!='ACK' LIMIT 1",
                    (id,),
                ).fetchone()
                if pending:
                    raise ValueError("pending write intent exists")
                job["state"] = "REQUEUE"

            # --- common updates ---
            job["version"] = version + 1
            job["updated"] = time.time()
            self.write(job, action)

            receipt = {"ok": True, "id": id, "action": action,
                       "version": job["version"]}
            digest = hashlib.sha256(json.dumps(
                {"id": id, "action": action, "actor": actor,
                 "version": version, "reason": reason},
                sort_keys=True,
            ).encode()).hexdigest()
            self.put_meta(req_key, {
                "digest": digest, "receipt": receipt,
            })
            return receipt

    # --------------------------------------------------------------- configure
    def configure(self, changes, version, actor):
        if not isinstance(changes, dict) or not changes:
            raise ValueError("changes must be a non-empty dict")
        if not isinstance(actor, str) or not actor:
            raise ValueError("actor must be a non-empty string")
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError("version must be a positive integer")

        allowed = {"auto_merge", "writeback"}
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"unknown fields: {unknown}")
        for k, v in changes.items():
            if not isinstance(v, bool):
                raise ValueError(f"{k} must be bool")

        with self.tx():
            pol = self.policy()
            if pol.get("policy_version") != version:
                raise ValueError("policy version conflict")

            merged = dict(pol)
            merged.update(changes)
            merged["policy_version"] = version + 1
            self.put_meta("policy", merged)
            return merged
