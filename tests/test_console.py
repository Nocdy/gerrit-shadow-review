import unittest, unittest.mock, os, json, tempfile, threading, urllib.request, urllib.error
from shadow_review.ledger import Ledger
from shadow_review.console import make_server

def _snap(change=42, project='demo'):
    return dict(instance='local', project=project, change=change, patch_set=1,
        revision_sha='a'*40, base_sha='b'*40, parent_sha='c'*40, branch='master',
        uploader_id='u1', lines=10, status='NEW', wip=False, mergeable=True,
        submittable=True, independent=True, blocked=False, ai_vote=False,
        can_vote=True, can_submit=True, requirement_id='r1', build_branch='master',
        changed_lines=10, complete=True)

def _cfg(db_path):
    return dict(project='demo', gerrit_url='https://gerrit.example.com', db=db_path,
        model_url='https://api.example.com/v1/chat/completions', model_name='m',
        mode='shadow', writeback=False, auto_merge=False, server_guard=True,
        allow_branches=['master'], deny_branches=[], exempt_ids=[], reviewers=[],
        ci_dir='/tmp/ci', poll_seconds=60, max_files=100, max_lines=1000,
        risk_patterns=[], deadline_seconds=300, max_calls=10, max_tokens=4096,
        max_retries=3, verify_type='ci')

def _req(url, method='GET', token=None, body=None):
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header('Content-Type', 'application/json')
    if token:
        req.add_header('Authorization', f'Bearer {token}')
    try:
        resp = urllib.request.urlopen(req, timeout=5)
        raw = resp.read().decode()
        return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        return e.code, json.loads(raw) if raw else {}

class TestConsole(unittest.TestCase):
    def setUp(self):
        cls = self
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db_path = os.path.join(cls.tmp.name, 'ledger.db')
        cls.cfg = _cfg(cls.db_path)
        cls.db = Ledger(cls.db_path)
        snap = _snap()
        cls.db.observe(snap, 'STANDARD', cls.cfg)
        jobs = cls.db.list_jobs()
        cls.job = jobs[0]
        cls.job['state'] = 'SHADOW_DONE'
        cls.job['result'] = dict(verdict='HOLD', findings=[], reasons=['test-marker'],
                                 risk='HIGH', ci_ok=True, would_submit=False)
        cls.job = cls.db.save(cls.job)
        cls.admin_tok = 'admin-secret-xyz'
        cls.viewer_tok = 'viewer-secret-abc'
        cls._env_patch = unittest.mock.patch.dict(os.environ, {
            'REVIEW_ADMIN_TOKEN': cls.admin_tok,
            'REVIEW_VIEWER_TOKEN': cls.viewer_tok,
        })
        cls._env_patch.start()
        cls.srv = make_server(cls.cfg, cls.db, '127.0.0.1', 0)
        cls.port = cls.srv.server_address[1]
        cls.base = f'http://127.0.0.1:{cls.port}'
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.thread.join(timeout=5)
        self.db.close()
        self._env_patch.stop()
        self.tmp.cleanup()

    def test_overview_no_token_401(self):
        code, _ = _req(f'{self.base}/api/overview')
        self.assertEqual(code, 401)

    def test_review_blind_with_viewer(self):
        jid = self.job['id']
        code, body = _req(f'{self.base}/api/reviews/{jid}', token=self.viewer_tok)
        self.assertEqual(code, 200)
        self.assertEqual(body.get('state'), 'BLIND')
        self.assertNotIn('result', body)
        self.assertNotIn('test-marker', json.dumps(body))

    def test_action_viewer_403_admin_200(self):
        jid = self.job['id']
        ver = self.job['version']
        payload = dict(action='PASS', version=ver, reason='manual review',
                       request_id='unique-123')
        code, _ = _req(f'{self.base}/api/reviews/{jid}/actions',
                       method='POST', token=self.viewer_tok, body=payload)
        self.assertEqual(code, 403)
        code2, body2 = _req(f'{self.base}/api/reviews/{jid}/actions',
                            method='POST', token=self.admin_tok, body=payload)
        self.assertEqual(code2, 200)
        code3, body3 = _req(f'{self.base}/api/reviews/{jid}', token=self.admin_tok)
        self.assertEqual(code3, 200)
        self.assertEqual(body3.get('human'), 'PASS')
        self.assertEqual(body3.get('result', {}).get('verdict'), 'HOLD')

    def test_action_stale_version_409(self):
        jid = self.job['id']
        stale_ver = self.job['version'] - 1
        payload = dict(action='HOLD', version=stale_ver, reason='stale',
                       request_id='unique-456')
        code, _ = _req(f'{self.base}/api/reviews/{jid}/actions',
                       method='POST', token=self.admin_tok, body=payload)
        self.assertEqual(code, 409)

    def test_policy_viewer_put_403_admin_cannot_exceed(self):
        code, body = _req(f'{self.base}/api/policy', token=self.viewer_tok)
        self.assertEqual(code, 200)
        self.assertIn('policy_version', body)
        code2, _ = _req(f'{self.base}/api/policy', method='PUT',
                        token=self.viewer_tok, body=dict(auto_merge=True))
        self.assertEqual(code2, 403)
        code3, body3 = _req(f'{self.base}/api/policy', method='PUT',
                            token=self.admin_tok, body=dict(
                                version=body['policy_version'],
                                writeback=True, auto_merge=False))
        self.assertNotEqual(code3, 200)

if __name__ == '__main__':
    unittest.main()
