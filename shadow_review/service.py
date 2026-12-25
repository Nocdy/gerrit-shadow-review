"""shadow_review.service — configuration, polling, event ingestion, and orchestration."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import signal
import stat
import sys
import threading
import time
import urllib.parse
from http.server import HTTPServer
from queue import Empty, Queue
from typing import Any

from .ledger import Ledger
from .engine import process as _engine_process
from .gerrit import Gerrit
from .console import serve as _console_serve, make_server

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_CFG_REQUIRED = frozenset({
    "project", "gerrit_url", "db", "model_url", "model_name",
    "mode", "writeback", "auto_merge", "server_guard",
    "allow_branches", "deny_branches", "exempt_ids", "reviewers",
    "ci_dir", "poll_seconds", "max_files", "max_lines",
    "risk_patterns", "deadline_seconds", "max_calls", "max_tokens",
    "max_retries", "verify_type",
})

_CFG_OPTIONAL = frozenset({
    "approval_label", "approval_requirement", "submit_after_vote",
    "can_submit_attested", "required_checks", "verify_profile",
    "executor_url", "evidence_ttl_seconds",
    "review_profile", "model_stream", "model_timeout_seconds",
    "model_output_tokens", "batch_files", "batch_bytes",
    "context_dir", "context_depth", "context_nodes", "context_bytes",
})

_CFG_ALL = _CFG_REQUIRED | _CFG_OPTIONAL

_SECRET_KEYS = frozenset({
    "token", "password", "secret", "api_key", "apikey",
    "credential", "credentials", "auth", "authorization",
})

_PROTECTED_RE = re.compile(
    r"^(main|master|release/.+|hotfix/.+)$"
)

_DEFAULT_RISK = [
    "(?i).*auth.*", "(?i).*secret.*", "(?i).*password.*",
    "(?i).*token.*", "(?i).*credential.*",
]

_TYPE_MAP: dict[str, type | tuple[type, ...]] = {
    "project": str, "gerrit_url": str, "db": str,
    "model_url": str, "model_name": str, "mode": str,
    "writeback": bool, "auto_merge": bool, "server_guard": bool,
    "allow_branches": list, "deny_branches": list,
    "exempt_ids": list, "reviewers": list, "ci_dir": str,
    "poll_seconds": int, "max_files": int, "max_lines": int,
    "risk_patterns": list, "deadline_seconds": int,
    "max_calls": int, "max_tokens": int, "max_retries": int,
    "verify_type": str,
    "approval_label": str, "approval_requirement": str,
    "submit_after_vote": bool, "can_submit_attested": bool,
    "required_checks": list, "verify_profile": str,
    "executor_url": str, "evidence_ttl_seconds": int,
    "review_profile": str, "model_stream": bool,
    "model_timeout_seconds": int, "model_output_tokens": int,
    "batch_files": int, "batch_bytes": int,
    "context_dir": str, "context_depth": int, "context_nodes": int, "context_bytes": int,
}

_DEFAULTS: dict[str, Any] = {
    "mode": "shadow", "writeback": False, "auto_merge": False,
    "server_guard": False, "allow_branches": [], "deny_branches": [],
    "exempt_ids": [], "reviewers": [], "ci_dir": "",
    "poll_seconds": 60, "max_files": 15, "max_lines": 500,
    "risk_patterns": list(_DEFAULT_RISK),
    "deadline_seconds": 3600, "max_calls": 10, "max_tokens": 80000,
    "max_retries": 3, "verify_type": "ci",
    "approval_label": "Code-Review", "approval_requirement": "",
    "submit_after_vote": False, "can_submit_attested": False,
    "required_checks": [], "verify_profile": "default",
    "executor_url": "", "evidence_ttl_seconds": 3600,
    "review_profile": "standard", "model_stream": False,
    "batch_files": 3, "batch_bytes": 8192,
}

_LIMITS: dict[str, int] = {
    "poll_seconds": 86400, "max_files": 1000, "max_lines": 100000,
    "deadline_seconds": 86400 * 30, "max_calls": 1000,
    "max_tokens": 10_000_000, "max_retries": 3,
    "evidence_ttl_seconds": 86400 * 365,
    "model_timeout_seconds": 1800, "model_output_tokens": 2048,
    "batch_files": 6, "batch_bytes": 32768,
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict:
    seen: set[str] = set()
    for k, _ in pairs:
        if k in seen:
            raise ValueError(f"duplicate key: {k}")
        seen.add(k)
    return dict(pairs)


def _is_loopback(host: str) -> bool:
    try:
        ip = urllib.parse.urlparse(f"//{host}").hostname or host
        return ip in ("127.0.0.1", "::1", "localhost")
    except Exception:
        return False


def _validate_url(url: str, *, allow_http_loopback: bool = False) -> None:
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("https", "http"):
        raise ValueError(f"invalid scheme in URL: {p.scheme}")
    if not p.hostname:
        raise ValueError("URL must have a hostname")
    if p.username is not None or p.password is not None:
        raise ValueError("credentials in URL rejected")
    if p.scheme == "http" and not (
        allow_http_loopback and _is_loopback(p.hostname)
    ):
        raise ValueError("non-HTTPS URL rejected")
    if p.query or p.fragment:
        raise ValueError("query or fragment in URL rejected")


def _endpoint_key(url: str) -> tuple[str, int]:
    p = urllib.parse.urlparse(url)
    return (p.hostname or "", p.port or (443 if p.scheme == "https" else 80))


def _validate_cfg(raw: dict) -> dict:
    unknown = set(raw) - _CFG_ALL
    if unknown:
        raise ValueError(f"unknown config keys: {sorted(unknown)}")
    secrets = set(raw) & _SECRET_KEYS
    if secrets:
        raise ValueError(f"secret-like keys rejected: {sorted(secrets)}")

    cfg: dict[str, Any] = {}
    for key in _CFG_ALL:
        if key in raw:
            val = raw[key]
            expected = _TYPE_MAP.get(key)
            if expected is not None:
                if expected is int and isinstance(val, bool):
                    raise ValueError(f"{key}: bool is not int")
                if not isinstance(val, expected):
                    raise ValueError(
                        f"{key}: expected {expected}, got {type(val).__name__}"
                    )
            cfg[key] = val
        elif key in _DEFAULTS:
            cfg[key] = _DEFAULTS[key]
        elif key in _CFG_REQUIRED:
            raise ValueError(f"missing required key: {key}")

    for req in ("project", "gerrit_url", "db", "model_url", "model_name"):
        if not cfg.get(req):
            raise ValueError(f"{req} must be specified and non-empty")

    for key, limit in _LIMITS.items():
        if key in cfg and isinstance(cfg[key], int) and cfg[key] > limit:
            raise ValueError(f"{key} exceeds limit {limit}")

    if cfg["mode"] not in ("shadow", "live"):
        raise ValueError("mode must be shadow or live")

    _validate_url(cfg["gerrit_url"], allow_http_loopback=True)
    _validate_url(cfg["model_url"], allow_http_loopback=True)

    gerrit_ep = _endpoint_key(cfg["gerrit_url"])
    model_ep = _endpoint_key(cfg["model_url"])
    if gerrit_ep == model_ep:
        raise ValueError("Gerrit and model must not share endpoint")

    if cfg.get("executor_url"):
        _validate_url(cfg["executor_url"], allow_http_loopback=True)
        executor_ep = _endpoint_key(cfg["executor_url"])
        if executor_ep == gerrit_ep or executor_ep == model_ep:
            raise ValueError("executor_url must not share endpoint with gerrit or model")

    if cfg["verify_type"] == "ci" and not cfg.get("ci_dir"):
        raise ValueError("ci mode requires ci_dir")
    if cfg["verify_type"] in ("vm", "docker") and not cfg.get("executor_url"):
        raise ValueError("vm/docker requires executor_url")

    if cfg["mode"] == "live":
        if cfg["db"] in (":memory:", ""):
            raise ValueError("live mode requires persistent db path")
        if not cfg["writeback"]:
            raise ValueError("live mode requires explicit writeback")

    if cfg["auto_merge"]:
        if cfg["mode"] != "live":
            raise ValueError("auto_merge requires live mode")
        if not cfg["server_guard"]:
            raise ValueError("auto_merge requires server_guard")
        if not cfg["allow_branches"]:
            raise ValueError("auto_merge requires non-empty allow_branches")

    for branch in cfg["allow_branches"]:
        if _PROTECTED_RE.match(branch):
            raise ValueError(f"protected branch in allow_branches: {branch}")

    if not cfg["deny_branches"]:
        cfg["deny_branches"] = ["main", "master"]
    else:
        for db_branch in cfg["deny_branches"]:
            if _PROTECTED_RE.match(db_branch):
                pass  # already protected, fine

    if not isinstance(cfg["exempt_ids"], list) or not all(
        isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in cfg["exempt_ids"]
    ):
        raise ValueError("exempt_ids must be list of positive ints")

    if not isinstance(cfg["reviewers"], list) or not all(
        isinstance(x, str) for x in cfg["reviewers"]
    ):
        raise ValueError("reviewers must be list of strings")

    if not isinstance(cfg["risk_patterns"], list) or not all(
        isinstance(x, str) for x in cfg["risk_patterns"]
    ):
        raise ValueError("risk_patterns must be list of strings")

    if cfg.get("approval_label") not in ("Code-Review", "AI-Review"):
        raise ValueError("approval_label must be Code-Review or AI-Review")

    if cfg["verify_type"] not in ("ci", "vm", "docker"):
        raise ValueError("verify_type must be ci, vm, or docker")

    for b in cfg["allow_branches"]:
        if not isinstance(b, str) or not b.strip():
            raise ValueError("allow_branches entries must be non-empty strings")

    for b in cfg["deny_branches"]:
        if not isinstance(b, str) or not b.strip():
            raise ValueError("deny_branches entries must be non-empty strings")

    rc = cfg.get("required_checks")
    if rc is not None:
        if not isinstance(rc, list) or len(rc) == 0:
            raise ValueError("required_checks must be a non-empty list")
        if not all(isinstance(x, str) and x.strip() for x in rc):
            raise ValueError("required_checks entries must be non-empty strings")
        if len(rc) != len(set(rc)):
            raise ValueError("required_checks must not contain duplicates")

    if cfg.get("review_profile") not in ("standard", "slow"):
        raise ValueError("review_profile must be standard or slow")

    for key, lo, hi in (
        ("model_timeout_seconds", 1, 1800),
        ("model_output_tokens", 128, 2048),
        ("batch_files", 1, 6),
        ("batch_bytes", 1024, 32768),
    ):
        if key in cfg:
            v = cfg[key]
            if not isinstance(v, int) or isinstance(v, bool):
                raise ValueError(f"{key}: must be a true integer")
            if v < lo or v > hi:
                raise ValueError(f"{key} must be in {lo}..{hi}")

    if any(k in cfg for k in ("context_dir", "context_depth", "context_nodes", "context_bytes")):
        if cfg.get("review_profile") != "slow":
            raise ValueError("context options require review_profile slow")
        cd = cfg.get("context_dir")
        if not cd or not isinstance(cd, str) or not cd.startswith("/") or "\x00" in cd:
            raise ValueError("context_dir must be a non-empty absolute path without NUL")
        for key, lo, hi in (
            ("context_depth", 1, 8),
            ("context_nodes", 1, 24),
            ("context_bytes", 256, 32768),
        ):
            if key in cfg:
                v = cfg[key]
                if type(v) is not int:
                    raise ValueError(f"{key}: must be a true integer")
                if v < lo or v > hi:
                    raise ValueError(f"{key} must be in {lo}..{hi}")

    return cfg


def _compute_config_id(cfg: dict) -> str:
    canonical = json.dumps(cfg, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


# ---------------------------------------------------------------------------
# load_config
# ---------------------------------------------------------------------------


def load_config(path: str) -> dict:
    """Load and validate a JSON configuration file. Returns normalised cfg."""
    with open(path, "r", encoding="utf-8") as fh:
        raw = json.load(fh, object_pairs_hook=_reject_duplicates)
    if not isinstance(raw, dict):
        raise ValueError("config root must be a JSON object")
    cfg = _validate_cfg(raw)
    rp = cfg.get("review_profile", "standard")
    if "model_timeout_seconds" not in raw:
        cfg["model_timeout_seconds"] = 120 if rp == "standard" else 480
    if "model_output_tokens" not in raw:
        cfg["model_output_tokens"] = 512 if rp == "standard" else 384
    cfg["config_id"] = _compute_config_id(cfg)
    return cfg


# ---------------------------------------------------------------------------
# API key helpers
# ---------------------------------------------------------------------------


def _read_api_key_file(path: str) -> str:
    if os.path.islink(path):
        raise ValueError("api-key-file must not be a symbolic link")
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("api-key-file must be a regular file")
        if st.st_size > 4097:
            raise ValueError("api-key-file too large (max 4096 + newline)")
        data = os.read(fd, 4097)
    finally:
        os.close(fd)
    if data.endswith(b"\r\n"):
        data = data[:-2]
    elif data.endswith(b"\n"):
        data = data[:-1]
    if not data:
        raise ValueError("api-key-file must not be empty")
    if any(b < 33 or b > 126 for b in data):
        raise ValueError("api-key-file must be visible ASCII 33..126")
    if len(data) > 4096:
        raise ValueError("api-key-file too large (max 4096)")
    return data.decode("ascii")


def _validate_api_key_value(val: str, source: str) -> str:
    if not (1 <= len(val) <= 4096):
        raise ValueError(f"api key from {source} must be 1..4096 characters")
    for ch in val:
        if not (33 <= ord(ch) <= 126):
            raise ValueError(f"api key from {source} must be visible ASCII 33..126")
    return val


def _resolve_api_key(
    api_key: str | None, api_key_file: str | None
) -> str:
    if api_key is not None and api_key_file is not None:
        raise ValueError("--api-key and --api-key-file are mutually exclusive")
    if api_key_file is not None:
        return _read_api_key_file(api_key_file)
    if api_key is not None:
        return _validate_api_key_value(api_key, "explicit")
    for env in ("REVIEW_MODEL_API_KEY", "OPENAI_API_KEY", "REVIEW_MODEL_TOKEN"):
        if env in os.environ:
            val = os.environ[env]
            if not val:
                raise ValueError(f"environment variable {env} is empty")
            return _validate_api_key_value(val, env)
    raise ValueError("no model API key found; set REVIEW_MODEL_API_KEY, OPENAI_API_KEY, or REVIEW_MODEL_TOKEN")


# ---------------------------------------------------------------------------
# run_once
# ---------------------------------------------------------------------------


def run_once(
    cfg: dict,
    db: Ledger,
    client: Gerrit,
    api_key: str | None = None,
    change: int | None = None,
) -> list[dict]:
    """Single polling round. Returns list of receipt dicts."""
    receipts: list[dict] = []
    query_ok = True
    try:
        if change is not None:
            changes = [change]
        else:
            changes = client.changes()
    except Exception:
        changes = []
        query_ok = False

    if not query_ok and change is None:
        receipts.append({"id": None, "change": None})

    for chg in changes:
        try:
            job = _engine_process(cfg, db, client, chg, api_key=api_key)
            if job is not None:
                receipts.append({
                    "id": job.get("id"),
                    "change": job.get("change"),
                })
        except Exception:
            receipts.append({"id": None, "change": chg})

    if change is None:
        _PENDING_STATES = frozenset({
            "PENDING", "REVIEWING", "RETRYING", "WAITING_MODEL",
            "WAITING_CI", "MERGING", "UNKNOWN", "APPROVED",
        })
        seen_changes: set[int] = set()
        for r in receipts:
            if r.get("change") is not None:
                seen_changes.add(r["change"])
        try:
            for job in db.list_jobs():
                if job.get("state") in _PENDING_STATES:
                    chg_id = job.get("change")
                    if chg_id is not None and chg_id not in seen_changes:
                        seen_changes.add(chg_id)
                        try:
                            result = _engine_process(cfg, db, client, chg_id, api_key=api_key)
                            receipts.append({"id": result.get("id") if result is not None else None, "change": chg_id})
                        except Exception:
                            receipts.append({"id": None, "change": chg_id})
        except Exception:
            pass

    return receipts


# ---------------------------------------------------------------------------
# Event stream ingestion
# ---------------------------------------------------------------------------


def _event_thread(
    stdin_stream,
    queue: Queue,
    project: str,
    stop_event: threading.Event,
) -> None:
    """Daemon thread: read Gerrit stream-events JSON Lines from stdin."""
    try:
        for line in stdin_stream:
            if stop_event.is_set():
                break
            line = line.strip()
            if not line:
                continue
            try:
                evt = json.loads(line)
                change_num = evt.get("change", {}).get("number")
                evt_project = evt.get("change", {}).get("project", "")
                if change_num is not None and evt_project == project:
                    try:
                        queue.put(int(change_num), timeout=1)
                    except Exception:
                        pass
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
    except Exception:
        pass
    finally:
        try:
            queue.put(None, timeout=1)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------


def _main_loop(
    cfg: dict,
    db: Ledger,
    client: Gerrit,
    api_key: str | None,
    events_queue: Queue | None,
    stop_event: threading.Event,
) -> None:
    """Resident polling loop with optional event-driven hints."""
    poll = cfg.get("poll_seconds", 60)
    while not stop_event.is_set():
        try:
            run_once(cfg, db, client, api_key=api_key)
        except Exception:
            pass

        if events_queue is not None:
            deadline = time.monotonic() + poll
            while not stop_event.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    hint = events_queue.get(timeout=min(remaining, 5))
                except Empty:
                    continue
                if hint is None:
                    events_queue = None
                    break
                try:
                    _engine_process(cfg, db, client, hint, api_key=api_key)
                except Exception:
                    pass
        else:
            stop_event.wait(timeout=poll)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="shadow_review.service",
        description="Shadow review service",
    )
    p.add_argument("--config", required=True, metavar="PATH",
                    help="JSON configuration file")
    p.add_argument("--once", action="store_true", default=False,
                    help="single polling round then exit")
    p.add_argument("--change", type=int, default=None, metavar="INT",
                    help="process only this change number")
    p.add_argument("--serve", action="store_true", default=False,
                    help="start console server")
    p.add_argument("--port", type=int, default=8787, metavar="PORT",
                    help="console port (default 8787)")
    p.add_argument("--events", action="store_true", default=False,
                    help="consume Gerrit stream-events from stdin")
    p.add_argument("--api-key", default=None, metavar="KEY",
                    help="model API key (mutually exclusive with --api-key-file)")
    p.add_argument("--api-key-file", default=None, metavar="PATH",
                    help="file containing model API key")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2

    try:
        cfg = load_config(args.config)
    except Exception:
        sys.stderr.write("config error: invalid configuration\n")
        return 1

    try:
        api_key = _resolve_api_key(args.api_key, args.api_key_file)
    except Exception:
        sys.stderr.write("api-key error: invalid api key\n")
        return 1

    db_path = cfg["db"]
    lock_path = db_path + ".lock"
    lock_fd: int | None = None
    db: Ledger | None = None
    httpd = None

    try:
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, IOError):
        sys.stderr.write("another instance is running (lock held)\n")
        if lock_fd is not None:
            os.close(lock_fd)
        return 1

    try:
        db = Ledger(db_path)
        client = Gerrit(cfg)

        stop_event = threading.Event()

        def _signal_handler(signum: int, frame: Any) -> None:
            stop_event.set()

        original_sigterm = signal.getsignal(signal.SIGTERM)
        original_sigint = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGTERM, _signal_handler)
        signal.signal(signal.SIGINT, _signal_handler)

        try:
            if args.serve:
                httpd = make_server(cfg, db, "127.0.0.1", args.port)
                serve_thread = threading.Thread(
                    target=httpd.serve_forever, daemon=True
                )
                serve_thread.start()

            if args.events:
                eq: Queue = Queue(maxsize=256)
                evt_thread = threading.Thread(
                    target=_event_thread,
                    args=(sys.stdin, eq, cfg["project"], stop_event),
                    daemon=True,
                )
                evt_thread.start()
                _main_loop(cfg, db, client, api_key, eq, stop_event)
            elif args.once:
                receipts = run_once(
                    cfg, db, client, api_key=api_key, change=args.change
                )
                print(json.dumps(receipts))
                if any(r.get("id") is None for r in receipts):
                    return 1
            else:
                _main_loop(cfg, db, client, api_key, None, stop_event)
        finally:
            stop_event.set()
            if httpd is not None:
                httpd.shutdown()
                httpd.server_close()
            signal.signal(signal.SIGTERM, original_sigterm)
            signal.signal(signal.SIGINT, original_sigint)

    except Exception:
        sys.stderr.write("fatal: unexpected error\n")
        return 1
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass
        if lock_fd is not None:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
                os.close(lock_fd)
            except OSError:
                pass

    return 0


if __name__ == "__main__":
    sys.exit(main())
