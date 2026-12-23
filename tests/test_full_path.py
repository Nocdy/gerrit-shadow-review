import unittest
import time
import tempfile
import os
import json
import hashlib
from unittest.mock import patch
from site_fixture import Site
from shadow_review import engine, ledger, gerrit


class TestFullPath(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmpdir, 'jobs.db')
        self.ci_dir = os.path.join(self.tmpdir, 'ci')
        os.makedirs(self.ci_dir, exist_ok=True)
        self.site = Site()
        self.site.__enter__()
        self.cfg = {
            'project': 'demo',
            'gerrit_url': self.site.url,
            'db': self.db_path,
            'model_url': self.site.model_url,
            'model_name': 'local',
            'mode': 'live',
            'writeback': True,
            'auto_merge': True,
            'submit_after_vote': True,
            'server_guard': True,
            'can_submit_attested': True,
            'approval_label': 'Code-Review',
            'approval_requirement': 'Code-Review',
            'allow_branches': ['develop'],
            'deny_branches': ['main', 'master', 'release/*', 'hotfix/*'],
            'exempt_ids': [],
            'reviewers': ['owner'],
            'max_files': 15,
            'max_lines': 500,
            'risk_patterns': [],
            'poll_seconds': 30,
            'deadline_seconds': 3600,
            'max_calls': 10,
            'max_tokens': 100000,
            'max_retries': 3,
            'verify_type': 'ci',
            'ci_dir': self.ci_dir,
            'required_checks': ['unit'],
            'verify_profile': 'default',
            'evidence_ttl_seconds': 3600,
        }
        self._write_ci_evidence()

    def tearDown(self):
        self.site.__exit__(None, None, None)
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write_ci_evidence(self):
        sha = self.site.sha
        base = self.site.base
        fname = f"42-1-{sha}-{base}.json"
        evidence = {
            "project": "demo",
            "revision_sha": sha,
            "base_sha": base,
            "profile": "default",
            "status": "SUCCESS",
            "completed_at": time.time(),
            "checks": {
                "unit": {"status": "SUCCESS", "run": 10, "failed": 0, "skipped": 0}
            }
        }
        with open(os.path.join(self.ci_dir, fname), 'w') as f:
            json.dump(evidence, f)

    def _run_process(self, api_key='test-model-key'):
        with patch.dict(os.environ, {
            'REVIEW_GERRIT_USERNAME': 'robot',
            'REVIEW_GERRIT_TOKEN': 'local-token',
        }):
            db = ledger.Ledger(self.db_path)
            client = gerrit.Gerrit(self.cfg)
            job = engine.process(self.cfg, db, client, 42, api_key=api_key)
            db.close()
            return job

    def test_1_normal_green_path(self):
        """Normal version green path: +2 vote, submit with correct SHA, MERGED state."""
        job = self._run_process()
        self.assertIsNotNone(job, "Job should not be None")
        self.assertEqual(job.get('state'), 'MERGED', f"Expected MERGED state, got {job.get('state')}")
        
        # Check Gerrit POSTs: should have +2 review and submit
        posts = self.site.posts
        review_posts = [p for p in posts if '/review' in p[0]]
        submit_posts = [p for p in posts if '/submit' in p[0]]
        
        self.assertEqual(len(review_posts), 1, f"Expected 1 review post, got {len(review_posts)}")
        self.assertEqual(len(submit_posts), 1, f"Expected 1 submit post, got {len(submit_posts)}")
        
        # Verify review has Code-Review +2
        review_body = review_posts[0][1]
        self.assertEqual(review_body.get('labels'), {'Code-Review': 2}, "Review labels should be exactly {'Code-Review': 2}")
        
        # Verify submit uses correct SHA in path
        self.assertIn(self.site.sha, submit_posts[0][0], "Submit path should reference correct SHA")
        self.assertEqual(submit_posts[0][1], {}, "Submit body should be empty dict")
        
        # Restart with new Ledger, same DB, process again - no second remote action
        posts_before = len(self.site.posts)
        job2 = self._run_process()
        posts_after = len(self.site.posts)
        self.assertEqual(posts_before, posts_after, "No new remote actions on restart")

    def test_2_blocked_scenarios(self):
        """group=True, hidden>0, block=True, branch='main' should never approve or submit."""
        # Test group=True
        self.site.group = True
        self.db_path = os.path.join(self.tmpdir, 'jobs_group.db')
        self.cfg['db'] = self.db_path
        job = self._run_process()
        self.assertNotEqual(job.get('state'), 'MERGED', "group=True should not merge")
        self.assertFalse(any('/submit' in p[0] for p in self.site.posts), "group=True should not submit")
        self.assertFalse(any('labels' in p[1] for p in self.site.posts if '/review' in p[0]), "group=True should not have labels")
        
        # Reset
        self.site.group = False
        self.site.posts.clear()
        
        # Test hidden>0
        self.site.hidden = 5
        self.db_path = os.path.join(self.tmpdir, 'jobs_hidden.db')
        self.cfg['db'] = self.db_path
        job = self._run_process()
        self.assertNotEqual(job.get('state'), 'MERGED', "hidden>0 should not merge")
        self.assertFalse(any('/submit' in p[0] for p in self.site.posts), "hidden>0 should not submit")
        self.assertFalse(any('labels' in p[1] for p in self.site.posts if '/review' in p[0]), "hidden>0 should not have labels")
        
        # Reset
        self.site.hidden = 0
        self.site.posts.clear()
        
        # Test block=True
        self.site.block = True
        self.db_path = os.path.join(self.tmpdir, 'jobs_block.db')
        self.cfg['db'] = self.db_path
        job = self._run_process()
        self.assertNotEqual(job.get('state'), 'MERGED', "block=True should not merge")
        self.assertFalse(any('/submit' in p[0] for p in self.site.posts), "block=True should not submit")
        self.assertFalse(any('labels' in p[1] for p in self.site.posts if '/review' in p[0]), "block=True should not have labels")
        
        # Reset
        self.site.block = False
        self.site.posts.clear()
        
        # Test branch='main' (denied)
        self.site.branch = 'main'
        self.db_path = os.path.join(self.tmpdir, 'jobs_main.db')
        self.cfg['db'] = self.db_path
        job = self._run_process()
        self.assertNotEqual(job.get('state'), 'MERGED', "branch='main' should not merge")
        self.assertFalse(any('/submit' in p[0] for p in self.site.posts), "branch='main' should not submit")
        self.assertFalse(any('labels' in p[1] for p in self.site.posts if '/review' in p[0]), "branch='main' should not have labels")

    def test_3_advance_on_vote(self):
        """advance_on_vote=True: after +2, SHA changes, should never submit."""
        self.site.advance_on_vote = True
        original_sha = self.site.sha
        
        job = self._run_process()
        
        # After advance_on_vote, SHA should have changed
        self.assertNotEqual(self.site.sha, original_sha, "SHA should change after vote")
        
        # Should not have submitted
        submit_posts = [p for p in self.site.posts if '/submit' in p[0]]
        self.assertEqual(len(submit_posts), 0, "Should not submit after SHA change")

    def test_4_exempt_ids(self):
        """exempt_ids=[19] with voted=True: zero model, zero vote, single submit, verdict=None."""
        self.cfg['exempt_ids'] = [19]
        self.site.voted = True
        
        job = self._run_process()
        
        # Should have submitted without voting
        submit_posts = [p for p in self.site.posts if '/submit' in p[0]]
        review_posts = [p for p in self.site.posts if '/review' in p[0]]
        
        self.assertEqual(len(submit_posts), 1, "Exempt should submit once")
        self.assertEqual(len(review_posts), 0, "Exempt should not vote")
        self.assertEqual(self.site.model_calls, 0, "Exempt should not call model")
        
        # verdict should be None for exempt
        result = job.get('result', {})
        self.assertIsNone(result.get('verdict'), "Exempt verdict should be None")
        
        # Reset and test voted=False with new db
        self.site.merged = False
        self.site.posts.clear()
        self.site.voted = False
        self.site.model_calls = 0
        self.db_path = os.path.join(self.tmpdir, 'jobs_exempt2.db')
        self.cfg['db'] = self.db_path
        
        job = self._run_process()
        submit_posts = [p for p in self.site.posts if '/submit' in p[0]]
        review_posts = [p for p in self.site.posts if '/review' in p[0]]
        self.assertEqual(len(submit_posts), 0, "Exempt with voted=False should not submit")
        self.assertEqual(len(review_posts), 0, "Exempt with voted=False should not vote")

    def test_5_429_rate_limit(self):
        """429 response: WAITING_MODEL state, restart doesn't increase model count."""
        self.site.status_code = 429
        
        job = self._run_process()
        self.assertEqual(job.get('state'), 'WAITING_MODEL', f"Expected WAITING_MODEL, got {job.get('state')}")
        
        model_calls_before = self.site.model_calls
        
        # Restart and process again
        job2 = self._run_process()
        model_calls_after = self.site.model_calls
        
        self.assertEqual(model_calls_before, model_calls_after, "Model count should not increase on restart after 429")
        
        # No actions should have been taken
        self.assertEqual(len(self.site.posts), 0, "No Gerrit actions on 429")

    def test_6_shadow_mode_and_sql(self):
        """Shadow mode with SQL file: HOLD, no Gerrit writes. Live mode with SQL: unresolved comments."""
        # Shadow mode test
        self.cfg['mode'] = 'shadow'
        self.site.file = 'cleanup.sql'
        self.site.line = 'DELETE FROM demo;'
        
        job = self._run_process()
        self.assertEqual(job.get('state'), 'SHADOW_DONE', f"Shadow SQL should SHADOW_DONE, got {job.get('state')}")
        self.assertEqual(job.get('result', {}).get('verdict'), 'HOLD', f"Shadow verdict should be HOLD, got {job.get('result', {}).get('verdict')}")
        self.assertEqual(len(self.site.posts), 0, "Shadow mode should not write to Gerrit")
        
        # Reset for live mode
        self.cfg['mode'] = 'live'
        self.site.posts.clear()
        self.db_path = os.path.join(self.tmpdir, 'jobs_live_sql.db')
        self.cfg['db'] = self.db_path
        
        # Live mode with SQL
        job = self._run_process()
        
        # Should have review with comments about SQL
        review_posts = [p for p in self.site.posts if '/review' in p[0]]
        self.assertGreater(len(review_posts), 0, "Live SQL should have review comments")
        
        # Check for unresolved comments
        review_body = review_posts[0][1]
        comments = review_body.get('comments', {})
        self.assertIn('cleanup.sql', comments, "Should have comment on cleanup.sql")
        self.assertEqual(comments['cleanup.sql'][0].get('line'), 1, "Comment line should be 1")
        self.assertTrue(comments['cleanup.sql'][0].get('unresolved'), "Comment should be unresolved")
        self.assertNotIn('labels', review_body, "SQL should not have labels")

    def test_7_lost_submit_response(self):
        """Lost submit response: restart doesn't duplicate submit."""
        self.site.lose_submit = True
        
        job = self._run_process()
        
        # Count submit attempts
        submit_posts = [p for p in self.site.posts if '/submit' in p[0]]
        submit_count_before = len(submit_posts)
        self.assertGreaterEqual(submit_count_before, 1, "Should have at least one submit attempt")
        
        # Restart and process again
        job2 = self._run_process()
        
        submit_posts_after = [p for p in self.site.posts if '/submit' in p[0]]
        submit_count_after = len(submit_posts_after)
        
        # Should not have duplicate submit (idempotency)
        self.assertEqual(submit_count_before, submit_count_after, "Should not duplicate submit on restart")
        self.assertEqual(job2.get('state'), 'MERGED', "After restart should be MERGED")

    def test_8_submit_after_vote_false(self):
        """submit_after_vote=False: only vote, no submit."""
        self.cfg['submit_after_vote'] = False
        
        job = self._run_process()
        
        # Should have review but no submit
        review_posts = [p for p in self.site.posts if '/review' in p[0]]
        submit_posts = [p for p in self.site.posts if '/submit' in p[0]]
        
        self.assertEqual(len(review_posts), 1, "Should have exactly one review vote")
        self.assertEqual(len(submit_posts), 0, "Should not submit when submit_after_vote=False")
        self.assertEqual(review_posts[0][1].get('labels'), {'Code-Review': 2}, "Review should have +2 vote")


if __name__ == '__main__':
    unittest.main()
