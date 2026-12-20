import http.server
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.calls += 1
        length = int(self.headers.get("Content-Length", 0))
        if length:
            self.rfile.read(length)
        self.server.received.set()
        self.server.blocked.set()
        self.server.gate.wait(timeout=10)
        try:
            self.send_response(429)
            self.end_headers()
        except OSError:
            pass

    def log_message(self, fmt, *args):
        pass


class TestRecovery(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.db = os.path.join(self.tmpdir, "tasks.db")
        self.snap = os.path.join(self.tmpdir, "snap.json")
        self.proc = None
        self.server = None
        self.thread = None
        self._write_snapshot(1, "a" * 40, "b" * 40, 19)

    def tearDown(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if self.server:
            self.server.gate.set()
            self.server.shutdown()
            self.server.server_close()
        if self.thread:
            self.thread.join(timeout=5)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write_snapshot(self, ps, sha, base, uid):
        data = {
            "instance": "demo", "project": "billing", "branch": "main",
            "change": 42, "patch_set": ps, "revision_sha": sha,
            "base_sha": base, "uploader_id": uid,
            "lines": {"a.java": {"2": "x();"}},
        }
        with open(self.snap, "w") as f:
            json.dump(data, f)

    def _start_server(self):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        srv.received = threading.Event()
        srv.gate = threading.Event()
        srv.release = threading.Event()
        srv.blocked = threading.Event()
        srv.calls = 0
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.server = srv
        self.thread = t
        return srv.server_address[1]

    def _run(self, port):
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "shadow_review", "run",
             "--db", self.db, "--fixture", self.snap,
             "--model-url", f"http://127.0.0.1:{port}/v1/chat/completions",
             "--model-name", "local",
             "--exempt-id", "19", "--exempt-instance", "demo",
             "--exempt-project", "billing"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        out, err = self.proc.communicate(timeout=30)
        self.assertEqual(self.proc.returncode, 0, err.decode())
        return json.loads(out)

    def _query(self, tid):
        with sqlite3.connect(self.db) as c:
            return c.execute(
                "SELECT status, route, verdict FROM tasks WHERE task_id=?",
                (tid,),
            ).fetchone()

    def test_exemption_then_standard_escalation(self):
        port = self._start_server()
        self.server.gate.set()
        self._write_snapshot(1, "a" * 40, "b" * 40, 19)
        with open(self.snap) as f:
            data = json.load(f)
        data["lines"]["cleanup.sql"] = {"1": "DELETE FROM t;"}
        with open(self.snap, "w") as f:
            json.dump(data, f)
        r1 = self._run(port)
        tid = r1["task_id"]
        self.assertEqual(r1["status"], "done")
        row = self._query(tid)
        self.assertEqual(row, ("done", "EXEMPT", None))
        self.assertEqual(self.server.calls, 0)
        self._write_snapshot(2, "c" * 40, "b" * 40, 20)
        r2 = self._run(port)
        tid2 = r2["task_id"]
        self.assertEqual(r2["status"], "done")
        row2 = self._query(tid2)
        self.assertEqual(row2, ("done", "STANDARD", "ESCALATE"))
        row_old = self._query(tid)
        self.assertEqual(row_old[0], "superseded")
        self.assertEqual(self.server.calls, 1)

    def test_pending_recovery_after_restart(self):
        self._write_snapshot(1, "a" * 40, "b" * 40, 20)
        port = self._start_server()
        srv = self.server
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "shadow_review", "run",
             "--db", self.db, "--fixture", self.snap,
             "--model-url", f"http://127.0.0.1:{port}/v1/chat/completions",
             "--model-name", "local",
             "--exempt-id", "19", "--exempt-instance", "demo",
             "--exempt-project", "billing"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.assertTrue(srv.received.wait(timeout=15), "model not called")
        self.assertTrue(srv.blocked.wait(timeout=15), "not blocked")
        self.assertFalse(srv.gate.is_set())
        with sqlite3.connect(self.db) as c:
            rows = c.execute("SELECT task_id, status FROM tasks").fetchall()
        self.assertEqual(len(rows), 1)
        tid = rows[0][0]
        self.assertEqual(rows[0][1], "pending")
        self.proc.terminate()
        self.proc.communicate(timeout=10)
        srv.gate.set()
        r = self._run(port)
        self.assertEqual(r["task_id"], tid)
        with sqlite3.connect(self.db) as c:
            rows = c.execute("SELECT task_id, status FROM tasks").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "done")
        row = self._query(tid)
        self.assertEqual(row, ("done", "STANDARD", "ESCALATE"))
        self.assertEqual(srv.calls, 2)


if __name__ == "__main__":
    unittest.main()
