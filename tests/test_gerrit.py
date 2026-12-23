import os
import unittest
from unittest.mock import patch
from site_fixture import Site
from shadow_review.gerrit import Gerrit


def _cfg(site, **overrides):
    cfg = {
        'project': 'demo',
        'gerrit_url': site.url,
        'db': 'test.db',
        'mode': 'shadow',
        'writeback': False,
        'approval_label': 'Code-Review',
        'can_submit_attested': True,
    }
    cfg.update(overrides)
    return cfg


class TestGerrit(unittest.TestCase):

    @patch.dict(os.environ, {'REVIEW_GERRIT_USERNAME': 'robot', 'REVIEW_GERRIT_TOKEN': 'local-token'})
    def test_changes_returns_list(self):
        with Site() as site:
            cfg = _cfg(site)
            c = Gerrit(cfg)
            self.assertEqual(c.changes(), [42])

    @patch.dict(os.environ, {'REVIEW_GERRIT_USERNAME': 'robot', 'REVIEW_GERRIT_TOKEN': 'local-token'})
    def test_snapshot_fields(self):
        with Site() as site:
            cfg = _cfg(site)
            c = Gerrit(cfg)
            snap = c.snapshot(42)
            self.assertEqual(snap['uploader_id'], 19)
            self.assertEqual(snap['self_account_id'], 7)
            self.assertTrue(snap['only_ai_missing'])
            self.assertTrue(snap['complete'])
            self.assertEqual(snap['lines'], {'Foo.java': {'1': 'int count = 0;'}})
            self.assertTrue(snap['can_vote'])
            self.assertTrue(snap['independent'])

    @patch.dict(os.environ, {'REVIEW_GERRIT_USERNAME': 'robot', 'REVIEW_GERRIT_TOKEN': 'local-token'})
    def test_snapshot_not_independent(self):
        with Site() as site:
            site.group = True
            cfg = _cfg(site)
            c = Gerrit(cfg)
            snap = c.snapshot(42)
            self.assertFalse(snap['independent'])

    @patch.dict(os.environ, {'REVIEW_GERRIT_USERNAME': 'robot', 'REVIEW_GERRIT_TOKEN': 'local-token'})
    def test_snapshot_blocked(self):
        with Site() as site:
            site.hidden = 2
            cfg = _cfg(site)
            c = Gerrit(cfg)
            snap = c.snapshot(42)
            self.assertFalse(snap['independent'])

    @patch.dict(os.environ, {'REVIEW_GERRIT_USERNAME': 'robot', 'REVIEW_GERRIT_TOKEN': 'local-token'})
    def test_snapshot_blocked_by_block(self):
        with Site() as site:
            site.block = True
            cfg = _cfg(site)
            c = Gerrit(cfg)
            snap = c.snapshot(42)
            self.assertTrue(snap['blocked'])

    @patch.dict(os.environ, {'REVIEW_GERRIT_USERNAME': 'robot', 'REVIEW_GERRIT_TOKEN': 'local-token'})
    def test_uploader_not_service_account(self):
        with Site() as site:
            site.uploader = None
            cfg = _cfg(site)
            c = Gerrit(cfg)
            snap = c.snapshot(42)
            self.assertNotEqual(snap['uploader_id'], 7)

    @patch.dict(os.environ, {'REVIEW_GERRIT_USERNAME': 'robot', 'REVIEW_GERRIT_TOKEN': 'local-token'})
    def test_shadow_mode_rejects_post(self):
        with Site() as site:
            cfg = _cfg(site)
            c = Gerrit(cfg)
            with self.assertRaises(ValueError):
                c.post('/changes/42/revisions/' + site.sha + '/review',
                       {'labels': {'Code-Review': 2}})
            self.assertEqual(site.posts, [])

    @patch.dict(os.environ, {'REVIEW_GERRIT_USERNAME': 'robot', 'REVIEW_GERRIT_TOKEN': 'local-token'})
    def test_live_writeback_no_auto_merge_rejects_vote(self):
        with Site() as site:
            cfg = _cfg(site, mode='live', writeback=True, auto_merge=False)
            c = Gerrit(cfg)
            with self.assertRaises(ValueError):
                c.post('/changes/42/revisions/' + site.sha + '/review',
                       {'labels': {'Code-Review': 2}})
            self.assertEqual(site.posts, [])

    @patch.dict(os.environ, {'REVIEW_GERRIT_USERNAME': 'robot', 'REVIEW_GERRIT_TOKEN': 'local-token'})
    def test_rejects_negative_vote(self):
        with Site() as site:
            cfg = _cfg(site, mode='live', writeback=True, auto_merge=True, server_guard=True)
            c = Gerrit(cfg)
            with self.assertRaises(ValueError):
                c.post('/changes/42/revisions/' + site.sha + '/review',
                       {'labels': {'Code-Review': -1}})
            self.assertEqual(site.posts, [])

    @patch.dict(os.environ, {'REVIEW_GERRIT_USERNAME': 'robot', 'REVIEW_GERRIT_TOKEN': 'local-token'})
    def test_rejects_verified_label(self):
        with Site() as site:
            cfg = _cfg(site, mode='live', writeback=True, auto_merge=True, server_guard=True)
            c = Gerrit(cfg)
            with self.assertRaises(ValueError):
                c.post('/changes/42/revisions/' + site.sha + '/review',
                       {'labels': {'Verified': 1}})
            self.assertEqual(site.posts, [])

    @patch.dict(os.environ, {'REVIEW_GERRIT_USERNAME': 'robot', 'REVIEW_GERRIT_TOKEN': 'local-token'})
    def test_rejects_float_score(self):
        with Site() as site:
            cfg = _cfg(site, mode='live', writeback=True, auto_merge=True, server_guard=True)
            c = Gerrit(cfg)
            with self.assertRaises(ValueError):
                c.post('/changes/42/revisions/' + site.sha + '/review',
                       {'labels': {'Code-Review': 1.5}})
            self.assertEqual(site.posts, [])

    @patch.dict(os.environ, {'REVIEW_GERRIT_USERNAME': 'robot', 'REVIEW_GERRIT_TOKEN': 'local-token'})
    def test_rejects_vote_in_comments(self):
        with Site() as site:
            cfg = _cfg(site, mode='live', writeback=True, auto_merge=True, server_guard=True)
            c = Gerrit(cfg)
            with self.assertRaises(ValueError):
                c.post('/changes/42/revisions/' + site.sha + '/review',
                       {'labels': {'Code-Review': 2}, 'comments': [{'message': 'LGTM', 'labels': {'Code-Review': 2}}]})
            self.assertEqual(site.posts, [])

    @patch.dict(os.environ, {'REVIEW_GERRIT_USERNAME': 'robot', 'REVIEW_GERRIT_TOKEN': 'local-token'})
    def test_rejects_non_revision_url(self):
        with Site() as site:
            cfg = _cfg(site, mode='live', writeback=True, auto_merge=True, server_guard=True)
            c = Gerrit(cfg)
            with self.assertRaises(ValueError):
                c.post('/changes/42/submit', {})
            self.assertEqual(site.posts, [])


if __name__ == '__main__':
    unittest.main()
