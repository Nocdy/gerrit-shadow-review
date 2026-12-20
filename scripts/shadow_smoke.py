#!/usr/bin/env python3
"""Black-box smoke test for shadow_review against a local Gerrit stub."""

import argparse
import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

XSSI = b")]}'\n"
REV = "a" * 40
BASE = "b" * 40
FILE = "cleanup.sql"
ENC = "cleanup.sql"
DIFF = {"content": [{"b": ["DELETE FROM customer;"]}]}
DETAIL = {
    "_number": 42, "project": "demo", "branch": "main",
    "owner": {"_account_id": 7}, "current_revision": REV,
    "revisions": {REV: {"_number": 3, "uploader": {"_account_id": 19},
                        "commit": {"parents": [{"commit": BASE}]}}},
    "status": "NEW", "work_in_progress": False,
}
FILES = {"/COMMIT_MSG": {}, FILE: {"lines_inserted": 1, "lines_deleted": 0}}
ROUTES = {
    "/changes/42/detail": DETAIL,
    f"/changes/42/revisions/{REV}/files/": FILES,
    f"/changes/42/revisions/{REV}/files/{ENC}/diff": DIFF,
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        log = self.server.request_log
        log.append(("GET", path))
        data = ROUTES.get(path)
        if data is None:
            self.send_response(404)
            self.end_headers()
            return
        body = XSSI + json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _reject(self):
        path = urlsplit(self.path).path
        self.server.request_log.append((self.command, path))
        self.send_response(405)
        self.end_headers()

    do_POST = do_PUT = do_DELETE = do_PATCH = _reject

    def log_message(self, fmt, *args):
        pass


def start_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.request_log = []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def run_cmd(args, timeout=180):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    cwd = os.path.dirname(script_dir)
    proc = subprocess.run(
        [str(sys.executable), "-m", "shadow_review"] + [str(a) for a in args],
        capture_output=True, text=True, timeout=timeout, cwd=cwd,
    )
    try:
        out = json.loads(proc.stdout)
    except (json.JSONDecodeError, ValueError):
        out = {}
    return proc.returncode, out


def assert_eq(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def assert_true(val, label):
    if not val:
        raise AssertionError(f"{label}: expected truthy, got {val!r}")


def assert_in(needle, haystack, label):
    if needle not in haystack:
        raise AssertionError(f"{label}: {needle!r} not in {haystack!r}")


def assert_not_in(needle, haystack, label):
    if needle in haystack:
        raise AssertionError(f"{label}: {needle!r} unexpectedly in {haystack!r}")


def scenario1(db, gerrit_url, out_dir, model_url, model_name):
    """Full review scenario with real or replay model."""
    ci_path = os.path.join(out_dir, "ci.json")
    replay_path = os.path.join(out_dir, "replay.json")
    with open(ci_path, "w") as f:
        json.dump({"status": "SUCCESS", "required_passed": True,
                    "revision_sha": REV, "base_sha": BASE}, f)
    with open(replay_path, "w") as f:
        json.dump({"complete": True, "findings": []}, f)

    run_args = ["run", "--db", db, "--gerrit", gerrit_url,
                "--change", "42", "--ci", ci_path]
    if model_url:
        run_args += ["--model-url", model_url, "--model-name", model_name]
    else:
        run_args += ["--replay", replay_path]

    rc, out = run_cmd(run_args)
    assert_eq(rc, 0, "s1:run-rc")
    assert_true("task_id" in out, "s1:run-has-task_id")
    assert_true("status" in out, "s1:run-has-status")
    task_id = out["task_id"]

    rc, _ = run_cmd(["compare", "--db", db, "--task", task_id])
    assert_true(rc != 0, "s1:compare-before-hold-nonzero")

    rc, _ = run_cmd(["human", "--db", db, "--task", task_id, "--verdict", "HOLD"])
    assert_eq(rc, 0, "s1:human-rc")

    rc, cmp_out = run_cmd(["compare", "--db", db, "--task", task_id])
    assert_eq(rc, 0, "s1:compare-after-rc")
    assert_eq(cmp_out.get("verdict"), "HOLD", "s1:verdict")
    assert_eq(cmp_out.get("route"), "STANDARD", "s1:route")
    expected_source = "live" if model_url else "replay"
    assert_eq(cmp_out.get("model_source"), expected_source, "s1:model_source")
    reasons = cmp_out.get("reasons", [])
    assert_not_in("model_failed", reasons, "s1:no-model_failed")
    assert_true(cmp_out.get("ci_ok"), "s1:ci_ok")
    findings = cmp_out.get("findings", [])
    rule_ids = [f.get("rule_id") for f in findings if isinstance(f, dict)]
    assert_in("SQL_DELETE_ALL", rule_ids, "s1:SQL_DELETE_ALL")

    rc, out2 = run_cmd(run_args)
    assert_eq(rc, 0, "s1:run2-rc")
    assert_eq(out2.get("task_id"), task_id, "s1:task_id-stable")
    return cmp_out


def scenario2(db, gerrit_url, out_dir):
    """Exempt scenario — no model read required."""
    ci_path = os.path.join(out_dir, "ci2.json")
    with open(ci_path, "w") as f:
        json.dump({"status": "SUCCESS", "required_passed": True,
                    "revision_sha": REV, "base_sha": BASE}, f)

    rc, out = run_cmd([
        "run", "--db", db, "--gerrit", gerrit_url, "--change", "42",
        "--ci", ci_path,
        "--exempt-instance", gerrit_url,
        "--exempt-project", "demo",
        "--exempt-id", "19",
        "--replay", "/nonexistent/path/replay.json",
    ])
    assert_eq(rc, 0, "s2:run-rc")
    task_id = out["task_id"]

    rc, _ = run_cmd(["human", "--db", db, "--task", task_id, "--verdict", "HOLD"])
    assert_eq(rc, 0, "s2:human-rc")

    rc, cmp_out = run_cmd(["compare", "--db", db, "--task", task_id])
    assert_eq(rc, 0, "s2:compare-rc")
    assert_eq(cmp_out.get("route"), "EXEMPT", "s2:route")
    assert_true(cmp_out.get("verdict") is None, "s2:verdict-null")
    return cmp_out


def main():
    parser = argparse.ArgumentParser(description="shadow_review smoke test")
    parser.add_argument("--out", required=True, help="Evidence output directory")
    parser.add_argument("--model-url", default=None)
    parser.add_argument("--model-name", default=None)
    args = parser.parse_args()

    out_dir = os.path.abspath(args.out)
    if os.path.exists(out_dir) and os.listdir(out_dir):
        print(f"Refusing non-empty directory: {out_dir}", file=sys.stderr)
        sys.exit(1)
    os.makedirs(out_dir, exist_ok=True)

    srv = start_server()
    port = srv.server_address[1]
    gerrit_url = f"http://127.0.0.1:{port}"
    script_dir = os.path.dirname(os.path.abspath(__file__))
    cwd = os.path.dirname(os.path.dirname(script_dir))

    evidence = {"scenarios": [], "requests": [], "compare_results": []}
    exit_code = 0

    try:
        db1 = os.path.join(out_dir, "smoke1.db")
        cmp_out1 = scenario1(db1, gerrit_url, out_dir, args.model_url, args.model_name)
        evidence["scenarios"].append({"name": "standard", "status": "PASS"})
        evidence["compare_results"].append(cmp_out1)

        db2 = os.path.join(out_dir, "smoke2.db")
        cmp_out2 = scenario2(db2, gerrit_url, out_dir)
        evidence["scenarios"].append({"name": "exempt", "status": "PASS"})
        evidence["compare_results"].append(cmp_out2)

        for method, path in srv.request_log:
            if method != "GET":
                raise AssertionError(f"Non-GET request detected: {method} {path}")

        get_requests = [(m, p) for m, p in srv.request_log if m == "GET"]
        assert_true(len(get_requests) > 0, "evidence:has-get-requests")

        evidence["requests"] = [
            {"method": m, "path": p} for m, p in srv.request_log
        ]
        evidence["model_name"] = args.model_name
    except Exception as exc:
        evidence["scenarios"].append({"name": "error", "status": "FAIL",
                                       "detail": str(exc)})
        exit_code = 1
    finally:
        srv.shutdown()
        srv.server_close()

    evidence["status"] = "SUCCESS" if exit_code == 0 else "FAILURE"
    ev_path = os.path.join(out_dir, "evidence.json")
    with open(ev_path, "w") as f:
        json.dump(evidence, f, indent=2)

    sys.exit(exit_code)


if __name__ == "__main__":
    main()
