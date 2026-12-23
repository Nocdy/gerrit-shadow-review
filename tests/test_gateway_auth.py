import unittest
import os
from unittest.mock import patch
from shadow_review import model
from site_fixture import Site

class TestGatewayAuth(unittest.TestCase):
    def setUp(self):
        self.snap = {
            'instance': 'test', 'project': 'demo', 'change': 42, 'patch_set': 1,
            'revision_sha': 'a' * 40, 'base_sha': 'b' * 40,
            'branch': 'develop', 'uploader_id': 19,
            'lines': {'Foo.java': {'1': 'int a = 1;'}}
        }

    def test_env_priority_and_auth(self):
        # 1. Test explicit api_key override (highest priority)
        with Site() as site:
            # Even if env is wrong, explicit key works
            with patch.dict(os.environ, {"REVIEW_MODEL_API_KEY": "wrong"}, clear=True):
                res = model.review(self.snap, None, site.model_url, 'local',
                                   api_key="test-model-key", require_key=True)
                self.assertEqual(res, {'complete': True, 'findings': []})

        # 2. Test REVIEW_MODEL_API_KEY priority
        with Site() as site:
            with patch.dict(os.environ, {
                "REVIEW_MODEL_API_KEY": "test-model-key",
                "OPENAI_API_KEY": "wrong",
                "REVIEW_MODEL_TOKEN": "wrong"
            }, clear=True):
                res = model.review(self.snap, None, site.model_url, 'local', require_key=True)
                self.assertEqual(res, {'complete': True, 'findings': []})

        # 3. Test OPENAI_API_KEY fallback (clear higher-priority vars)
        with Site() as site:
            with patch.dict(os.environ, {
                "OPENAI_API_KEY": "test-model-key"
            }, clear=True):
                res = model.review(self.snap, None, site.model_url, 'local', require_key=True)
                self.assertEqual(res, {'complete': True, 'findings': []})

        # 4. Test REVIEW_MODEL_TOKEN fallback (clear higher-priority vars)
        with Site() as site:
            with patch.dict(os.environ, {
                "REVIEW_MODEL_TOKEN": "test-model-key"
            }, clear=True):
                res = model.review(self.snap, None, site.model_url, 'local', require_key=True)
                self.assertEqual(res, {'complete': True, 'findings': []})

    def test_auth_failures(self):
        with Site() as site:
            # Wrong key -> GatewayError (auth)
            with patch.dict(os.environ, {"REVIEW_MODEL_API_KEY": "bad-key"}, clear=True):
                with self.assertRaises(model.GatewayError) as cm:
                    model.review(self.snap, None, site.model_url, 'local', require_key=True)
                self.assertEqual(cm.exception.kind, 'auth')
                self.assertNotIn("bad-key", str(cm.exception))

            # Missing key -> GatewayError (auth)
            with patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(model.GatewayError) as cm:
                    model.review(self.snap, None, site.model_url, 'local', require_key=True)
                self.assertEqual(cm.exception.kind, 'auth')

    def test_rate_limit(self):
        with Site() as site:
            # Simulate 429 via site status
            with patch.object(site, 'status_code', 429):
                with patch.dict(os.environ, {"REVIEW_MODEL_API_KEY": "test-model-key"}, clear=True):
                    with self.assertRaises(model.GatewayError) as cm:
                        model.review(self.snap, None, site.model_url, 'local', require_key=True)
                    self.assertEqual(cm.exception.kind, 'rate')
                    self.assertGreaterEqual(cm.exception.retry_after, 90)

if __name__ == '__main__':
    unittest.main()
