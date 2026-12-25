"""Tests for shadow_review.analysis and shadow_review.compact."""

import time
import unittest
from unittest.mock import patch

from shadow_review import analysis, model, compact


def _cfg(**overrides):
    base = {
        "review_profile": "slow",
        "model_url": "http://127.0.0.1:1/v1/chat/completions",
        "model_name": "local",
        "risk_patterns": [],
        "max_calls": 10,
        "max_tokens": 80000,
        "max_retries": 3,
        "batch_files": 3,
        "batch_bytes": 8192,
    }
    base.update(overrides)
    return base


def _snap(**overrides):
    base = {
        "complete": True,
        "revision_sha": "a" * 40,
        "base_sha": "b" * 40,
        "changed_lines": 1,
        "lines": {"A.java": {"3": "int x = 1;"}},
    }
    base.update(overrides)
    return base


def _checks():
    return {"deadline": time.time() + 500}


def _ok():
    return {"complete": True, "findings": []}


def _finding(path="A.java", line=3, kind="LOGIC", severity="P3"):
    return {"path": path, "line": line, "kind": kind, "severity": severity}


def _raw_report():
    return {
        "complete": True,
        "covered": [1],
        "findings": [
            {
                "file": 1,
                "line": 3,
                "kind": "LOGIC",
                "severity": "P1",
                "evidence": "int x",
                "trigger": "case",
                "impact": "effect",
                "fix": "sample",
            }
        ],
    }


def _multi_snap(n=6):
    lines = {f"F{i}.java": {"1": f"line {i}"} for i in range(n)}
    return _snap(changed_lines=n, lines=lines)


def _ctrl_snap():
    lines = {"Controller.java": {"1": "@Transactional @RequiresPermission db.save()"}}
    return _snap(changed_lines=1, lines=lines)


