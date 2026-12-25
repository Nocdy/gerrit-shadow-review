"""shadow_review/console.py — HTTP console for shadow review."""
import hmac
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

from . import views, compact
from .ledger import Ledger

_PAGE_BYTES = views.PAGE.encode("utf-8")
_MAX_BODY = 16 * 1024
_PAGE_SIZE = 20
_ACTIONS = {"takeover", "release", "retry", "explain", "PASS", "HOLD", "ESCALATE"}
_PUBLIC = (
    "id", "project", "change", "patch_set", "revision_sha", "base_sha",
    "branch", "uploader_id", "generation", "version", "requirement_id",
    "build_branch", "taken", "created", "updated", "state", "route", "human",
)
_RESULT_KEYS = ("verdict", "risk", "ci_ok", "would_submit")
_ROUTE_RE = re.compile(
    r"^/api/reviews/(?P<id>[^/]+)(?:/(?P<sub>actions))?$"
)


def _const_eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def _project_of(job: dict, cfg: dict) -> bool:
    return job.get("project") == cfg["project"]


def _is_blind(job: dict) -> bool:
    if job.get("mode") == "live":
        return False
    return job.get("human") is None


def _public_view(job: dict, blind: bool) -> dict:
    out = {k: job.get(k) for k in _PUBLIC}
    if blind:
        out["state"] = "BLIND"
    return out


def _detail_view(job: dict, blind: bool) -> dict:
    out = _public_view(job, blind)
    if not blind:
        res = job.get("result")
        if res:
            out["result"] = {k: res.get(k) for k in _RESULT_KEYS}
            cs = res.get("context_summary")
            if isinstance(cs, dict):
                _cs_out = {}
                for _k in ("groups", "nodes", "bytes"):
                    _v = cs.get(_k)
                    if type(_v) is int:
                        _cs_out[_k] = _v
                    else:
                        _cs_out[_k] = 0
                _gates_raw = cs.get("gates")
                _allowed_gates = {"ambiguous", "unresolved", "truncated", "dynamic", "sensitive", "depth_limit", "no_anchor", "risk_pattern", "xml_change", "removed_lines"}
                if isinstance(_gates_raw, list):
                    _cs_out["gates"] = [g for g in _gates_raw if isinstance(g, str) and g in _allowed_gates]
                else:
                    _cs_out["gates"] = []
                out["result"]["context_summary"] = _cs_out
            findings = res.get("findings") or []
            out["result"]["findings"] = [
                {"path": f.get("path", ""), "line": f.get("line"), "severity": f.get("severity", ""), **({"kind": f["kind"], "explanation": compact.describe(f["kind"])[0], "suggestion": compact.describe(f["kind"])[1]} if isinstance(f.get("kind"), str) and f["kind"] in compact.KINDS else {})}
                for f in findings if isinstance(f, dict)
            ]
    return out


def _overview(db: Ledger, cfg: dict) -> dict:
    jobs = [j for j in db.list_jobs() if _project_of(j, cfg)]
    total = len(jobs)
    blind = sum(1 for j in jobs if _is_blind(j))
    locked = [j for j in jobs if j.get("human") is not None]
    locked_n = len(locked)
    std_locked = [j for j in locked if j.get("route") == "STANDARD" and (j.get("result") or {}).get("verdict") in ("PASS", "HOLD", "ESCALATE")]
    exempt_locked = [j for j in locked if j.get("route") == "EXEMPT"]
    tech_pass = [j for j in std_locked if (j.get("result") or {}).get("verdict") == "PASS"]
    would_sub = [j for j in std_locked if (j.get("result") or {}).get("would_submit")]
    merged = [j for j in locked if j.get("state") == "MERGED"]
    disagree = [
        j for j in std_locked
        if (j.get("result") or {}).get("verdict") != j.get("human")
        and (j.get("result") or {}).get("verdict") is not None
        and j.get("human") is not None
    ]
    fr_num = sum(1 for j in would_sub if j.get("human") == "HOLD")
    fr_den = len(would_sub)
    fh_pool = [j for j in std_locked if j.get("human") == "PASS"]
    fh_num = sum(1 for j in fh_pool if (j.get("result") or {}).get("verdict") == "HOLD")
    fh_den = len(fh_pool)
    return {
        "total": total,
        "blind": blind,
        "locked": locked_n,
        "standard": len(std_locked),
        "exempt": len(exempt_locked),
        "technical_pass": len(tech_pass),
        "would_submit": len(would_sub),
        "merged": len(merged),
        "disagree": len(disagree),
        "false_release": {"num": fr_num, "den": fr_den},
        "false_hold": {"num": fh_num, "den": fh_den},
    }


