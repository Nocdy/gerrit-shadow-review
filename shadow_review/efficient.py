"""Conservative batch review for the slow model profile."""

import hashlib
import json

from . import analysis as a, compact, model

_SCHEMA = "slow_review_v1"
_MAX_RETRIES = 3


def _sha256(*parts):
    h = hashlib.sha256()
    for p in parts:
        h.update(str(p).encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def _fp(cfg, snap, checks):
    base = _sha256(
        a._fingerprint(cfg, snap, checks), _SCHEMA,
        compact.system("main"), compact.system("independent"),
        cfg.get("batch_files", 3), cfg.get("batch_bytes", 8192),
        cfg.get("model_output_tokens", 384),
        cfg.get("model_stream", False),
        cfg.get("model_timeout_seconds", 480),
    )
    if cfg.get('_context_key'):
        return _sha256(base, cfg['_context_key'])
    return base


def _group(snap, cfg):
    lines = snap.get("lines", {})
    bf = cfg.get("batch_files", 3)
    bb = cfg.get("batch_bytes", 8192)
    groups, cur, cb = [], [], 0
    for p in sorted(lines):
        g = {"lines": {p: lines[p]}}
        sz = len(compact.user(g).encode("utf-8"))
        if cur and (len(cur) >= bf or cb + sz > bb):
            groups.append(cur)
            cur, cb = [], 0
        cur.append(p)
        cb += sz
    if cur:
        groups.append(cur)
    return groups


def _plan(groups):
    return [f"{i}:{r}" for i in range(len(groups)) for r in ("main", "independent")]


def _payload(cfg, i, gl):
    p = {"lines": gl}
    if '_context_groups' in cfg:
        p["context"] = cfg['_context_groups'][i]
    return p


def _recompute_tokens(cfg, checks, gl_map):
    otb = cfg.get("model_output_tokens", 384)
    total = 0
    for key, count in checks.get("attempts", {}).items():
        role = key.split(":")[1]
        idx = int(key.split(":")[0])
        gl = gl_map.get(str(idx), {})
        inp = len(compact.system(role).encode("utf-8")) + len(compact.user(_payload(cfg, idx, gl)).encode("utf-8")) + 256
        total += count * (inp + otb)
    return total


def _valid_finding(f, gl):
    if not isinstance(f, dict):
        return False
    if set(f.keys()) != {"path", "line", "kind", "severity"}:
        return False
    if not isinstance(f["path"], str) or not isinstance(f["kind"], str):
        return False
    if f["path"] not in gl:
        return False
    ln = f["line"]
    if isinstance(ln, bool) or not isinstance(ln, int):
        return False
    if ln <= 0:
        return False
    if str(ln) not in gl[f["path"]]:
        return False
    if f["kind"] not in compact.KINDS:
        return False
    if f["severity"] not in ("P0", "P1", "P2", "P3"):
        return False
    return True


def _valid_batch(b, gl):
    if not isinstance(b, list):
        return False
    return all(_valid_finding(f, gl) for f in b)


def _validate_checks(checks, fp, pk, gl):
    if checks.get("fingerprint") != fp:
        return False
    batches = checks.get("batches")
    if not isinstance(batches, dict):
        return False
    att = checks.get("attempts")
    if not isinstance(att, dict):
        return False
    # batches keys must be exactly the first N items of pk
    batch_keys = set(batches.keys())
    plan_set = set(pk)
    if not batch_keys.issubset(plan_set):
        return False
    prefix = []
    for k in pk:
        if k in batch_keys:
            prefix.append(k)
        else:
            break
    if batch_keys != set(prefix):
        return False
    # attempts keys must equal batches keys or have exactly one extra (next retry)
    att_keys = set(att.keys())
    if not att_keys.issubset(plan_set):
        return False
    extra = att_keys - batch_keys
    if len(extra) > 1:
        return False
    if len(extra) == 1:
        retry_key = next(iter(extra))
        retry_idx = pk.index(retry_key)
        if retry_idx != len(prefix):
            return False
    # every batch key must have an attempts entry
    for k in batch_keys:
        if k not in att:
            return False
    # each attempt must be true integer 1..4
    for k in att:
        v = att[k]
        if isinstance(v, bool) or not isinstance(v, int) or v < 1 or v > 4:
            return False
    # tokens must be positive when any attempt has been made
    if sum(att.values()) > 0:
        tokens = checks.get("tokens")
        if not isinstance(tokens, int) or isinstance(tokens, bool) or tokens <= 0:
            return False
    # each batch must be valid
    for k in batches:
        if not _valid_batch(batches[k], gl.get(k.split(":")[0], {})):
            return False
    # calls must equal sum of attempts
    calls = checks.get("calls")
    if not isinstance(calls, int) or isinstance(calls, bool) or calls < 0:
        return False
    if calls != sum(att.values()):
        return False
    tokens = checks.get("tokens")
    if not isinstance(tokens, int) or isinstance(tokens, bool) or tokens < 0:
        return False
    return True


def _collect(checks, groups):
    findings = []
    for i, g in enumerate(groups):
        for role in ("main", "independent"):
            b = checks.get("batches", {}).get(f"{i}:{role}", [])
            for f in b:
                findings.append({
                    "path": f["path"], "line": f["line"],
                    "kind": f["kind"], "severity": f["severity"],
                    "rule_id": "TECH_REVIEW",
                    "explanation": compact.describe(f["kind"])[0],
                    "suggestion": compact.describe(f["kind"])[1],
                })
    return findings


def _dedup(findings):
    best = {}
    for f in findings:
        k = (f["path"], f["line"], f["kind"])
        if k not in best or f["severity"] < best[k]["severity"]:
            best[k] = f
    return list(best.values())


def _divergence(checks, groups):
    reasons = []
    for i in range(len(groups)):
        m = _dedup(checks.get("batches", {}).get(f"{i}:main", []))
        ind = _dedup(checks.get("batches", {}).get(f"{i}:independent", []))
        ms = {(f["path"], f["line"], f["kind"]) for f in m}
        is_ = {(f["path"], f["line"], f["kind"]) for f in ind}
        if ms != is_:
            reasons.append("main/independent divergence")
        else:
            md = {(f["path"], f["line"], f["kind"]): f["severity"] for f in m}
            id_ = {(f["path"], f["line"], f["kind"]): f["severity"] for f in ind}
            if md != id_:
                reasons.append("severity divergence")
    return reasons


def _budget(checks, cfg):
    mc = cfg.get("max_calls", 10)
    mt = cfg.get("max_tokens", 80000)
    mr = cfg.get("max_retries", _MAX_RETRIES)
    calls = checks.get("calls", 0)
    tokens = checks.get("tokens", 0)
    if calls >= mc:
        return False
    if tokens >= mt:
        return False
    return True


def _unit_ok(checks, key, cfg):
    mr = cfg.get("max_retries", _MAX_RETRIES)
    att = checks.get("attempts", {}).get(key, 0)
    return att < 1 + mr


def assess(cfg, snap, checks, api_key=None):
    lf = a._run_local_checks(snap)
    vr = a._check_snap_valid(cfg, snap)
    if vr:
        if a._has_blocking_local(lf):
            return a._build_result("HOLD", "HIGH", lf, ["deterministic blocking local rule", "local blocker, model skipped"] + vr)
        return a._build_result("ESCALATE", "HIGH", lf, vr)
    expired = not a._check_deadline(checks)
    if a._has_blocking_local(lf):
        fp = _fp(cfg, snap, checks)
        groups = _group(snap, cfg)
        pk = _plan(groups)
        gl_map = {str(i): {p: snap["lines"].get(p, {}) for p in g} for i, g in enumerate(groups)}
        hist = []
        if _validate_checks(checks, fp, pk, gl_map):
            hist = _dedup(_collect(checks, groups))
        return a._build_result("HOLD", "HIGH", lf + hist, ["deterministic blocking local rule", "local blocker, model skipped"])
    if expired:
        return fallback(cfg, snap, checks, "deadline expired")
    groups = _group(snap, cfg)
    if not groups:
        return a._build_result("ESCALATE", "HIGH", lf, ["no reviewable content"])
    for i, g in enumerate(groups):
        gl = {p: snap["lines"][p] for p in g}
        sz = len(compact.user(_payload(cfg, i, gl)).encode("utf-8"))
        if sz > cfg.get("batch_bytes", 8192):
            return a._build_result("ESCALATE", "HIGH", lf, ["single file exceeds batch limit"])
    fp = _fp(cfg, snap, checks)
    pk = _plan(groups)
    gl_map = {str(i): {p: snap["lines"].get(p, {}) for p in g} for i, g in enumerate(groups)}
    has_progress = any(k in checks for k in ("fingerprint", "batches", "attempts", "calls", "tokens"))
    if has_progress:
        if not _validate_checks(checks, fp, pk, gl_map):
            return fallback(cfg, snap, checks, "corrupted checkpoint state")
        if '_context_groups' in cfg and _recompute_tokens(cfg, checks, gl_map) != checks.get("tokens", 0):
            return a._build_result("ESCALATE", "HIGH", lf, ["invalid context token count"])
        if checks.get("tokens", 0) > cfg.get("max_tokens", 80000) or checks.get("calls", 0) > cfg.get("max_calls", 10):
            return fallback(cfg, snap, checks, "budget exhausted")
    else:
        checks["fingerprint"] = fp
        checks["batches"] = {}
        checks["attempts"] = {}
        checks["calls"] = 0
        checks["tokens"] = 0
    for i, g in enumerate(groups):
        gl = gl_map[str(i)]
        for role in ("main", "independent"):
            key = f"{i}:{role}"
            if key in checks.get("batches", {}):
                continue
            if not a._check_deadline(checks):
                return fallback(cfg, snap, checks, "deadline expired")
            if not _budget(checks, cfg):
                return fallback(cfg, snap, checks, "budget exhausted")
            if not _unit_ok(checks, key, cfg):
                return fallback(cfg, snap, checks, "retry limit exceeded")
            inp = len(compact.system(role).encode("utf-8")) + len(compact.user(_payload(cfg, i, gl)).encode("utf-8")) + 256
            otb = cfg.get("model_output_tokens", 384)
            if checks.get("tokens", 0) + inp + otb > cfg.get("max_tokens", 80000):
                return fallback(cfg, snap, checks, "token budget exceeded")
            checks["calls"] = checks.get("calls", 0) + 1
            checks["tokens"] = checks.get("tokens", 0) + inp + otb
            checks.setdefault("attempts", {})[key] = checks["attempts"].get(key, 0) + 1
            a._save_checks(cfg, checks)
            try:
                result = model.review(
                    snapshot=_payload(cfg, i, gl), replay=None,
                    model_url=cfg["model_url"], model_name=cfg["model_name"],
                    api_key=api_key, review_role=role,
                    max_output_tokens=otb, compact_mode=True,
                    stream=cfg.get("model_stream", False),
                    timeout_seconds=cfg.get("model_timeout_seconds", 480),
                    deadline=checks.get("deadline"),
                )
            except model.GatewayError:
                raise
            except Exception:
                return fallback(cfg, snap, checks, "model call failed")
            if not a._check_deadline(checks):
                return fallback(cfg, snap, checks, "deadline expired")
            if not isinstance(result, dict) or result.get("complete") is not True:
                return fallback(cfg, snap, checks, "model returned incomplete")
            raw = result.get("findings")
            if not isinstance(raw, list):
                return fallback(cfg, snap, checks, "model returned invalid findings")
            if not all(_valid_finding(f, gl) for f in raw):
                return fallback(cfg, snap, checks, "model returned invalid finding")
            checks.setdefault("batches", {})[key] = raw
            a._save_checks(cfg, checks)
    if not a._check_deadline(checks):
        return fallback(cfg, snap, checks, "deadline expired")
    if not all(k in checks.get("batches", {}) for k in pk):
        return fallback(cfg, snap, checks, "incomplete review")
    fd = _dedup(_collect(checks, groups))
    div = _divergence(checks, groups)
    all_f = lf + fd
    if all_f or div:
        reasons = list(div)
        if fd:
            reasons.append("model findings present")
        return a._build_result("ESCALATE", "HIGH", all_f, reasons)
    return a._build_result("PASS", "LOW", [], [])


def fallback(cfg, snap, checks, reason):
    lf = a._run_local_checks(snap)
    vr = a._check_snap_valid(cfg, snap)
    if vr:
        if a._has_blocking_local(lf):
            return a._build_result("HOLD", "HIGH", lf, ["deterministic blocking local rule", "local blocker, model skipped"] + vr)
        return a._build_result("ESCALATE", "HIGH", lf, vr)
    groups = _group(snap, cfg)
    fp = _fp(cfg, snap, checks)
    pk = _plan(groups)
    gl_map = {str(i): {p: snap["lines"].get(p, {}) for p in g} for i, g in enumerate(groups)}
    fd = []
    if _validate_checks(checks, fp, pk, gl_map):
        fd = _dedup(_collect(checks, groups))
    all_f = lf + fd
    if a._has_blocking_local(lf):
        return a._build_result("HOLD", "HIGH", all_f, [reason])
    return a._build_result("ESCALATE", "HIGH", all_f, [reason])
