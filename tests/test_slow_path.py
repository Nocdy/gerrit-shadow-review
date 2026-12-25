import unittest
import json
import threading
from http.server import ThreadingHTTPServer

import test_full_path as base
import test_slow_transport as wire
from shadow_review import ledger, console


class TestSlowPath(unittest.TestCase):

    def setUp(self):
        self.instance = base.TestFullPath()
        self.instance.setUp()
        self.addCleanup(self.instance.tearDown)
        self.cfg = self.instance.cfg
        self.site = self.instance.site
        self.cfg['review_profile'] = 'slow'

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), wire._Handler)
        self.server.status = 200
        self.server.raw = None
        self.server.captured_body = b""
        self.server.captured_auth = None
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._shutdown_server)

        self.cfg['model_url'] = f"http://127.0.0.1:{self.server.server_port}/v1/chat/completions"
        self.cfg['model_stream'] = True

    def _shutdown_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _set_sse(self, report):
        self.server.raw = (
            wire._sse_events([json.dumps(report)]),
            "text/event-stream",
        )

    def _run(self):
        return self.instance._run_process()

    # ---- Test 1: legal report, live mode, +2 + submit, MERGED, idempotent ----

    def test_1_legal_report_live_merged(self):
        self._set_sse({"complete": True, "covered": [1], "findings": []})
        job = self._run()
        self.assertEqual(job.get('state'), 'MERGED')

        review_posts = [p for p in self.site.posts if '/review' in p[0]]
        submit_posts = [p for p in self.site.posts if '/submit' in p[0]]
        self.assertEqual(len(review_posts), 1)
        self.assertEqual(review_posts[0][1].get('labels'), {'Code-Review': 2})
        self.assertEqual(len(submit_posts), 1)
        self.assertIn(self.site.sha, submit_posts[0][0])

        posts_before = len(self.site.posts)
        job2 = self._run()
        self.assertEqual(len(self.site.posts), posts_before)

    # ---- Test 2: incomplete report must not vote or submit ----

    def test_2_incomplete_report_no_vote(self):
        self._set_sse({"complete": False, "covered": [], "findings": []})
        job = self._run()
        self.assertNotEqual(job.get('state'), 'MERGED')
        for p in self.site.posts:
            self.assertNotIn('labels', p[1])
        self.assertFalse(any('/submit' in p[0] for p in self.site.posts))
        self.assertEqual(job['result']['verdict'], 'ESCALATE')

    # ---- Test 3: SQL risk pattern triggers HOLD, no model call ----

    def test_3_sql_risk_hold(self):
        self.site.file = 'cleanup.sql'
        self.site.line = 'DELETE FROM users;'
        self.cfg['risk_patterns'] = ['*.sql']
        self._set_sse({"complete": True, "covered": [1], "findings": []})

        job = self._run()
        result = job.get('result', {})
        self.assertEqual(result.get('verdict'), 'HOLD')
        self.assertEqual(self.site.model_calls, 0)
        self.assertEqual(self.server.captured_body, b"")

        db = ledger.Ledger(self.instance.db_path)
        try:
            row = db.get(job['id'])
            findings = row['result']['findings']
            self.assertGreater(len(findings), 0)
            for f in findings:
                self.assertIsInstance(f, dict)
                self.assertNotIn('quote', f)
        finally:
            db.close()

    # ---- Test 4: shadow mode with Java NPE finding ----

    def test_4_shadow_java_npe_escalate(self):
        self.cfg['mode'] = 'shadow'
        self.site.file = 'Foo.java'
        self.site.line = 'int n = x.length();'

        finding = {
            'file': 1, 'line': 1, 'kind': 'NULL',
            'evidence': 'x.length()', 'severity': 'P1',
            'trigger': 'x null', 'impact': 'NPE', 'fix': 'check x',
        }
        report = {"complete": True, "covered": [1], "findings": [finding]}
        self._set_sse(report)

        job = self._run()
        result = job.get('result', {})
        self.assertEqual(result.get('verdict'), 'ESCALATE')
        self.assertFalse(any('/review' in p[0] for p in self.site.posts))
        self.assertFalse(any('/submit' in p[0] for p in self.site.posts))

        job_str = json.dumps(job)
        self.assertNotIn('x null', job_str)
        self.assertNotIn('check x', job_str)
        self.assertNotIn(self.site.line, job_str)
        self.assertFalse(any('/review' in p[0] for p in self.site.posts))
        self.assertFalse(any('/submit' in p[0] for p in self.site.posts))

        detail = console._detail_view(job, True)
        self.assertNotIn('result', detail)

        detail2 = console._detail_view(job, False)
        findings = detail2['result']['findings']
        self.assertGreater(len(findings), 0)
        self.assertEqual(findings[0]['kind'], 'NULL')
        self.assertTrue(
            any('\u4e00' <= c <= '\u9fff' for c in str(findings[0]))
        )

    # ---- Test 5: extra associated members block vote even with clean report ----

    def test_5_extra_members_no_vote(self):
        self.site.group = True
        self._set_sse({"complete": True, "covered": [1], "findings": []})

        job = self._run()
        self.assertNotEqual(job.get('state'), 'MERGED')
        self.assertFalse(any('/review' in p[0] for p in self.site.posts))
        self.assertFalse(any('/submit' in p[0] for p in self.site.posts))


if __name__ == '__main__':
    unittest.main()
