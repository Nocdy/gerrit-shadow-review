import json
import os
import subprocess
import sys
import unittest

import test_full_path as path


class TestService(unittest.TestCase):
    def setUp(self):
        self.case = path.TestFullPath()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.case.cfg.update(
            mode="shadow", writeback=False, auto_merge=False,
            server_guard=False, submit_after_vote=False,
        )

    def _write_cfg(self, **overrides):
        cfg = dict(self.case.cfg)
        cfg.update(overrides)
        p = os.path.join(self.case.tmpdir, "cfg.json")
        with open(p, "w") as f:
            json.dump(cfg, f)
        return p

    def _run(self, cfg_path, extra=None):
        env = os.environ.copy()
        env["REVIEW_GERRIT_USERNAME"] = "robot"
        env["REVIEW_GERRIT_TOKEN"] = "local-token"
        cmd = [sys.executable, "-m", "shadow_review.service",
               "--config", cfg_path, "--once", "--change", "42"]
        if extra:
            cmd.extend(extra)
        return subprocess.run(cmd, capture_output=True, env=env, timeout=20)

    def _assert_no_secrets(self, proc):
        out = proc.stdout.decode() + proc.stderr.decode()
        self.assertNotIn("test-model-key", out)
        self.assertNotIn("local-token", out)

    def _assert_db_clean(self):
        from shadow_review.ledger import Ledger
        db = Ledger(self.case.db_path)
        jobs = db.list_jobs()
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertEqual(job["state"], "SHADOW_DONE")
        self.assertEqual(job["result"]["verdict"], "PASS")
        self.assertNotIn("result", job.get("id", ""))
        site = self.case.site
        self.assertEqual(site.posts, [])
        self.assertEqual(site.model_calls, 2)

    def test_env_api_key(self):
        cfg_path = self._write_cfg()
        env_extra = ["REVIEW_MODEL_API_KEY=test-model-key"]
        env = os.environ.copy()
        env["REVIEW_GERRIT_USERNAME"] = "robot"
        env["REVIEW_GERRIT_TOKEN"] = "local-token"
        env["REVIEW_MODEL_API_KEY"] = "test-model-key"
        cmd = [sys.executable, "-m", "shadow_review.service",
               "--config", cfg_path, "--once", "--change", "42"]
        proc = subprocess.run(cmd, capture_output=True, env=env, timeout=20)
        self.assertEqual(proc.returncode, 0)
        self._assert_no_secrets(proc)
        stdout = json.loads(proc.stdout)
        self.assertIsInstance(stdout, list)
        self.assertEqual(len(stdout), 1)
        self.assertTrue(stdout[0]["id"])
        self._assert_db_clean()

    def test_api_key_file(self):
        cfg_path = self._write_cfg()
        key_file = os.path.join(self.case.tmpdir, "key.txt")
        with open(key_file, "w") as f:
            f.write("test-model-key\n")
        proc = self._run(cfg_path, ["--api-key-file", key_file])
        self.assertEqual(proc.returncode, 0)
        self._assert_no_secrets(proc)
        stdout = json.loads(proc.stdout)
        self.assertIsInstance(stdout, list)
        self.assertEqual(len(stdout), 1)
        self.assertTrue(stdout[0]["id"])
        self._assert_db_clean()

    def test_api_key_arg(self):
        cfg_path = self._write_cfg()
        proc = self._run(cfg_path, ["--api-key", "test-model-key"])
        self.assertEqual(proc.returncode, 0)
        self._assert_no_secrets(proc)
        stdout = json.loads(proc.stdout)
        self.assertIsInstance(stdout, list)
        self.assertEqual(len(stdout), 1)
        self.assertTrue(stdout[0]["id"])
        self._assert_db_clean()

    def test_reject_api_key_in_config(self):
        cfg_path = self._write_cfg(api_key="test-model-key")
        proc = self._run(cfg_path)
        self.assertNotEqual(proc.returncode, 0)
        self._assert_no_secrets(proc)
        self.assertEqual(self.case.site.model_calls, 0)

    def test_reject_multiline_key_file(self):
        cfg_path = self._write_cfg()
        key_file = os.path.join(self.case.tmpdir, "bad_key.txt")
        with open(key_file, "w") as f:
            f.write("line1\nline2\n")
        proc = self._run(cfg_path, ["--api-key-file", key_file])
        self.assertNotEqual(proc.returncode, 0)
        self._assert_no_secrets(proc)
        self.assertEqual(self.case.site.model_calls, 0)


if __name__ == "__main__":
    unittest.main()
