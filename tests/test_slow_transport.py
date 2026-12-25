import io
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from shadow_review import model, streaming


def _sse_events(chunks, *, stop=True, finish_reason="stop", index=0,
                content=None, extra=None):
    """Build SSE wire bytes. Each event carries index=0 unless overridden."""
    parts = []
    for chunk in chunks:
        parts.append(
            f"data: {json.dumps({'choices': [{'index': index, 'delta': {'content': chunk}, 'finish_reason': None}]})}\n\n"
        )
    if stop:
        parts.append(
            f"data: {json.dumps({'choices': [{'index': index, 'delta': {}, 'finish_reason': finish_reason}]})}\n\n"
        )
    if extra:
        parts.append(extra)
    parts.append("data: [DONE]\n\n")
    return "".join(parts).encode()


def _json_body(text, *, finish_reason="stop", role="assistant", index=0,
               tool_calls=None):
    message = {"role": role, "content": text}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return json.dumps({
        "choices": [{"index": index, "finish_reason": finish_reason, "message": message}]
    }).encode()


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b""
        self.server.captured_body = body
        self.server.captured_auth = self.headers.get("Authorization")
        status = getattr(self.server, "status", 200)
        raw = getattr(self.server, "raw", None)
        if raw is not None:
            payload, ctype = raw
        else:
            payload = _json_body(
                '{"complete":true,"covered":[1],"findings":[]}'
            ).decode()
            ctype = "application/json"
        data = payload.encode() if isinstance(payload, str) else payload
        self.send_response(status)
        if status == 429:
            self.send_header("Retry-After", "13")
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class TestSlowTransport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.server.status = 200
        cls.server.raw = None
        cls.server.captured_body = b""
        cls.server.captured_auth = None
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/v1/chat/completions"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self.server.status = 200
        self.server.raw = None
        self.server.captured_body = b""
        self.server.captured_auth = None

    def _call(self, **overrides):
        kwargs = dict(
            snapshot={"lines": {"A.java": {"9": "int x=1;"}}},
            replay=None,
            model_url=self.url,
            model_name="demo",
            api_key="local-key-42",
            review_role="main",
            compact_mode=True,
            stream=True,
            timeout_seconds=5,
            max_output_tokens=384,
            deadline=time.time() + 10,
        )
        kwargs.update(overrides)
        return model.review(**kwargs)

    # ---- happy paths ----

    def test_stream_success(self):
        self.server.raw = (
            _sse_events(["{\"com", "plete\":true,", "\"covered\":[1],\"findings\":[]}"]),
            "text/event-stream",
        )
        result = self._call()
        self.assertEqual(result, {"complete": True, "findings": []})

    def test_json_success(self):
        self.server.raw = (
            _json_body('{"complete":true,"covered":[1],"findings":[]}'),
            "application/json",
        )
        result = self._call(stream=False)
        self.assertEqual(result, {"complete": True, "findings": []})

    def test_request_fields_and_auth(self):
        self.server.raw = (
            _sse_events(["{\"complete\":true,\"covered\":[1],\"findings\":[]}"]),
            "text/event-stream",
        )
        self._call()
        body = json.loads(self.server.captured_body)
        self.assertTrue(body["stream"])
        self.assertEqual(body["max_tokens"], 384)
        self.assertEqual(self.server.captured_auth, "Bearer local-key-42")
        self.assertNotIn(b"local-key-42", self.server.captured_body)

    # ---- GatewayError kinds ----

    def test_gateway_error_kinds(self):
        good = '{"complete":true,"covered":[1],"findings":[]}'
        cases = [
            ("deadline", dict(deadline=time.time() - 1), "temporary"),
            ("sse_no_done", dict(
                raw=(_sse_events([good], stop=True).replace(b"data: [DONE]\n\n", b""), "text/event-stream"),
            ), "temporary"),
            ("auth_401", dict(status=401), "auth"),
            ("rate_429", dict(status=429), "rate"),
            ("missing_stop", dict(
                raw=(_sse_events([good], stop=False), "text/event-stream"),
            ), "invalid"),
            ("length", dict(
                raw=(_sse_events([good], finish_reason="length"), "text/event-stream"),
            ), "invalid"),
            ("bad_covered", dict(
                raw=(_sse_events(['{"complete":true,"covered":[99],"findings":[]}']), "text/event-stream"),
            ), "invalid"),
            ("dup_field", dict(
                raw=(_sse_events(['{"complete":true,"complete":true,"covered":[1],"findings":[]}']), "text/event-stream"),
            ), "invalid"),
            ("echo_key", dict(
                raw=(_sse_events(['{"complete":true,"covered":[1],"findings":[],"key":"local-key-42"}']), "text/event-stream"),
            ), "invalid"),
            ("tool_call", dict(
                raw=(_json_body(good, tool_calls=[{"id": "1", "type": "function", "function": {"name": "x", "arguments": "{}"}}]), "application/json"),
            ), "invalid"),
            ("wrong_role", dict(
                raw=(_json_body(good, role="user"), "application/json"),
            ), "invalid"),
            ("multi_choice", dict(
                raw=(json.dumps({"choices": [
                    {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": good}},
                    {"index": 1, "finish_reason": "stop", "message": {"role": "assistant", "content": good}},
                ]}).encode(), "application/json"),
            ), "invalid"),
        ]
        for name, overrides, expected_kind in cases:
            with self.subTest(name):
                self.server.status = overrides.pop("status", 200)
                self.server.raw = overrides.pop("raw", None)
                try:
                    with self.assertRaises(model.GatewayError) as ctx:
                        if self.server.raw and self.server.raw[1] == "application/json":
                            self._call(stream=False, **overrides)
                        else:
                            self._call(**overrides)
                    self.assertEqual(ctx.exception.kind, expected_kind)
                finally:
                    self.server.status = 200
                    self.server.raw = None

    # ---- streaming.read_stream ----

    def test_read_stream_large_event(self):
        big = "x" * (67 * 1024)
        raw = _sse_events([big])
        result = streaming.read_stream(io.BytesIO(raw), time.time() + 5, 256 * 1024)
        self.assertEqual(result["choices"][0]["message"]["content"], big)

    def test_read_stream_limit_exceeded(self):
        raw = _sse_events(["y" * 4096])
        with self.assertRaises(ValueError):
            streaming.read_stream(io.BytesIO(raw), time.time() + 5, 2048)


if __name__ == "__main__":
    unittest.main()
