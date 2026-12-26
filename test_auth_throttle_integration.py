import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from audit_logger import AuditLogger
import auth
import session_manager

from login_throttle import LoginThrottle


class TestAuthThrottleIntegration(unittest.TestCase):

    def setUp(self):

        self.temp_dir = TemporaryDirectory()

        self.addCleanup(self.temp_dir.cleanup)

        self.db_path = (
            Path(self.temp_dir.name) / "test_login.db"
        
        )
        self.audit_patch = patch(
            "auth.audit_logger",
            AuditLogger(
                Path(self.temp_dir.name) / "test_audit.db"
            )
        )

        self.audit_patch.start()

        self.addCleanup(self.audit_patch.stop)        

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

    def test_01_correct_password(self):

        with patch(
            "auth.login_throttle",
            self.throttle
        ):

            with patch(
                "auth._verify_credentials",
                return_value=self.user
            ):

                result = auth.verify_login(
                    "EMP001",
                    "DEMO_CORRECT"
                )

                self.assertEqual(result, self.user)

    def test_02_incorrect_password(self):

        with patch(
            "auth.login_throttle",
            self.throttle
        ):

            with patch(
                "auth._verify_credentials",
                return_value=None
            ):

                result = auth.verify_login(
                    "EMP001",
                    "DEMO_WRONG"
                )

                self.assertIsNone(result)

    def test_03_locked_account_rejected(self):

        with patch(
            "auth.login_throttle",
            self.throttle
        ):

            with patch(
                "auth._verify_credentials",
                return_value=None
            ) as verifier:

                for _ in range(3):

                    auth.verify_login(
                        "EMP001",
                        "DEMO_WRONG"
                    )

                verifier.return_value = self.user

                result = auth.verify_login(
                    "EMP001",
                    "DEMO_CORRECT"
                )

                self.assertIsNone(result)

                self.assertEqual(
                    verifier.call_count,
                    3
                )

    def test_04_session_creation_blocked(self):

        with patch(
            "auth.login_throttle",
            self.throttle
        ):

            with patch(
                "auth._verify_credentials",
                return_value=None
            ) as verifier:

                for _ in range(3):

                    auth.verify_login(
                        "EMP001",
                        "DEMO_WRONG"
                    )

                verifier.return_value = self.user

                result = session_manager.authenticate_session(
                    "EMP001",
                    "DEMO_CORRECT"
                )

                self.assertIsNone(result)

                self.assertEqual(
                    verifier.call_count,
                    3
                )


if __name__ == "__main__":

    unittest.main(verbosity=2)