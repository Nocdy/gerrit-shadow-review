import unittest
import json
import tempfile
import os
from shadow_review.service import load_config

class TestReviewProfiles(unittest.TestCase):
    """
    Contract tests for load_config to ensure configuration profiles 
    and validation logic are correctly implemented.
    """

    def setUp(self):
        # Base valid configuration as specified
        self.base_config = {
            "project": "demo",
            "gerrit_url": "https://g.example.invalid",
            "db": "/tmp/review-demo.db",
            "model_url": "https://m.example.invalid/v1/chat/completions",
            "model_name": "demo",
            "ci_dir": "/tmp/ci-demo",
            "required_checks": ["unit"]
        }

    def _write_config(self, directory, data):
        path = os.path.join(directory, "config.json")
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        return path

    def test_scenario_1_default_values(self):
        """Scenario 1: No extra fields should trigger default profile values."""
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = self._write_config(tmpdir, self.base_config)
            config = load_config(config_path)
            
            self.assertEqual(config['review_profile'], 'standard')
            self.assertEqual(config['model_stream'], False)
            self.assertEqual(config['model_timeout_seconds'], 120)
            self.assertEqual(config['model_output_tokens'], 512)
            # Ensure base fields are preserved
            self.assertEqual(config['project'], "demo")

    def test_scenario_2_slow_profile_defaults(self):
        """Scenario 2: Specifying 'slow' profile should apply specific defaults."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data = self.base_config.copy()
            data['review_profile'] = 'slow'
            data['mode'] = 'shadow'
            data['writeback'] = False
            data['auto_merge'] = False
            
            config_path = self._write_config(tmpdir, data)
            config = load_config(config_path)
            
            self.assertEqual(config['review_profile'], 'slow')
            self.assertEqual(config['model_timeout_seconds'], 480)
            self.assertEqual(config['model_output_tokens'], 384)
            self.assertEqual(config['batch_files'], 3)
            self.assertEqual(config['batch_bytes'], 8192)
            # Verify preservation of other fields
            self.assertEqual(config['mode'], 'shadow')
            self.assertEqual(config['writeback'], False)
            self.assertEqual(config['auto_merge'], False)

    def test_scenario_3_explicit_overrides(self):
        """Scenario 3: Explicitly defined fields should override profile defaults."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data = self.base_config.copy()
            data.update({
                "review_profile": "slow",
                "model_timeout_seconds": 120,
                "model_stream": True,
                "model_output_tokens": 256,
                "batch_files": 2,
                "batch_bytes": 4096
            })
            
            config_path = self._write_config(tmpdir, data)
            config = load_config(config_path)
            
            self.assertEqual(config['review_profile'], 'slow')
            self.assertEqual(config['model_timeout_seconds'], 120)
            self.assertEqual(config['model_stream'], True)
            self.assertEqual(config['model_output_tokens'], 256)
            self.assertEqual(config['batch_files'], 2)
            self.assertEqual(config['batch_bytes'], 4096)

    def test_scenario_4_validation_errors(self):
        """Scenario 4: Invalid fields and values must raise ValueError."""
        with tempfile.TemporaryDirectory() as tmpdir:
            
            # Helper to test a single invalid config
            def assert_invalid(extra_data):
                data = self.base_config.copy()
                data.update(extra_data)
                path = self._write_config(tmpdir, data)
                with self.assertRaises(ValueError):
                    load_config(path)

            # 1. Illegal profile
            assert_invalid({"review_profile": "quick"})
            
            # 2. model_stream as string instead of bool
            assert_invalid({"model_stream": "true"})
            
            # 3. batch_files invalid values (True/0/7)
            assert_invalid({"batch_files": True})
            assert_invalid({"batch_files": 0})
            assert_invalid({"batch_files": 7})
            
            # 4. batch_bytes invalid values (1023/32769)
            assert_invalid({"batch_bytes": 1023})
            assert_invalid({"batch_bytes": 32769})
            
            # 5. model_timeout_seconds invalid values (True/0/1801)
            assert_invalid({"model_timeout_seconds": True})
            assert_invalid({"model_timeout_seconds": 0})
            assert_invalid({"model_timeout_seconds": 1801})
            
            # 6. model_output_tokens invalid values (127/2049)
            assert_invalid({"model_output_tokens": 127})
            assert_invalid({"model_output_tokens": 2049})
            
            # 7. api_key field presence
            assert_invalid({"api_key": "secret-key"})

if __name__ == "__main__":
    unittest.main()
