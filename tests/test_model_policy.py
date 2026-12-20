import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from shadow_review.model import review


class TestModelPolicy(unittest.TestCase):
    def setUp(self):
        self.snapshot = {"change": 42, "lines": {"A.java": {"1": "int a;"}}}
        self.model_name = "test-model"
        self.calls = []
        self.redirect_hits = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                outer.calls.append((self.path, body))
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "/target")
                    self.end_headers()
                elif self.path == "/target":
                    outer.redirect_hits.append(self.path)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b"{}")
                else:
                    resp = {
                        "choices": [{
                            "finish_reason": "stop",
                            "message": {
                                "role": "assistant",
                                "content": json.dumps({"complete": True, "findings": []}),
                            },
                        }]
                    }
                    data = json.dumps(resp).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(data)

            def log_message(self, fmt, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.daemon = True
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def _url(self, path="/v1/chat/completions"):
        return f"http://127.0.0.1:{self.port}{path}"

    def test_success_single_call(self):
        result = review(self.snapshot, None, self._url(), self.model_name)
        self.assertIsInstance(result, dict)
        self.assertEqual(len(self.calls), 1)
        _, body = self.calls[0]
        payload = json.loads(body)
        self.assertEqual(payload.get("model"), self.model_name)

    def test_finish_reason_length(self):
        outer = self

        class LenHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                self.rfile.read(length)
                resp = {
                    "choices": [{
                        "finish_reason": "length",
                        "message": {
                            "role": "assistant",
                            "content": json.dumps({"complete": True, "findings": []}),
                        },
                    }]
                }
                data = json.dumps(resp).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, fmt, *args):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), LenHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever)
        t.daemon = True
        t.start()
        try:
            with self.assertRaises(ValueError):
                review(self.snapshot, None, f"http://127.0.0.1:{port}/v1/chat/completions", self.model_name)
        finally:
            srv.shutdown()
            t.join()
            srv.server_close()

    def test_redirect_rejected_before_target(self):
        with self.assertRaises(ValueError):
            review(self.snapshot, None, self._url("/redirect"), self.model_name)
        self.assertEqual(len(self.redirect_hits), 0)

    def test_tool_calls_raises_value_error(self):
        outer = self

        class ToolHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                self.rfile.read(length)
                resp = {
                    "choices": [{
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{"id": "1", "type": "function", "function": {"name": "f", "arguments": "{}"}}],
                        },
                    }]
                }
                data = json.dumps(resp).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, fmt, *args):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), ToolHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever)
        t.daemon = True
        t.start()
        try:
            with self.assertRaises(ValueError):
                review(self.snapshot, None, f"http://127.0.0.1:{port}/v1/chat/completions", self.model_name)
        finally:
            srv.shutdown()
            t.join()
            srv.server_close()

    def test_local_replay_rejects_duplicate_keys(self):
        replay_data = '{"complete": true, "findings": [], "complete": false}'
        fd, path = tempfile.mkstemp(suffix=".json")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(replay_data)
            with self.assertRaises(ValueError):
                review(self.snapshot, path, None, None)
        finally:
            os.unlink(path)