def _policy_view(db: Ledger, cfg: dict, role: str) -> dict:
    pol = db.policy()
    cfg_am = cfg.get("auto_merge", False)
    cfg_wb = cfg.get("writeback", False)
    db_am = pol.get("auto_merge")
    db_wb = pol.get("writeback")
    auto_merge = cfg_am and (db_am if db_am is not None else cfg_am)
    writeback = cfg_wb and (db_wb if db_wb is not None else cfg_wb)
    return {
        "project": cfg["project"],
        "role": role,
        "mode": cfg.get("mode", "shadow"),
        "policy_version": pol.get("policy_version", 1),
        "auto_merge": auto_merge,
        "writeback": writeback,
        "allow_branches": cfg.get("allow_branches", []),
        "deny_branches": cfg.get("deny_branches", []),
        "exempt_ids": cfg.get("exempt_ids", []),
        "verify_type": cfg.get("verify_type", "ci"),
    }


def _make_handler(cfg: dict, db: Ledger, admin_tok: str, viewer_tok: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj):
            self._send(code, json.dumps(obj).encode())

        def _err(self, code: int, msg: str):
            self._json(code, {"error": msg})

        def _auth(self):
            hdr = self.headers.get("Authorization", "")
            if not hdr.startswith("Bearer "):
                return None
            tok = hdr[7:]
            if _const_eq(tok, admin_tok):
                return "admin"
            if _const_eq(tok, viewer_tok):
                return "viewer"
            return None

        def _read_body(self):
            ct = self.headers.get("Content-Type", "")
            if "application/json" not in ct:
                self._err(415, "UNSUPPORTED_MEDIA_TYPE")
                return None
            cl_raw = self.headers.get("Content-Length")
            if cl_raw is None:
                self._err(400, "BAD_REQUEST")
                return None
            try:
                cl = int(cl_raw)
            except (ValueError, TypeError):
                self._err(400, "BAD_REQUEST")
                return None
            if cl < 0:
                self._err(400, "BAD_REQUEST")
                return None
            if cl > _MAX_BODY:
                self._err(413, "PAYLOAD_TOO_LARGE")
                return None
            raw = self.rfile.read(cl)
            try:
                obj = json.loads(raw)
            except Exception:
                self._err(400, "BAD_REQUEST")
                return None
            if not isinstance(obj, dict):
                self._err(400, "BAD_REQUEST")
                return None
            return obj

        def _find_job(self, jid: str):
            job = db.get(jid)
            if job is None or not _project_of(job, cfg):
                return None
            return job

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/":
                self._send(200, _PAGE_BYTES, "text/html; charset=utf-8")
                return

            role = self._auth()
            if role is None:
                self._err(401, "UNAUTHORIZED")
                return

            if path == "/api/reviews":
                page_raw = qs.get("page", ["1"])[0]
                try:
                    page = int(page_raw)
                except (ValueError, TypeError):
                    self._err(400, "BAD_REQUEST")
                    return
                if page < 1:
                    self._err(400, "BAD_REQUEST")
                    return
                state_f = qs.get("state", [""])[0]
                q = qs.get("q", [""])[0]
                jobs = [j for j in db.list_jobs() if _project_of(j, cfg)]
                jobs.sort(key=lambda j: j.get("created", 0), reverse=True)
                if state_f:
                    jobs = [j for j in jobs if _public_view(j, _is_blind(j)).get("state") == state_f]
                if q:
                    ql = q.lower()
                    jobs = [
                        j for j in jobs
                        if ql in str(j.get("change", "")).lower()
                        or ql in str(j.get("project", "")).lower()
                        or ql in str(j.get("requirement_id", "")).lower()
                    ]
                total = len(jobs)
                start = (page - 1) * _PAGE_SIZE
                items = [_public_view(j, _is_blind(j)) for j in jobs[start:start + _PAGE_SIZE]]
                self._json(200, {"items": items, "total": total, "page": page})
                return

            m = _ROUTE_RE.match(path)
            if m:
                jid = m.group("id")
                sub = m.group("sub")
                job = self._find_job(jid)
                if job is None:
                    self._err(404, "NOT_FOUND")
                    return
                if sub is None:
                    blind = _is_blind(job)
                    self._json(200, _detail_view(job, blind))
                elif sub == "actions":
                    self._err(405, "METHOD_NOT_ALLOWED")
                return

            if path == "/api/policy":
                self._json(200, _policy_view(db, cfg, role))
                return

            if path == "/api/overview":
                self._json(200, _overview(db, cfg))
                return

            self._err(404, "NOT_FOUND")

        def do_POST(self):
            role = self._auth()
            if role is None:
                self._err(401, "UNAUTHORIZED")
                return
            if role != "admin":
                self._err(403, "FORBIDDEN")
                return

            parsed = urlparse(self.path)
            m = _ROUTE_RE.match(parsed.path)
            if not m or m.group("sub") != "actions":
                self._err(404, "NOT_FOUND")
                return

            jid = m.group("id")
            job = self._find_job(jid)
            if job is None:
                self._err(404, "NOT_FOUND")
                return

            body = self._read_body()
            if body is None:
                return

            allowed_keys = {"action", "version", "request_id", "reason"}
            if set(body.keys()) != allowed_keys:
                self._err(400, "BAD_REQUEST")
                return
            action = body.get("action")

            if _is_blind(job) and action == "explain":
                self._err(409, "CONFLICT")
                return

            version = body.get("version")
            request_id = body.get("request_id")
            reason = body.get("reason")

            if not isinstance(action, str) or action not in _ACTIONS:
                self._err(400, "BAD_REQUEST")
                return
            if not isinstance(version, int) or isinstance(version, bool) or version < 1:
                self._err(400, "BAD_REQUEST")
                return
            if not isinstance(request_id, str) or not request_id.strip() or len(request_id.strip()) > 256:
                self._err(400, "BAD_REQUEST")
                return
            if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 4096:
                self._err(400, "BAD_REQUEST")
                return

            try:
                db.control(jid, action, version, request_id, role, reason)
            except ValueError:
                self._err(409, "CONFLICT")
                return
            except Exception:
                self._err(500, "INTERNAL")
                return

            self._json(200, {"ok": True})

        def do_PUT(self):
            role = self._auth()
            if role is None:
                self._err(401, "UNAUTHORIZED")
                return
            if role != "admin":
                self._err(403, "FORBIDDEN")
                return

            parsed = urlparse(self.path)
            if parsed.path != "/api/policy":
                self._err(404, "NOT_FOUND")
                return

            body = self._read_body()
            if body is None:
                return

            allowed_keys = {"version", "auto_merge", "writeback"}
            if set(body.keys()) != allowed_keys:
                self._err(400, "BAD_REQUEST")
                return
            version = body.get("version")
            auto_merge = body.get("auto_merge")
            writeback = body.get("writeback")

            if not isinstance(version, int) or isinstance(version, bool) or version < 1:
                self._err(400, "BAD_REQUEST")
                return
            if not isinstance(auto_merge, bool) or not isinstance(writeback, bool):
                self._err(400, "BAD_REQUEST")
                return

            cfg_am = cfg.get("auto_merge", False)
            cfg_wb = cfg.get("writeback", False)
            if auto_merge and not cfg_am:
                self._err(403, "FORBIDDEN")
                return
            if writeback and not cfg_wb:
                self._err(403, "FORBIDDEN")
                return

            try:
                db.configure({"auto_merge": auto_merge, "writeback": writeback}, version, role)
            except ValueError:
                self._err(409, "CONFLICT")
                return
            except Exception:
                self._err(500, "INTERNAL")
                return

            self._json(200, {"ok": True})

    return Handler


def make_server(cfg: dict, db: Ledger, host: str, port: int) -> HTTPServer:
    admin_tok = os.environ.get("REVIEW_ADMIN_TOKEN", "")
    viewer_tok = os.environ.get("REVIEW_VIEWER_TOKEN", "")
    if not admin_tok.strip() or not viewer_tok.strip():
        raise RuntimeError("Tokens missing or blank")
    if admin_tok == viewer_tok:
        raise RuntimeError("Tokens must differ")
    if not re.match(r"^\d{1,3}(\.\d{1,3}){3}$", host) or host not in ("127.0.0.1", "::1"):
        raise RuntimeError("Only loopback allowed")
    handler = _make_handler(cfg, db, admin_tok, viewer_tok)
    return HTTPServer((host, port), handler)


def serve(cfg: dict, db: Ledger, host: str, port: int):
    srv = make_server(cfg, db, host, port)
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
