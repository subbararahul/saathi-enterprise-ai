import sqlite3
import unittest

from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

import auth

from audit_logger import AuditLogger
from login_throttle import LoginThrottle


class TestAuthAuditIntegration(unittest.TestCase):

    def setUp(self):

        self.temp_dir = TemporaryDirectory()

        self.addCleanup(self.temp_dir.cleanup)

        self.audit_path = (
            Path(self.temp_dir.name) / "test_audit.db"
        )

        self.throttle = LoginThrottle(
            db_path=(
                Path(self.temp_dir.name) / "test_login.db"
            ),
            max_failures=3,
            window_seconds=300,
            lockout_seconds=60
        )

        self.user = {
            "employee_id": "EMP001",
            "name": "Alex",
            "role": "employee"
        }

        self.throttle_patch = patch(
            "auth.login_throttle",
            self.throttle
        )

        self.logger_patch = patch(
            "auth.audit_logger",
            AuditLogger(self.audit_path)
        )

        self.throttle_patch.start()
        self.logger_patch.start()

        self.addCleanup(self.throttle_patch.stop)
        self.addCleanup(self.logger_patch.stop)

    def get_events(self):

        conn = sqlite3.connect(
            str(self.audit_path)
        )

        conn.row_factory = sqlite3.Row

        try:

            rows = conn.execute("""
                SELECT *
                FROM audit_events
                ORDER BY rowid
            """).fetchall()

            return [
                dict(row)
                for row in rows
            ]

        finally:

            conn.close()

    def test_01_successful_login_logged(self):

        with patch(
            "auth._verify_credentials",
            return_value=self.user
        ):

            result = auth.verify_login(
                "EMP001",
                "DEMO_CORRECT"
            )

        self.assertEqual(result, self.user)

        event = self.get_events()[-1]

        self.assertEqual(event["event_type"], "LOGIN")
        self.assertEqual(event["outcome"], "success")
        self.assertEqual(event["actor_id"], "EMP001")
        self.assertEqual(event["actor_role"], "employee")

    def test_02_failed_login_logged(self):

        with patch(
            "auth._verify_credentials",
            return_value=None
        ):

            result = auth.verify_login(
                "EMP998",
                "DEMO_WRONG"
            )

        self.assertIsNone(result)

        event = self.get_events()[-1]

        self.assertEqual(event["outcome"], "denied")

        self.assertEqual(
            event["reason"],
            "invalid_credentials"
        )

        self.assertIsNone(event["actor_id"])

        self.assertEqual(
            event["subject_id"],
            "EMP998"
        )

    def test_03_throttled_login_logged(self):

        with patch(
            "auth._verify_credentials",
            return_value=None
        ):

            for _ in range(4):

                auth.verify_login(
                    "EMP001",
                    "DEMO_WRONG"
                )

        event = self.get_events()[-1]

        self.assertEqual(event["outcome"], "blocked")

        self.assertEqual(
            event["reason"],
            "temporarily_throttled"
        )

    def test_04_invalid_identity_not_stored(self):

        with patch(
            "auth._verify_credentials",
            return_value=None
        ):

            auth.verify_login(
                "DEMO_ONLY_INVALID_ID",
                "DEMO_WRONG"
            )

        event = self.get_events()[-1]

        self.assertIsNone(event["actor_id"])
        self.assertIsNone(event["subject_id"])

    def test_05_password_not_stored(self):

        with patch(
            "auth._verify_credentials",
            return_value=None
        ):

            auth.verify_login(
                "EMP998",
                "DEMO_ONLY_PASSWORD"
            )

        events = self.get_events()

        self.assertNotIn(
            "DEMO_ONLY_PASSWORD",
            str(events)
        )

    def test_06_audit_failure_blocks_login(self):

        with patch(
            "auth._verify_credentials",
            return_value=self.user
        ):

            with patch(
                "auth.audit_logger.record",
                return_value=None
            ):

                result = auth.verify_login(
                    "EMP001",
                    "DEMO_CORRECT"
                )

        self.assertIsNone(result)


if __name__ == "__main__":

    unittest.main(verbosity=2)