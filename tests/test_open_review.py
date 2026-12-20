import unittest
from shadow_review.policy import decide

class TestOpenReview(unittest.TestCase):
    def setUp(self):
        self.base_snapshot = {
            'revision_sha': 'abc123rev',
            'base_sha': 'def456base',
            'lines': {}
        }
        self.valid_ci = {
            'status': 'SUCCESS',
            'required_passed': True,
            'revision_sha': 'abc123rev',
            'base_sha': 'def456base'
        }
        self.empty_report = {'complete': True, 'findings': []}

    def test_sql_delete_all_detection(self):
        # Test various valid SQL_DELETE_ALL patterns
        patterns = [
            "DELETE FROM users;",
            "  delete  from  table_name  ;",
            "DELETE\tFROM\ttable_name\t;",
            "delete from my_table_123 ;"
        ]
        for p in patterns:
            snapshot = {**self.base_snapshot, 'lines': {'test.sql': {'10': p}}}
            res = decide(snapshot, self.empty_report, self.valid_ci)
            self.assertEqual(res['verdict'], 'HOLD')
            self.assertEqual(res['findings'][0]['rule_id'], 'SQL_DELETE_ALL')
            self.assertEqual(res['findings'][0]['line'], 10)

        # Test non-matching patterns
        bad_patterns = [
            "DELETE FROM users WHERE id=1;", # Has WHERE
            "DELETE FROM \"users\";",        # Quoted table
            "DELETE FROM users",             # No semicolon
            "DELETE FROM 123table;",         # Invalid table name
            "SELECT * FROM users;",          # Wrong command
            "DELETE FROM users -- comment;"  # Not matching the strict regex end
        ]
        for bp in bad_patterns:
            snapshot = {**self.base_snapshot, 'lines': {'test.sql': {'1': bp}}}
            res = decide(snapshot, self.empty_report, self.valid_ci)
            self.assertEqual(res['verdict'], 'PASS')

    def test_tech_review_validation(self):
        # Valid TECH_REVIEW
        tr_finding = {
            'rule_id': 'TECH_REVIEW', 'severity': 'P1', 'path': 'app.java',
            'line': 5, 'quote': 'val = null;', 'explanation': 'risk', 'suggestion': 'fix'
        }
        snapshot = {**self.base_snapshot, 'lines': {'app.java': {'5': 'val = null;'}}}
        res = decide(snapshot, {'complete': True, 'findings': [tr_finding]}, self.valid_ci)
        self.assertEqual(res['verdict'], 'ESCALATE')
        self.assertEqual(res['findings'][0]['status'], 'pending_review')

        # Invalid: Wrong extension
        tr_finding_bad_ext = {**tr_finding, 'path': 'app.txt'}
        res = decide(snapshot, {'complete': True, 'findings': [tr_finding_bad_ext]}, self.valid_ci)
        self.assertEqual(res['verdict'], 'ESCALATE')

        # Invalid: Missing explanation
        tr_finding_no_exp = {**tr_finding, 'path': 'app.java', 'explanation': ''}
        res = decide(snapshot, {'complete': True, 'findings': [tr_finding_no_exp]}, self.valid_ci)
        self.assertEqual(res['verdict'], 'ESCALATE')

        # Invalid: Line mismatch
        tr_finding_bad_line = {**tr_finding, 'path': 'app.java', 'explanation': 'ok', 'line': 99}
        res = decide(snapshot, {'complete': True, 'findings': [tr_finding_bad_line]}, self.valid_ci)
        self.assertEqual(res['verdict'], 'ESCALATE')

    def test_verdict_priority_and_combinations(self):
        # P1 (SQL) + TECH_REVIEW -> HOLD
        snapshot = {**self.base_snapshot, 'lines': {'a.sql': {'1': 'DELETE FROM t;'}}}
        tr = {'rule_id': 'TECH_REVIEW', 'severity': 'P1', 'path': 'b.java', 'line': 1,
              'quote': 'x', 'explanation': 'e', 'suggestion': 's'}
        snap_with_java = {**snapshot, 'lines': {**snapshot['lines'], 'b.java': {'1': 'x'}}}
        res = decide(snap_with_java, {'complete': True, 'findings': [tr]}, self.valid_ci)
        self.assertEqual(res['verdict'], 'HOLD')

        # Conflict Marker + SQL -> HOLD
        snapshot_conflict = {**self.base_snapshot, 'lines': {'a.sql': {'1': '<<<<<<< ', '2': 'DELETE FROM t;'}}}
        res = decide(snapshot_conflict, self.empty_report, self.valid_ci)
        self.assertEqual(res['verdict'], 'HOLD')

        # Counter-example: Normal line with trailing space should NOT trigger CONFLICT_MARKER
        snapshot_no_conflict = {**self.base_snapshot, 'lines': {'a.sql': {'1': 'print("hello")  '}}}
        res = decide(snapshot_no_conflict, self.empty_report, self.valid_ci)
        self.assertEqual(res['verdict'], 'PASS')

    def test_ci_validation(self):
        # If no findings/violations exist, verdict must be PASS even if CI failed
        bad_ci = {
            'status': 'SUCCESS',
            'required_passed': False,
            'revision_sha': 'abc123rev',
            'base_sha': 'def456base'
        }
        res = decide(self.base_snapshot, self.empty_report, bad_ci)
        self.assertFalse(res['ci_ok'])
        self.assertEqual(res['verdict'], 'PASS')

        # If CI is missing required fields, it should still be PASS if no findings
        incomplete_ci = {'status': 'SUCCESS'}
        res = decide(self.base_snapshot, self.empty_report, incomplete_ci)
        self.assertFalse(res['ci_ok'])
        self.assertEqual(res['verdict'], 'PASS')

if __name__ == '__main__':
    unittest.main()
