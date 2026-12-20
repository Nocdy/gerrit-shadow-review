import http.server
import json
import os
import tempfile
import threading
import unittest
from urllib.parse import urlsplit

from shadow_review.source import load_fixture, load_gerrit

_DETAIL = {"_number": 42, "project": "demo", "branch": "main", "owner": {"_account_id": 7}, "current_revision": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "revisions": {"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa": {"_number": 3, "uploader": {"_account_id": 19}, "commit": {"parents": [{"commit": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}]}}}, "status": "NEW", "work_in_progress": False}
_FILES = {"/COMMIT_MSG": {}, "src/Foo.java": {"lines_inserted": 3, "lines_deleted": 2}}
_DIFF = {"content": [{"ab": ["class Foo {"]}, {"a": ["  old();", "  old2();"], "b": ["  first();", "  second();"]}, {"ab": ["}"]}, {"b": ["// end"]}]}
_DIFF_BAD = {"content": [{"skip": 1}, {"ab": ["class Foo {"]}, {"a": ["  old();", "  old2();"], "b": ["  first();", "  second();"]}, {"ab": ["}"]}, {"b": ["// end"]}]}
_SHA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
_SNAPSHOT = {"instance": "http://gerrit.local", "project": "demo", "change": 42, "patch_set": 3, "revision_sha": _SHA, "base_sha": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "branch": "main", "uploader_id": 19, "lines": {"src/Foo.java": {"2": "  first();", "3": "  second();", "5": "// end"}}}


class _Handler(http.server.BaseHTTPRequestHandler):
    diff = _DIFF

    def do_GET(self):
        path = self.path
        if path == "/changes/42/detail?o=CURRENT_REVISION&o=CURRENT_COMMIT":
            body = _DETAIL
        elif path == "/changes/42/revisions/" + _SHA + "/files/":
            body = _FILES
        elif path == "/changes/42/revisions/" + _SHA + "/files/src%2FFoo.java/diff":
            body = self.diff
        else:
            self.send_error(404)
            return
        raw = b")]}'\n" + json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, fmt, *args):
        pass


class TestGerritWire(unittest.TestCase):
    def test_load_gerrit(self):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            result = load_gerrit("http://127.0.0.1:%d" % port, 42)
            self.assertEqual(result["project"], "demo")
            self.assertEqual(result["change"], 42)
            self.assertEqual(result["patch_set"], 3)
            self.assertEqual(result["revision_sha"], _SHA)
            self.assertEqual(result["base_sha"], "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")
            self.assertEqual(result["branch"], "main")
            self.assertEqual(result["uploader_id"], 19)
            lines = result["lines"]["src/Foo.java"]
            self.assertEqual(lines["2"], "  first();")
            self.assertEqual(lines["3"], "  second();")
            self.assertEqual(lines["5"], "// end")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_incomplete_diff_raises(self):
        class BadHandler(_Handler):
            diff = _DIFF_BAD

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), BadHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with self.assertRaises(ValueError):
                load_gerrit("http://127.0.0.1:%d" % port, 42)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_load_fixture(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(_SNAPSHOT, f)
            path = f.name
        try:
            result = load_fixture(path)
            self.assertEqual(result["project"], "demo")
            self.assertEqual(result["change"], 42)
            self.assertEqual(result["patch_set"], 3)
            self.assertEqual(result["revision_sha"], _SHA)
            self.assertEqual(result["base_sha"], "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")
            self.assertEqual(result["branch"], "main")
            self.assertEqual(result["uploader_id"], 19)
            lines = result["lines"]["src/Foo.java"]
            self.assertEqual(lines["2"], "  first();")
            self.assertEqual(lines["3"], "  second();")
            self.assertEqual(lines["5"], "// end")
        finally:
            os.unlink(path)

    def test_short_sha_rejected(self):
        snap = dict(_SNAPSHOT)
        snap["revision_sha"] = "aaaa"
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(snap, f)
            path = f.name
        try:
            with self.assertRaises(ValueError):
                load_fixture(path)
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
