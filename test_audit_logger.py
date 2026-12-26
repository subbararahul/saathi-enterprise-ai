import sqlite3
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory

from audit_logger import (
    AuditLogger,
    new_trace_id
)


class TestAuditLogger(unittest.TestCase):

    def setUp(self):

        self.temp_dir = TemporaryDirectory()

        self.addCleanup(self.temp_dir.cleanup)

        self.db_path = (
            Path(self.temp_dir.name) / "test_audit.db"
        )

        self.logger = AuditLogger(
            db_path=self.db_path
        )

    def test_01_successful_login_event(self):

        result = self.logger.record(
            event_type="LOGIN",
            outcome="success",
            actor_id="EMP001",
            actor_role="employee"
        )

        self.assertIsNotNone(result)

    def test_02_failed_login_event(self):

        result = self.logger.record(
            event_type="LOGIN",
            outcome="denied",
            subject_id="EMP998",
            reason="invalid_credentials"
        )

        self.assertIsNotNone(result)

    def test_03_trace_correlation(self):

        trace_id = new_trace_id()

        first = self.logger.record(
            event_type="REQUEST_RECEIVED",
            outcome="started",
            actor_id="EMP001",
            actor_role="employee",
            trace_id=trace_id
        )

        second = self.logger.record(
            event_type="HR_BALANCE",
            outcome="success",
            actor_id="EMP001",
            actor_role="employee",
            trace_id=trace_id
        )

        self.assertNotEqual(first, second)

        conn = sqlite3.connect(
            str(self.db_path)
        )

        try:

            count = conn.execute("""
                SELECT COUNT(*)
                FROM audit_events
                WHERE trace_id = ?
            """, (trace_id,)).fetchone()[0]

            self.assertEqual(count, 2)

        finally:

            conn.close()

    def test_04_invalid_event_category(self):

        result = self.logger.record(
            event_type="UNKNOWN_EVENT",
            outcome="success"
        )

        self.assertIsNone(result)

    def test_05_sensitive_reason_rejected(self):

        result = self.logger.record(
            event_type="LOGIN",
            outcome="denied",
            reason="Password: DEMO_ONLY_PASSWORD"
        )

        self.assertIsNone(result)

    def test_06_invalid_employee_identifier(self):

        result = self.logger.record(
            event_type="LOGIN",
            outcome="success",
            actor_id="DEMO_ONLY_SESSION_TOKEN",
            actor_role="employee"
        )

        self.assertIsNone(result)

    def test_07_invalid_trace_identifier(self):

        result = self.logger.record(
            event_type="LOGIN",
            outcome="success",
            trace_id="INVALID_TRACE"
        )

        self.assertIsNone(result)

    def test_08_arbitrary_message_rejected(self):

        with self.assertRaises(TypeError):

            self.logger.record(
                event_type="LOGIN",
                outcome="denied",
                message="Password: DEMO_ONLY_PASSWORD"
            )

    def test_09_persistent_storage(self):

        self.logger.record(
            event_type="LOGIN",
            outcome="success",
            actor_id="EMP001",
            actor_role="employee"
        )

        restarted_logger = AuditLogger(
            db_path=self.db_path
        )

        restarted_logger.record(
            event_type="LOGOUT",
            outcome="success",
            actor_id="EMP001",
            actor_role="employee"
        )

        conn = sqlite3.connect(
            str(self.db_path)
        )

        try:

            count = conn.execute("""
                SELECT COUNT(*)
                FROM audit_events
            """).fetchone()[0]

            self.assertEqual(count, 2)

        finally:

            conn.close()

    def test_10_database_failure(self):

        broken_logger = AuditLogger(
            db_path=Path(self.temp_dir.name)
        )

        result = broken_logger.record(
            event_type="LOGIN",
            outcome="success"
        )

        self.assertIsNone(result)


if __name__ == "__main__":

    unittest.main(verbosity=2)