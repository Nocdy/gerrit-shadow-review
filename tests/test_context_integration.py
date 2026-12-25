import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from shadow_review import context_index, analysis, compact


class ChainTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("git"), "git required")
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = self._tmp.name
        self.outdir = os.path.join(self._tmp.name, "ctx")
        os.makedirs(self.outdir)

        def git(*a):
            subprocess.run(
                ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid"] + list(a),
                cwd=self.repo, check=True, capture_output=True,
            )

        git("init")
        self.files = {
            "Controller.java": (
                "package demo;\n"
                "public class Controller {\n"
                "    private OrderService service;\n"
                "    public String show(long id) {\n"
                "        return service.load(id);\n"
                "    }\n"
                "}\n"
            ),
            "OrderService.java": (
                "package demo;\n"
                "interface OrderService {\n"
                "    String load(long id);\n"
                "}\n"
            ),
            "ServiceImpl.java": (
                "package demo;\n"
                "public class ServiceImpl implements OrderService {\n"
                "    private OrderMapper mapper;\n"
                "    public String load(long id) {\n"
                "        return mapper.find(id);\n"
                "    }\n"
                "}\n"
            ),
            "OrderMapper.java": (
                "package demo;\n"
                "interface OrderMapper {\n"
                "    String find(long id);\n"
                "}\n"
            ),
            "OrderMapper.xml": (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<mapper namespace="demo.OrderMapper">\n'
                '    <select id="find">\n'
                "        SELECT name FROM orders WHERE id = #{id}\n"
                "    </select>\n"
                "</mapper>\n"
            ),
            "schema.sql": (
                "CREATE TABLE orders (id BIGINT, name VARCHAR(20));\n"
            ),
            "Decoy.java": (
                "package demo;\n"
                "class Decoy {\n"
                "    String find(long id) {\n"
                "        return null;\n"
                "    }\n"
                "}\n"
            ),
        }
        for name, content in self.files.items():
            path = os.path.join(self.repo, name)
            with open(path, "w") as f:
                f.write(content)
        git("add", ".")
        git("commit", "-m", "init")
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=self.repo, check=True, capture_output=True, text=True,
        )
        self.sha = result.stdout.strip().lower()

        self.cfg = {
            "project": "demo",
            "review_profile": "slow",
            "context_dir": self.outdir,
            "context_depth": 5,
            "context_nodes": 20,
            "context_bytes": 12500,
            "batch_files": 1,
            "batch_bytes": 16000,
            "max_tokens": 150000,
            "model_name": "mock",
            "model_url": "http://127.0.0.1:1/v1/chat/completions",
            "risk_patterns": [],
        }

        ctrl_lines = self.files["Controller.java"].splitlines()
        xml_lines = self.files["OrderMapper.xml"].splitlines()
        ctrl_return_line = next(
            i + 1 for i, l in enumerate(ctrl_lines) if "return service.load(id);" in l
        )
        xml_select_line = next(
            i + 1 for i, l in enumerate(xml_lines) if "SELECT name FROM orders" in l
        )
        self.snap = {
            "project": "demo",
            "revision_sha": self.sha,
            "complete": True,
            "changed_lines": 2,
            "lines": {
                "Controller.java": {
                    str(ctrl_return_line): ctrl_lines[ctrl_return_line - 1],
                },
                "OrderMapper.xml": {
                    str(xml_select_line): xml_lines[xml_select_line - 1],
                },
            },
        }

    def _run_assess(self, cfg=None, snap=None, checks=None, mock_review=None):
        cfg = cfg or self.cfg
        snap = snap or self.snap
        checks = checks if checks is not None else {"deadline": time.time() + 90}
        mock_review = mock_review or patch(
            "shadow_review.model.review",
            return_value={"complete": True, "findings": []},
        )
        with mock_review as m:
            result = analysis.assess(cfg, snap, checks, api_key="fake-only")
        return result, checks, m

    def test_two_batches_four_calls(self):
        context_index.build(self.repo, "demo", self.sha, self.outdir)
        checks2 = {"deadline": time.time() + 90}
        result, checks, mock = self._run_assess(checks=checks2)
        self.assertEqual(mock.call_count, 4)
        calls = mock.call_args_list
        roles = [c.kwargs.get("review_role") for c in calls]
        self.assertIn("main", roles)
        self.assertIn("independent", roles)
        snapshots = [c.kwargs["snapshot"] for c in calls]
        ctx_paths = []
        for s in snapshots:
            ctx = s.get("context", {})
            if isinstance(ctx, dict):
                paths = ctx.get("path", [])
            elif isinstance(ctx, list):
                paths = [e.get("path", "") for e in ctx]
            else:
                paths = []
            ctx_paths.append(paths)
        batch1_paths = " ".join(ctx_paths[0]) + " ".join(ctx_paths[1])
        self.assertIn("ServiceImpl", batch1_paths)
        self.assertIn("OrderMapper.xml", batch1_paths)
        self.assertIn("schema.sql", batch1_paths)
        self.assertNotIn("Decoy", batch1_paths)
        batch2_paths = " ".join(ctx_paths[2]) + " ".join(ctx_paths[3])
        self.assertIn("Controller", batch2_paths)
        for s in snapshots:
            parsed = json.loads(compact.user(s))
            self.assertEqual(parsed["required_ids"], [1])
        self.assertIn("verdict", result)
        self.assertIn("reasons", result)
        self.assertIn("context_summary", result)
        serialized = json.dumps(result) + json.dumps(checks)
        self.assertNotIn("SELECT name FROM orders", serialized)
        xml_change = any("xml" in r.lower() or "escalate" in r.lower() for r in result.get("reasons", []))
        self.assertTrue(xml_change or result.get("verdict") == "ESCALATE")
        calls_before = mock.call_count
        with patch("shadow_review.model.review") as m2:
            analysis.assess(self.cfg, self.snap, checks2, api_key="fake-only")
        m2.assert_not_called()
        self.assertEqual(mock.call_count, calls_before)

    def test_truncated_context_nodes_one(self):
        context_index.build(self.repo, "demo", self.sha, self.outdir)
        cfg = {**self.cfg, "context_nodes": 1}
        result, _, _ = self._run_assess(cfg=cfg)
        self.assertNotEqual(result.get("verdict"), "PASS")
        self.assertIn("truncated", result["reasons"])

    def test_project_mismatch_zero_calls(self):
        context_index.build(self.repo, "demo", self.sha, self.outdir)
        cfg = {**self.cfg, "project": "wrong"}
        result, _, m = self._run_assess(cfg=cfg)
        m.assert_not_called()
        self.assertEqual(result.get("verdict"), "ESCALATE")

    def test_sha_mismatch_zero_calls(self):
        context_index.build(self.repo, "demo", self.sha, self.outdir)
        snap = {**self.snap, "revision_sha": "a" * 40}
        result, _, m = self._run_assess(snap=snap)
        m.assert_not_called()
        self.assertEqual(result.get("verdict"), "ESCALATE")

    def test_tampered_lines_zero_calls(self):
        context_index.build(self.repo, "demo", self.sha, self.outdir)
        snap = {
            **self.snap,
            "lines": {
                fp: {ln: "TAMPERED CONTENT" for ln in lns}
                for fp, lns in self.snap["lines"].items()
            },
        }
        result, _, m = self._run_assess(snap=snap)
        m.assert_not_called()
        self.assertEqual(result.get("verdict"), "ESCALATE")

    def test_java_only_batch_removes_xml_lines(self):
        context_index.build(self.repo, "demo", self.sha, self.outdir)
        xml_key = "OrderMapper.xml"
        snap = {
            **self.snap,
            "lines": {k: v for k, v in self.snap["lines"].items() if k != xml_key},
            "changed_lines": 2,
            "removed_lines": 1,
        }
        result, _, m = self._run_assess(snap=snap)
        self.assertEqual(m.call_count, 2)
        self.assertNotEqual(result.get("verdict"), "PASS")

    def test_missing_index_zero_calls(self):
        result, _, m = self._run_assess()
        m.assert_not_called()
        self.assertEqual(result.get("verdict"), "ESCALATE")

    def test_tampered_tokens_checks_fail(self):
        context_index.build(self.repo, "demo", self.sha, self.outdir)
        _, checks, _ = self._run_assess()
        checks["tokens"] = 1
        result, _, m = self._run_assess(checks=checks)
        m.assert_not_called()
        self.assertEqual(result.get("verdict"), "ESCALATE")

    def test_primary_and_independent_same_anchors(self):
        context_index.build(self.repo, "demo", self.sha, self.outdir)
        result, checks, mock = self._run_assess()
        calls = mock.call_args_list
        self.assertEqual(len(calls), 4)
        ctx0 = calls[0].kwargs["snapshot"]["context"]
        ctx1 = calls[1].kwargs["snapshot"]["context"]
        ctx2 = calls[2].kwargs["snapshot"]["context"]
        ctx3 = calls[3].kwargs["snapshot"]["context"]
        self.assertEqual(ctx0, ctx1)
        self.assertEqual(ctx2, ctx3)
        roles = [c.kwargs.get("review_role") for c in calls]
        self.assertIn("main", roles)
        self.assertIn("independent", roles)
        def _paths(ctx):
            if isinstance(ctx, dict):
                return ctx.get("path", [])
            elif isinstance(ctx, list):
                return [e.get("path", "") for e in ctx]
            return []
        def _entries(ctx):
            if isinstance(ctx, list):
                return ctx
            elif isinstance(ctx, dict):
                return ctx.get("path", [])
            return []
        batch1 = _paths(ctx0) + _paths(ctx1)
        batch2 = _paths(ctx2) + _paths(ctx3)
        batch1_str = " ".join(batch1)
        batch2_str = " ".join(batch2)
        self.assertIn("ServiceImpl", batch1_str)
        self.assertIn("OrderMapper.xml", batch1_str)
        self.assertIn("schema.sql", batch1_str)
        self.assertIn("Controller", batch2_str)
        entries1 = _entries(ctx0) + _entries(ctx1)
        entries2 = _entries(ctx2) + _entries(ctx3)
        has_callee = any("callee" in str(e).lower() for e in entries1)
        has_caller = any("caller" in str(e).lower() for e in entries2)
        self.assertTrue(has_callee, "forward context should have callee")
        self.assertTrue(has_caller, "reverse context should have caller")
        self.assertIn("xml_change", result.get("context_summary", {}).get("gates", []))
        self.assertEqual(result.get("verdict"), "ESCALATE")

    def test_java_clean_then_context_changes(self):
        import sqlite3
        import hashlib
        db_path = context_index.build(self.repo, "demo", self.sha, self.outdir)
        ctrl_lines = self.files["Controller.java"].splitlines()
        ctrl_return_line = next(
            i + 1 for i, l in enumerate(ctrl_lines) if "return service.load(id);" in l
        )
        snap = {
            "project": "demo",
            "revision_sha": self.sha,
            "complete": True,
            "changed_lines": 1,
            "lines": {
                "Controller.java": {
                    str(ctrl_return_line): ctrl_lines[ctrl_return_line - 1],
                },
            },
        }
        checks = {"deadline": time.time() + 90}
        result, checks, mock = self._run_assess(snap=snap, checks=checks)
        self.assertEqual(result.get("verdict"), "PASS")
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        new_body = "CREATE TABLE orders (id BIGINT, name VARCHAR(80));\n"
        cur.execute(
            "UPDATE files SET body = ? WHERE path = 'schema.sql'",
            (new_body,),
        )
        conn.commit()
        cur.execute("SELECT body FROM files WHERE path = 'schema.sql'")
        row = cur.fetchone()
        body = row[0] if row else ""
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        cur.execute(
            "UPDATE files SET digest = ? WHERE path = 'schema.sql'",
            (digest,),
        )
        conn.commit()
        conn.close()
        result2, _, m2 = self._run_assess(snap=snap, checks=checks)
        m2.assert_not_called()
        self.assertEqual(result2.get("verdict"), "ESCALATE")

    def test_byte_cap_and_pinned_git(self):
        ctrl_path = os.path.join(self.repo, "Controller.java")
        with open(ctrl_path, "w") as f:
            f.write(
                "package demo;\n"
                "public class Controller {\n"
                "    private OrderService service;\n"
                "    public String show(long id) {\n"
                "        return service.load(id);\n"
                "    }\n"
                "    public String extra() { return \"DIRTY\"; }\n"
                "}\n"
            )
        context_index.build(self.repo, "demo", self.sha, self.outdir)
        cfg = {**self.cfg, "context_bytes": 512}
        result, checks, mock = self._run_assess(cfg=cfg)
        self.assertEqual(mock.call_count, 4)
        for c in mock.call_args_list:
            ctx = c.kwargs["snapshot"]["context"]
            ctx_json = json.dumps(ctx, ensure_ascii=False, separators=(",", ":"))
            byte_len = len(ctx_json.encode("utf-8"))
            self.assertLessEqual(byte_len, 512)
        self.assertIn("truncated", result["reasons"])
        self.assertEqual(result.get("verdict"), "ESCALATE")


if __name__ == "__main__":
    unittest.main()
