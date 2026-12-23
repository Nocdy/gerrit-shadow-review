"""Loopback test fixture: Gerrit + model HTTP servers sharing one Site state."""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_H = ")]}'\n"
_SUBMIT = "label:Code-Review=+2"


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _site(self):
        return self.server.site

    def _send(self, code, body, extra=None):
        raw = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _auth(self):
        import base64
        expected = base64.b64encode(b"robot:local-token").decode()
        return self.headers.get("Authorization", "") == "Basic " + expected

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n)) if n else {}

    def _path(self):
        return self.path.split("?")[0]

    def do_GET(self):
        s = self._site()
        p = self._path()
        if not p.startswith("/a/"):
            return self._send(404, "{}")
        if not self._auth():
            return self._send(401, "{}")
        r = p[2:]
        if r == "/accounts/self":
            return self._send(200, _H + json.dumps({"_account_id": 7}))
        if r == "/changes/42/detail":
            return self._send(200, _H + json.dumps(s._detail()))
        if r == "/changes/":
            return self._send(200, _H + json.dumps([{"_number": 42, "project": "demo"}]))
        if r == "/projects/demo/branches/" + s.branch:
            return self._send(200, _H + json.dumps(
                {"ref": "refs/heads/" + s.branch, "revision": s.base}))
        if r == "/changes/42/revisions/" + s.sha + "/commit":
            return self._send(200, _H + json.dumps(
                {"commit": {"parents": [{"commit": s.base}]}}))
        if r == "/changes/42/revisions/" + s.sha + "/files/":
            return self._send(200, _H + json.dumps({s.file: {"lines_inserted": 1, "lines_deleted": 0}}))
        if r == "/changes/42/revisions/" + s.sha + "/files/" + s.file + "/diff":
            return self._send(200, _H + json.dumps(
                {"content": [{"b": [s.line]}]}))
        if r == "/changes/42/revisions/" + s.sha + "/mergeable":
            return self._send(200, _H + json.dumps({"mergeable": True}))
        if r == "/changes/42/messages":
            return self._send(200, _H + json.dumps(s._messages()))
        if r == "/changes/42/comments":
            return self._send(200, _H + json.dumps([]))
        if r == "/changes/42/reviewers":
            return self._send(200, _H + json.dumps(s.reviewer_ids))
        if r == "/changes/?q=" + s.branch:
            return self._send(200, _H + json.dumps([{"_number": 42}]))
        if r == "/changes/42/submitted_together":
            if s.group:
                ch = [{"project": "demo", "_number": 42}, {"project": "demo", "_number": 43}]
            else:
                ch = []
            return self._send(200, _H + json.dumps(
                {"changes": ch, "non_visible_changes": s.hidden}))
        return self._send(404, "{}")

    def do_POST(self):
        s = self._site()
        p = self._path()
        if not p.startswith("/a/"):
            return self._send(404, "{}")
        if not self._auth():
            return self._send(401, "{}")
        body = self._body()
        r = p[2:]
        s.posts.append((r, body))
        m = re.fullmatch(r"/changes/42/revisions/([0-9a-f]{40})/review", r)
        if m:
            if m.group(1) != s.sha:
                return self._send(409, _H + json.dumps({"message": "stale revision"}))
            s._apply_review(m.group(1), body)
            return self._send(200, _H + json.dumps({"labels": {}}))
        m = re.fullmatch(r"/changes/42/revisions/([0-9a-f]{40})/submit", r)
        if m:
            if m.group(1) != s.sha:
                return self._send(409, _H + json.dumps({"message": "stale revision"}))
            if not (s.voted and not s.block):
                return self._send(409, _H + json.dumps({"message": "not ready"}))
            s.merged = True
            if s.lose_submit:
                self.close_connection = True
                return
            return self._send(200, _H + json.dumps({"status": "MERGED"}))
        return self._send(404, "{}")


