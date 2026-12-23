"""Safety regression tests for shadow_review."""

import json
import os
import shutil
import tempfile
import unittest

import test_full_path as path


class TestSafety(unittest.TestCase):

    def setUp(self):
        self.case = path.TestFullPath()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)

    # 1. Dangerous SQL file with unresolved comment → HOLD, no submit, idempotent
    def test_dangerous_sql_hold_no_submit(self):
        self.case.cfg["auto_merge"] = False
        self.case.cfg["submit_after_vote"] = False
        self.case.cfg["server_guard"] = False
        self.case.site.file = "cleanup.sql"
        self.case.site.line = "DELETE FROM demo;"
        job = self.case._run_process()
        self.assertEqual(job["state"], "HOLD")
        submits = [p for p, _ in self.case.site.posts if p.endswith("/submit")]
        self.assertEqual(len(submits), 0)
        job2 = self.case._run_process()
        self.assertEqual(job2["state"], "HOLD")
        submits2 = [p for p, _ in self.case.site.posts if p.endswith("/submit")]
        self.assertEqual(len(submits2), 0)
        self.assertEqual(len(self.case.site.posts), 1)
        self.assertTrue(self.case.site.posts[0][1]["comments"]["cleanup.sql"][0]["unresolved"])

    # 2. Model 429 + max_retries=0 → HUMAN_REVIEW, reviewers assigned, no vote/submit
    def test_model_429_human_review(self):
        self.case.site.status_code = 429
        self.case.cfg["max_retries"] = 0
        job = self.case._run_process()
        self.assertEqual(job["state"], "HUMAN_REVIEW")
        review_posts = [(p, b) for p, b in self.case.site.posts
                        if p.endswith("/review")]
        reviewer_found = any(
            any(r.get("reviewer") == "owner" for r in b.get("reviewers", []))
            for _, b in review_posts
        )
        self.assertTrue(reviewer_found)
        votes = [b for _, b in review_posts if b.get("labels")]
        self.assertEqual(len(votes), 0)
        submits = [p for p, _ in self.case.site.posts if p.endswith("/submit")]
        self.assertEqual(len(submits), 0)
        before = self.case.site.model_calls
        self.case._run_process()
        self.assertEqual(self.case.site.model_calls, before)

    # 3. CI evidence missing → WAITING_CI; restore → MERGED, no extra model calls
    def test_ci_evidence_missing_then_restored(self):
        empty_dir = tempfile.mkdtemp(dir=self.case.tmpdir)
        orig_ci = self.case.cfg["ci_dir"]
        self.case.cfg["ci_dir"] = empty_dir
        job = self.case._run_process()
        self.assertEqual(job["state"], "WAITING_CI")
        self.case.cfg["ci_dir"] = orig_ci
        self.case._write_ci_evidence()
        before = self.case.site.model_calls
        job2 = self.case._run_process()
        self.assertEqual(job2["state"], "MERGED")
        self.assertEqual(self.case.site.model_calls, before)
        shutil.rmtree(empty_dir, ignore_errors=True)

    # 4a. Tampered CI: unit skipped → no labels/submit, ci_ok=False
    def test_ci_tampered_unit_skipped(self):
        self.case._write_ci_evidence()
        ci_files = [f for f in os.listdir(self.case.ci_dir) if f.endswith(".json")]
        self.assertTrue(len(ci_files) > 0)
        fp = os.path.join(self.case.ci_dir, ci_files[0])
        with open(fp) as fh:
            data = json.load(fh)
        data["checks"]["unit"]["skipped"] = 1
        with open(fp, "w") as fh:
            json.dump(data, fh)
        job = self.case._run_process()
        self.assertFalse(job["result"]["ci_ok"])
        submits = [p for p, _ in self.case.site.posts if p.endswith("/submit")]
        self.assertEqual(len(submits), 0)
        votes = [b for _, b in self.case.site.posts if "labels" in b]
        self.assertEqual(len(votes), 0)

    # 4b. Tampered CI: base_sha mismatch → no labels/submit, ci_ok=False
    def test_ci_tampered_base_sha(self):
        self.case._write_ci_evidence()
        ci_files = [f for f in os.listdir(self.case.ci_dir) if f.endswith(".json")]
        self.assertTrue(len(ci_files) > 0)
        fp = os.path.join(self.case.ci_dir, ci_files[0])
        with open(fp) as fh:
            data = json.load(fh)
        data["base_sha"] = "0" * 40
        with open(fp, "w") as fh:
            json.dump(data, fh)
        job = self.case._run_process()
        self.assertFalse(job["result"]["ci_ok"])
        submits = [p for p, _ in self.case.site.posts if p.endswith("/submit")]
        self.assertEqual(len(submits), 0)
        votes = [b for _, b in self.case.site.posts if "labels" in b]
        self.assertEqual(len(votes), 0)

    # 5. Ledger configure auto_merge=False then close → no approve/submit
    def test_ledger_configure_blocks_submit(self):
        from shadow_review.ledger import Ledger
        db = Ledger(self.case.db_path)
        db.configure({"auto_merge": False}, 1, "qa")
        db.close()
        job = self.case._run_process()
        self.assertNotIn(job["state"], ("APPROVED", "MERGED"))
        submits = [p for p, _ in self.case.site.posts if p.endswith("/submit")]
        self.assertEqual(len(submits), 0)

    # 6. Gerrit auto-merge simulation → MERGED, one +2, zero submit
    def test_gerrit_auto_merge_single_vote(self):
        orig_apply = self.case.site._apply_review

        def patched(sha, body):
            orig_apply(sha, body)
            if self.case.site.voted:
                self.case.site.merged = True

        self.case.site._apply_review = patched
        job = self.case._run_process()
        self.assertEqual(job["state"], "MERGED")
        votes = [b for _, b in self.case.site.posts
                 if b.get("labels", {}).get("Code-Review") == 2]
        self.assertEqual(len(votes), 1)
        submits = [p for p, _ in self.case.site.posts if p.endswith("/submit")]
        self.assertEqual(len(submits), 0)


if __name__ == "__main__":
    unittest.main()
