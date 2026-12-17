import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from clerk_of_works.session import (
    SessionState,
    estimated_tokens,
    fingerprint,
    forget_call,
    record_call,
)


class FingerprintTests(unittest.TestCase):
    def test_same_input_gives_same_hash(self):
        a = fingerprint("Write", {"path": "/tmp/x"})
        b = fingerprint("Write", {"path": "/tmp/x"})
        self.assertEqual(a, b)

    def test_different_input_gives_different_hash(self):
        a = fingerprint("Write", {"path": "/tmp/x"})
        b = fingerprint("Write", {"path": "/tmp/y"})
        self.assertNotEqual(a, b)

    def test_key_order_does_not_matter(self):
        a = fingerprint("Read", {"a": 1, "b": 2})
        b = fingerprint("Read", {"b": 2, "a": 1})
        self.assertEqual(a, b)


class RecordCallTests(unittest.TestCase):
    def test_counts_repeated_calls(self):
        state = SessionState(path=Path("/dev/null"))
        fp = fingerprint("Bash", {"command": "npm test"})
        self.assertEqual(record_call(state, fp, window=10), 1)
        self.assertEqual(record_call(state, fp, window=10), 2)
        self.assertEqual(record_call(state, fp, window=10), 3)

    def test_window_limits_history(self):
        state = SessionState(path=Path("/dev/null"))
        fp = fingerprint("Bash", {"command": "npm test"})
        for _ in range(5):
            record_call(state, fp, window=3)
        self.assertEqual(record_call(state, fp, window=3), 3)

    def test_forget_removes_all_occurrences(self):
        state = SessionState(path=Path("/dev/null"))
        fp = fingerprint("Bash", {"command": "npm test"})
        record_call(state, fp, window=10)
        record_call(state, fp, window=10)
        forget_call(state, fp)
        self.assertEqual(state.recent_calls.count(fp), 0)


class DuplicateDetectionTests(unittest.TestCase):
    def test_same_key_different_agent_within_window_is_duplicate(self):
        state = SessionState(path=Path("/dev/null"))
        state.remember("key1", "claude", "")
        self.assertTrue(state.is_duplicate("key1", "copilot", window=10))

    def test_same_key_same_agent_is_not_duplicate(self):
        state = SessionState(path=Path("/dev/null"))
        state.remember("key1", "claude", "")
        self.assertFalse(state.is_duplicate("key1", "claude", window=10))

    def test_different_key_is_not_duplicate(self):
        state = SessionState(path=Path("/dev/null"))
        state.remember("key1", "claude", "")
        self.assertFalse(state.is_duplicate("key2", "copilot", window=10))

    def test_outside_window_is_not_duplicate(self):
        state = SessionState(path=Path("/dev/null"))
        state.remember("key1", "claude", "")
        state.last_time = 0.0
        self.assertFalse(state.is_duplicate("key1", "copilot", window=1))


class PersistenceTests(unittest.TestCase):
    def test_save_and_load_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = SessionState.load(root, "test-session")
            state.calls = 42
            state.stop_blocks = 3
            state.test_failures = {"npm test": 2}
            state.save()
            loaded = SessionState.load(root, "test-session")
            self.assertEqual(loaded.calls, 42)
            self.assertEqual(loaded.stop_blocks, 3)
            self.assertEqual(loaded.test_failures, {"npm test": 2})

    def test_load_ignores_malformed_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = SessionState.load(root, "test-session")
            state.save()
            data = json.loads(state.path.read_text())
            data["calls"] = "not-an-int"
            data["stop_blocks"] = [1, 2]
            state.path.write_text(json.dumps(data))
            loaded = SessionState.load(root, "test-session")
            self.assertEqual(loaded.calls, 0)
            self.assertEqual(loaded.stop_blocks, 0)

    def test_load_survives_corrupted_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = SessionState.load(root, "test-session")
            state.save()
            state.path.write_text("{broken json")
            loaded = SessionState.load(root, "test-session")
            self.assertEqual(loaded.calls, 0)

    def test_load_coerces_int_to_float_for_last_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = SessionState.load(root, "test-session")
            state.save()
            data = json.loads(state.path.read_text())
            data["last_time"] = 12345
            state.path.write_text(json.dumps(data))
            loaded = SessionState.load(root, "test-session")
            self.assertEqual(loaded.last_time, 12345.0)
            self.assertIsInstance(loaded.last_time, float)

    def test_save_does_not_corrupt_existing_file_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = SessionState.load(root, "test-session")
            state.calls = 10
            state.save()
            state.calls = 20
            with patch("os.replace", side_effect=OSError("disk full")):
                state.save()
            loaded = SessionState.load(root, "test-session")
            self.assertEqual(loaded.calls, 10)

    def test_save_never_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = SessionState.load(root, "test-session")
            with patch("os.replace", side_effect=PermissionError("locked")):
                state.save()

    def test_concurrent_saves_produce_valid_json(self):
        """Guards against errors under concurrency, not atomicity per se."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_a = SessionState.load(root, "test-session")
            state_a.save()

            errors = []

            def save_with_value(value):
                try:
                    s = SessionState.load(root, "test-session")
                    s.calls = value
                    s.save()
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=save_with_value, args=(i,)) for i in range(10)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            loaded = SessionState.load(root, "test-session")
            self.assertIn(loaded.calls, range(10))


class EstimatedTokensTests(unittest.TestCase):
    def test_baseline_with_no_chars(self):
        state = SessionState(path=Path("/dev/null"))
        self.assertEqual(estimated_tokens(state), 15_000)

    def test_adds_chars_divided_by_four(self):
        state = SessionState(path=Path("/dev/null"), estimated_chars=4000)
        self.assertEqual(estimated_tokens(state), 16_000)


if __name__ == "__main__":
    unittest.main()