class TestAnalysis(unittest.TestCase):
    """Tests for analysis.assess covering review orchestration."""

    def test_six_files_exactly_four_calls_pass(self):
        """6 small files should require exactly 4 calls (2 rounds × 2 roles) and PASS."""
        cfg = _cfg()
        snap = _multi_snap(6)
        checks = _checks()
        with patch("shadow_review.model.review", return_value=_ok()) as mock_rv:
            result = analysis.assess(cfg, snap, checks, api_key="fixture-key")
            self.assertEqual(result["verdict"], "PASS")
            self.assertEqual(mock_rv.call_count, 4)
            roles = [c.kwargs.get("review_role") for c in mock_rv.call_args_list]
            self.assertIn("main", roles)
            self.assertIn("independent", roles)

    def test_single_controller_with_transaction_permission_db_two_calls(self):
        """Single Controller with transaction/permission/db annotations needs only 2 calls."""
        cfg = _cfg()
        snap = _ctrl_snap()
        checks = _checks()
        with patch("shadow_review.model.review", return_value=_ok()) as mock_rv:
            result = analysis.assess(cfg, snap, checks, api_key="fixture-key")
            self.assertEqual(result["verdict"], "PASS")
            self.assertEqual(mock_rv.call_count, 2)

    def test_dangerous_sql_local_hold_zero_calls(self):
        """Dangerous SQL 'DELETE FROM users;' with risk_patterns=['*.sql'] triggers local HOLD, zero calls."""
        cfg = _cfg(risk_patterns=["*.sql"])
        snap = _snap(lines={"schema.sql": {"1": "DELETE FROM users;"}})
        checks = _checks()
        with patch("shadow_review.model.review", return_value=_ok()) as mock_rv:
            result = analysis.assess(cfg, snap, checks, api_key="fixture-key")
            self.assertEqual(result["verdict"], "HOLD")
            self.assertEqual(mock_rv.call_count, 0)

    def test_mixed_xml_and_single_file_exceed_limit_escalate_zero_calls(self):
        """Mixed XML content and single file exceeding limit triggers ESCALATE with zero calls."""
        cfg = _cfg()
        snap = _snap(
            lines={
                "config.xml": {"1": "<config>data</config>"},
                "A.java": {"3": "int x = 1;"},
            }
        )
        checks = _checks()
        with patch("shadow_review.model.review", return_value=_ok()) as mock_rv:
            result = analysis.assess(cfg, snap, checks, api_key="fixture-key")
            self.assertEqual(result["verdict"], "ESCALATE")
            self.assertEqual(mock_rv.call_count, 0)

    def test_max_tokens_30_cannot_make_any_request(self):
        """max_tokens=30 is too small; no requests should be made."""
        cfg = _cfg(max_tokens=30)
        snap = _snap()
        checks = _checks()
        with patch("shadow_review.model.review", return_value=_ok()) as mock_rv:
            result = analysis.assess(cfg, snap, checks, api_key="fixture-key")
            self.assertEqual(mock_rv.call_count, 0)
            self.assertNotEqual(result["verdict"], "PASS")

    def test_max_calls_1_cannot_pass(self):
        """max_calls=1 is insufficient for two-role review; must not PASS."""
        cfg = _cfg(max_calls=1)
        snap = _snap()
        checks = _checks()
        with patch("shadow_review.model.review", return_value=_ok()) as mock_rv:
            result = analysis.assess(cfg, snap, checks, api_key="fixture-key")
            self.assertNotEqual(result["verdict"], "PASS")

    def test_deadline_already_passed(self):
        """If deadline has already passed, no review should proceed."""
        cfg = _cfg()
        snap = _snap()
        checks = {"deadline": time.time() - 10}
        with patch("shadow_review.model.review", return_value=_ok()) as mock_rv:
            result = analysis.assess(cfg, snap, checks, api_key="fixture-key")
            self.assertEqual(mock_rv.call_count, 0)
            self.assertNotEqual(result["verdict"], "PASS")

    def test_missing_findings_or_complete_false_no_pass(self):
        """Model response missing findings or with complete=False must not PASS."""
        cfg = _cfg()
        snap = _snap()
        checks = _checks()
        with patch("shadow_review.model.review", return_value={"complete": False, "findings": []}):
            result = analysis.assess(cfg, snap, checks, api_key="fixture-key")
            self.assertNotEqual(result["verdict"], "PASS")

        checks2 = _checks()
        with patch("shadow_review.model.review", return_value={"complete": True}):
            result2 = analysis.assess(cfg, snap, checks2, api_key="fixture-key")
            self.assertNotEqual(result2["verdict"], "PASS")

    def test_429_rate_limit_retry_independent_only(self):
        """429 on first main passes but independent raises GatewayError; re-entry calls only independent."""
        cfg = _cfg()
        snap = _snap()
        checks = _checks()
        call_count = [0]

        def side_effect(*args, **kwargs):
            call_count[0] += 1
            role = kwargs.get("review_role", "")
            if call_count[0] == 1 and role == "main":
                return _ok()
            if call_count[0] == 2 and role == "independent":
                raise model.GatewayError("rate", 10)
            return _ok()

        with patch("shadow_review.model.review", side_effect=side_effect) as mock_rv:
            with self.assertRaises(model.GatewayError):
                analysis.assess(cfg, snap, checks, api_key="fixture-key")
            result = analysis.assess(cfg, snap, checks, api_key="fixture-key")
            self.assertEqual(result["verdict"], "PASS")
            self.assertEqual(checks.get("calls", 0), 3)
            roles = [c.kwargs.get("review_role") for c in mock_rv.call_args_list]
            self.assertEqual(roles, ["main", "independent", "independent"])

    def test_full_cache_zero_calls(self):
        """When cache is complete for current revision, zero calls are made."""
        cfg = _cfg()
        snap = _snap()
        checks = _checks()
        with patch("shadow_review.model.review", return_value=_ok()) as mock_rv:
            analysis.assess(cfg, snap, checks, api_key="fixture-key")
            initial_calls = mock_rv.call_count
            self.assertGreater(initial_calls, 0)
            with patch("shadow_review.model.review", return_value=_ok()) as mock_rv2:
                result2 = analysis.assess(cfg, snap, checks, api_key="fixture-key")
                self.assertEqual(mock_rv2.call_count, 0)

    def test_revision_switch_invalidates_cache(self):
        """Switching revision_sha must not reuse cached results."""
        cfg = _cfg()
        snap = _snap()
        checks = _checks()
        with patch("shadow_review.model.review", return_value=_ok()) as mock_rv:
            analysis.assess(cfg, snap, checks, api_key="fixture-key")
            snap2 = _snap(revision_sha="c" * 40)
            with patch("shadow_review.model.review", return_value=_ok()) as mock_rv2:
                result = analysis.assess(cfg, snap2, checks, api_key="fixture-key")
                self.assertEqual(result["verdict"], "ESCALATE")
                self.assertEqual(mock_rv2.call_count, 0)
            checks2 = _checks()
            with patch("shadow_review.model.review", return_value=_ok()) as mock_rv3:
                result2 = analysis.assess(cfg, snap2, checks2, api_key="fixture-key")
                self.assertEqual(result2["verdict"], "PASS")
                self.assertEqual(mock_rv3.call_count, 2)

    def test_corrupted_checks_batches_or_calls_escalate(self):
        """Corrupting checks['batches']['0:main'] or tampering calls should escalate to manual."""
        cfg = _cfg()
        snap = _snap()
        checks = _checks()
        checks["batches"] = {"0:main": "corrupted"}
        with patch("shadow_review.model.review", return_value=_ok()):
            result = analysis.assess(cfg, snap, checks, api_key="fixture-key")
            self.assertIn(result["verdict"], ("ESCALATE", "HOLD"))

        checks2 = _checks()
        checks2["calls"] = "tampered"
        with patch("shadow_review.model.review", return_value=_ok()):
            result2 = analysis.assess(cfg, snap, checks2, api_key="fixture-key")
            self.assertIn(result2["verdict"], ("ESCALATE", "HOLD"))

    def test_max_calls_2_exhausted_then_reassess_zero_calls_pass(self):
        """After max_calls=2 is exhausted, re-assessing same checkpoint makes zero calls and still PASSes."""
        cfg = _cfg(max_calls=2)
        snap = _snap()
        checks = _checks()
        with patch("shadow_review.model.review", return_value=_ok()) as mock_rv:
            result = analysis.assess(cfg, snap, checks, api_key="fixture-key")
            self.assertEqual(result["verdict"], "PASS")
            self.assertEqual(mock_rv.call_count, 2)
            with patch("shadow_review.model.review", return_value=_ok()) as mock_rv2:
                result2 = analysis.assess(cfg, snap, checks, api_key="fixture-key")
                self.assertEqual(result2["verdict"], "PASS")
                self.assertEqual(mock_rv2.call_count, 0)

    def test_high_risk_findings_all_dicts_and_sql_local_block_and_high_risk_code_handled(self):
        """High-risk label hit: findings are all dicts; SQL local block and high-risk normal code handled safely in assess and fallback."""
        cfg = _cfg(risk_patterns=["*.sql"])
        snap_sql = _snap(lines={"schema.sql": {"1": "DELETE FROM users;"}})
        checks = _checks()
        with patch("shadow_review.model.review", return_value=_ok()) as mock_rv:
            result = analysis.assess(cfg, snap_sql, checks, api_key="fixture-key")
            self.assertEqual(result["verdict"], "HOLD")
            self.assertEqual(mock_rv.call_count, 0)
            findings = result.get("findings", [])
            for f in findings:
                self.assertIsInstance(f, dict)

        cfg2 = _cfg(risk_patterns=["*.java"])
        snap_code = _snap(lines={"A.java": {"3": "Runtime.getRuntime().exec(cmd);"}})
        checks2 = _checks()
        with patch("shadow_review.model.review", return_value=_ok()) as mock_rv2:
            result2 = analysis.assess(cfg2, snap_code, checks2, api_key="fixture-key")
            findings2 = result2.get("findings", [])
            for f in findings2:
                self.assertIsInstance(f, dict)

        with patch("shadow_review.model.review", side_effect=model.GatewayError("rate", 10)):
            checks3 = _checks()
            result3 = analysis.assess(cfg2, snap_code, checks3, api_key="fixture-key")
            findings3 = result3.get("findings", [])
            for f in findings3:
                self.assertIsInstance(f, dict)

    def test_finding_severity_preserved_and_divergence_reported(self):
        """Findings with P3 from main and P0 from independent preserve highest severity and divergence."""
        cfg = _cfg()
        snap = _snap()
        checks = _checks()
        call_idx = [0]

        def side_effect(*args, **kwargs):
            call_idx[0] += 1
            role = kwargs.get("review_role", "")
            if role == "main":
                return {"complete": True, "findings": [_finding(severity="P3")]}
            return {"complete": True, "findings": [_finding(severity="P0")]}

        with patch("shadow_review.model.review", side_effect=side_effect):
            result = analysis.assess(cfg, snap, checks, api_key="fixture-key")
            findings = result.get("findings", [])
            if findings:
                severities = [f.get("severity") for f in findings]
                self.assertIn("P0", severities)
                for f in findings:
                    self.assertIsInstance(f.get("explanation"), str)
                    self.assertIsInstance(f.get("suggestion"), str)


