import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _write(path, data):
    with open(path, "w") as fh:
        json.dump(data, fh)


def _run(*args):
    return subprocess.run(
        [sys.executable, "-m", "shadow_review", *[str(a) for a in args]],
        capture_output=True, text=True, cwd=ROOT,
    )


def _fixture():
    return {
        "instance": "local", "project": "demo", "branch": "develop",
        "uploader_id": 19, "change": 42, "patch_set": 1,
        "revision_sha": "a" * 40, "base_sha": "b" * 40,
        "lines": {"x.java": {"1": "int x;"}},
    }


def _ci(sha):
    return {
        "revision_sha": sha, "base_sha": "b" * 40,
        "status": "SUCCESS", "required_passed": True,
    }


def _replay():
    return {"complete": True, "findings": []}


def _exempt():
    return ["--exempt-instance", "local", "--exempt-project", "demo", "--exempt-id", "19"]


class TestShadowCLI(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = os.path.join(self._tmp.name, "s.db")
        self.fx = os.path.join(self._tmp.name, "f.json")
        self.ci = os.path.join(self._tmp.name, "c.json")
        self.rp = os.path.join(self._tmp.name, "r.json")
        _write(self.fx, _fixture())
        _write(self.ci, _ci("a" * 40))
        _write(self.rp, _replay())

    def _run_cmd(self, *a):
        return _run(*a, "--db", self.db)

    def _review(self, *extra):
        r = _run("run", "--db", self.db, "--fixture", self.fx,
                 "--ci", self.ci, "--replay", self.rp, *extra)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip())

    def test_normal_flow(self):
        out = self._review()
        self.assertEqual(set(out), {"task_id", "status"})
        tid = out["task_id"]
        r = _run("compare", "--db", self.db, "--task", tid)
        self.assertNotEqual(r.returncode, 0)
        r = _run("human", "--db", self.db, "--task", tid, "--verdict", "PASS")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = _run("human", "--db", self.db, "--task", tid, "--verdict", "HOLD")
        self.assertNotEqual(r.returncode, 0)
        r = _run("compare", "--db", self.db, "--task", tid)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout.strip())
        self.assertEqual(d["verdict"], "PASS")
        self.assertTrue(d["agreement"])
        self.assertTrue(d["would_submit"])

    def test_exempt_missing_replay(self):
        os.remove(self.rp)
        out = self._review(*_exempt())
        tid = out["task_id"]
        _run("human", "--db", self.db, "--task", tid, "--verdict", "PASS")
        r = _run("compare", "--db", self.db, "--task", tid)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout.strip())
        self.assertEqual(d["route"], "EXEMPT")
        self.assertIsNone(d["verdict"])
        self.assertIsNone(d["agreement"])

    def test_no_exempt_other_repo(self):
        fx = {"instance": "local", "project": "other", "branch": "develop",
              "uploader_id": 19, "change": 42, "patch_set": 1,
              "revision_sha": "a" * 40, "base_sha": "b" * 40,
              "lines": {"x.java": {"1": "int x;"}}}
        p = os.path.join(self._tmp.name, "o.json")
        _write(p, fx)
        out = self._review("--fixture", p, *_exempt())
        tid = out["task_id"]
        _run("human", "--db", self.db, "--task", tid, "--verdict", "PASS")
        r = _run("compare", "--db", self.db, "--task", tid)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout.strip())
        self.assertEqual(d["route"], "STANDARD")

    def test_old_ci_blocks_submit(self):
        _write(self.ci, _ci("z" * 40))
        out = self._review()
        tid = out["task_id"]
        _run("human", "--db", self.db, "--task", tid, "--verdict", "PASS")
        r = _run("compare", "--db", self.db, "--task", tid)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout.strip())
        self.assertFalse(d["ci_ok"])
        self.assertFalse(d["would_submit"])

    def test_dedup_and_reject(self):
        o1 = self._review(*_exempt())
        o2 = self._review(*_exempt())
        self.assertEqual(o1["task_id"], o2["task_id"])
        fx2 = {**_fixture(), "patch_set": 2, "revision_sha": "c" * 40}
        p2 = os.path.join(self._tmp.name, "n.json")
        _write(p2, fx2)
        _write(self.ci, _ci("c" * 40))
        o3 = self._review("--fixture", p2, *_exempt())
        self.assertNotEqual(o1["task_id"], o3["task_id"])
        r = _run("compare", "--db", self.db, "--task", o3["task_id"])
        self.assertNotEqual(r.returncode, 0)
        _write(self.rp, {**_replay(), "complete": False})
        r = _run("run", "--db", self.db, "--fixture", self.fx,
                 "--ci", self.ci, "--replay", self.rp, *_exempt())
        self.assertNotEqual(r.returncode, 0)