class _ModelHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_POST(self):
        s = self.server.site
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n)
        if self.headers.get("Authorization") != "Bearer test-model-key":
            self.send_response(401)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        s.model_calls += 1
        if s.status_code == 429:
            self.send_response(429)
            self.send_header("Retry-After", "90")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = json.loads(raw) if raw else {}
        reply = {
            "id": "chatcmpl-test", "object": "chat.completion",
            "model": body.get("model", "test"),
            "choices": [{"index": 0, "message": {
                "role": "assistant", "content": json.dumps(
                    {"complete": True, "findings": []})},
                "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5,
                      "total_tokens": 15},
        }
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _srv(site, handler):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    s.site = site
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    return s


class Site:
    """Two loopback HTTP servers (Gerrit + model) sharing one state."""

    def __init__(self):
        self.posts = []
        self.model_calls = 0
        self.ps = 1
        self.sha = "a" * 40
        self.base = "b" * 40
        self.uploader = 19
        self.group = False
        self.hidden = 0
        self.wip = False
        self.voted = False
        self.merged = False
        self.branch = "develop"
        self.block = False
        self.advance_on_vote = False
        self.lose_submit = False
        self.reviewer_ids = []
        self.status_code = 200
        self.file = "Foo.java"
        self.line = "int count = 0;"
        self._msgs = []
        self._gerrit = None
        self._model = None

    # -- internal helpers --------------------------------------------------

    def _detail(self):
        labels = {"Code-Review": {"values": {"-2": -2, "0": 0,
                                             "+1": 1, "+2": 2}}}
        permitted_labels = {"Code-Review": [" 0", "+1", "+2"]}
        labels["Code-Review"]["all"] = []
        if self.voted:
            labels["Code-Review"]["all"] = [
                {"_account_id": 7, "value": 2, "_revision_number": self.ps}]
        if self.block:
            labels["Code-Review"]["all"] = [
                {"_account_id": 7, "value": 2, "_revision_number": self.ps},
                {"_account_id": 99, "value": -2, "_revision_number": self.ps}]
        sat = self.voted and not self.block
        atoms = ([_SUBMIT] if sat else [])
        failing = ([] if sat else [_SUBMIT])
        return {
            "_number": 42, "project": "demo", "branch": self.branch,
            "permitted_labels": permitted_labels,
            "current_revision": self.sha,
            "status": "MERGED" if self.merged else "NEW",
            "work_in_progress": self.wip,
            "mergeable": True,
            "submittable": self.voted and not self.block,
            "unresolved_comment_count": 0,
            "owner": {"_account_id": 88},
            "revisions": {self.sha: {
                "_number": self.ps,
                "fetch": {},
                "commit": {"parents": [{"commit": self.base}],
                           "message": "sample"},
                "actions": {"submit": {"enabled": True}},
                "uploader": {"_account_id": self.uploader}}},
            "labels": labels,
            "submit_requirements": [{
                "name": "Code-Review",
                "status": "SATISFIED" if sat else "UNSATISFIED",
                "submittability_expression_result": {
                    "expression": _SUBMIT,
                    "passing_atoms": atoms,
                    "failing_atoms": failing}}],
            "messages": self._msgs,
        }

    def _messages(self):
        return list(self._msgs)

    def _apply_review(self, sha, body):
        msg = body.get("message", "")
        tag = body.get("tag", "")
        author = body.get("reviewer", {}).get("_account_id", 7)
        rev = body.get("event_type", self.ps)
        self._msgs.append({"message": msg, "tag": tag,
                           "author": {"_account_id": author},
                           "_revision_number": rev})
        cr = body.get("labels", {}).get("Code-Review")
        if cr == 2:
            self.voted = True
            if self.advance_on_vote:
                self.ps += 1
                self.sha = "c" * 40
                self.voted = False

    # -- context manager ---------------------------------------------------

    def __enter__(self):
        self._gerrit = _srv(self, _Handler)
        self._model = _srv(self, _ModelHandler)
        return self

    def __exit__(self, *exc):
        for s in (self._gerrit, self._model):
            if s:
                s.shutdown()
                s.server_close()
        self._gerrit = self._model = None

    # -- public URLs -------------------------------------------------------

    @property
    def url(self):
        return "http://127.0.0.1:%d" % self._gerrit.server_address[1]

    @property
    def model_url(self):
        return ("http://127.0.0.1:%d/v1/chat/completions"
                % self._model.server_address[1])