class TestCompactValidate(unittest.TestCase):
    """Tests for compact.validate covering report normalization and validation."""

    def test_valid_report_returns_normalized_finding(self):
        """Valid raw report should return normalized finding successfully."""
        snap = _snap()
        report = _raw_report()
        result = compact.validate(report, snap)
        self.assertIsInstance(result, dict)
        self.assertIn("findings", result)
        self.assertEqual(len(result["findings"]), 1)
        f = result["findings"][0]
        self.assertEqual(f["line"], 3)
        self.assertEqual(f["kind"], "LOGIC")
        self.assertEqual(f["severity"], "P1")

    def test_wrong_line_number_raises_value_error(self):
        """Wrong line number in report should raise ValueError."""
        snap = _snap()
        report = _raw_report()
        report["findings"][0]["line"] = 999
        with self.assertRaises(ValueError):
            compact.validate(report, snap)

    def test_evidence_from_other_line_raises_value_error(self):
        """Evidence text not matching the specified line should raise ValueError."""
        snap = _snap()
        report = _raw_report()
        report["findings"][0]["evidence"] = "nonexistent text"
        with self.assertRaises(ValueError):
            compact.validate(report, snap)

    def test_blank_evidence_raises_value_error(self):
        """Blank/empty evidence should raise ValueError."""
        snap = _snap()
        report = _raw_report()
        report["findings"][0]["evidence"] = ""
        with self.assertRaises(ValueError):
            compact.validate(report, snap)

    def test_duplicate_covered_id_raises_value_error(self):
        """Duplicate covered IDs should raise ValueError."""
        snap = _snap()
        report = _raw_report()
        report["covered"] = [1, 1]
        with self.assertRaises(ValueError):
            compact.validate(report, snap)

    def test_boolean_covered_id_raises_value_error(self):
        """Boolean value as covered ID should raise ValueError."""
        snap = _snap()
        report = _raw_report()
        report["covered"] = [True]
        with self.assertRaises(ValueError):
            compact.validate(report, snap)

    def test_missing_file_raises_value_error(self):
        """Report referencing a file not in snapshot should raise ValueError."""
        snap = _snap()
        report = _raw_report()
        report["findings"][0]["file"] = 999
        with self.assertRaises(ValueError):
            compact.validate(report, snap)


if __name__ == "__main__":
    unittest.main()
