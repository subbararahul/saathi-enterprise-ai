import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from concurrent.futures import ThreadPoolExecutor

from login_throttle import LoginThrottle


class TestLoginThrottle(unittest.TestCase):

    def setUp(self):

        self.temp_dir = TemporaryDirectory()

        self.addCleanup(self.temp_dir.cleanup)

        self.db_path = (
            Path(self.temp_dir.name) / "test_login_throttle.db"
        )

        self.throttle = LoginThrottle(
            db_path=self.db_path,
            max_failures=3,
            window_seconds=300,
            lockout_seconds=60
        )

        self.user = {
            "employee_id": "EMP001",
            "name": "Alex",
            "role": "employee"
        }

        self.valid_verifier = Mock(
            return_value=self.user
        )

        self.invalid_verifier = Mock(
            return_value=None
        )

    def test_01_valid_login(self):

        result = self.throttle.authenticate(
            "EMP001",
            "DEMO_CORRECT",
            self.valid_verifier
        )

        self.assertTrue(result["ok"])

    def test_02_invalid_login(self):

        result = self.throttle.authenticate(
            "EMP001",
            "DEMO_WRONG",
            self.invalid_verifier
        )

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["reason"],
            "invalid_credentials"
        )

    def test_03_lockout_after_failures(self):

        for _ in range(3):

            self.throttle.authenticate(
                "EMP001",
                "DEMO_WRONG",
                self.invalid_verifier
            )

        result = self.throttle.authenticate(
            "EMP001",
            "DEMO_CORRECT",
            self.valid_verifier
        )

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["reason"],
            "temporarily_throttled"
        )

        self.valid_verifier.assert_not_called()

    def test_04_lockout_expiration(self):

        with patch(
            "login_throttle.time.time",
            return_value=1000
        ):

            for _ in range(3):

                self.throttle.authenticate(
                    "EMP001",
                    "DEMO_WRONG",
                    self.invalid_verifier
                )

        with patch(
            "login_throttle.time.time",
            return_value=1061
        ):

            result = self.throttle.authenticate(
                "EMP001",
                "DEMO_CORRECT",
                self.valid_verifier
            )

            self.assertTrue(result["ok"])

    def test_05_persistent_lockout(self):

        for _ in range(3):

            self.throttle.authenticate(
                "EMP001",
                "DEMO_WRONG",
                self.invalid_verifier
            )

        restarted = LoginThrottle(
            db_path=self.db_path,
            max_failures=3,
            window_seconds=300,
            lockout_seconds=60
        )

        result = restarted.authenticate(
            "EMP001",
            "DEMO_CORRECT",
            self.valid_verifier
        )

        self.assertEqual(
            result["reason"],
            "temporarily_throttled"
        )

    def test_06_success_resets_failures(self):

        for _ in range(2):

            self.throttle.authenticate(
                "EMP001",
                "DEMO_WRONG",
                self.invalid_verifier
            )

        result = self.throttle.authenticate(
            "EMP001",
            "DEMO_CORRECT",
            self.valid_verifier
        )

        self.assertTrue(result["ok"])

        for _ in range(2):

            result = self.throttle.authenticate(
                "EMP001",
                "DEMO_WRONG",
                self.invalid_verifier
            )

            self.assertEqual(
                result["retry_after_seconds"],
                0
            )

    def test_07_independent_accounts(self):

        for _ in range(3):

            self.throttle.authenticate(
                "EMP001",
                "DEMO_WRONG",
                self.invalid_verifier
            )

        manager_verifier = Mock(
            return_value={
                "employee_id": "EMP003",
                "name": "Priya",
                "role": "manager"
            }
        )

        result = self.throttle.authenticate(
            "EMP003",
            "DEMO_CORRECT",
            manager_verifier
        )

        self.assertTrue(result["ok"])

    def test_08_database_failure(self):

        broken = LoginThrottle(
            db_path=Path(self.temp_dir.name)
        )

        result = broken.authenticate(
            "EMP001",
            "DEMO_CORRECT",
            self.valid_verifier
        )

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["reason"],
            "throttle_unavailable"
        )

        self.valid_verifier.assert_not_called()

    def test_09_failure_window_expiration(self):

        with patch(
            "login_throttle.time.time",
            return_value=1000
        ):

            for _ in range(2):

                self.throttle.authenticate(
                    "EMP001",
                    "DEMO_WRONG",
                    self.invalid_verifier
                )

        with patch(
            "login_throttle.time.time",
            return_value=1301
        ):

            result = self.throttle.authenticate(
                "EMP001",
                "DEMO_WRONG",
                self.invalid_verifier
            )

            self.assertEqual(
                result["retry_after_seconds"],
                0
            )

    def test_10_concurrent_failed_logins(self):

        def attempt(_):

            return self.throttle.authenticate(
                "EMP001",
                "DEMO_WRONG",
                self.invalid_verifier
            )

        with ThreadPoolExecutor(
            max_workers=8
        ) as executor:

            results = list(
                executor.map(attempt, range(8))
            )

        self.assertEqual(
            self.invalid_verifier.call_count,
            3
        )

        blocked = sum(
            result["reason"] == "temporarily_throttled"
            for result in results
        )

        self.assertEqual(blocked, 5)


if __name__ == "__main__":

    unittest.main(verbosity=2)