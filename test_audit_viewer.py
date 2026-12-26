import sqlite3
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import audit_viewer as viewer

from audit_logger import AuditLogger

from audit_context import request_trace


HR = {
    "employee_id": "EMP004",
    "name": "Arjun",
    "role": "hr"
}

EMPLOYEE = {
    "employee_id": "EMP001",
    "name": "Alex",
    "role": "employee"
}

MANAGER = {
    "employee_id": "EMP003",
    "name": "Priya",
    "role": "manager"
}


class TestAuditViewer(unittest.TestCase):

    def setUp(self):

        temporary = TemporaryDirectory()

        self.addCleanup(temporary.cleanup)

        self.db_path = (
            Path(temporary.name)
            / "test_audit.db"
        )

        self.logger = AuditLogger(
            self.db_path
        )

        self.trace_id = str(uuid4())

        # Create synthetic test events
        self.logger.record(
            event_type="LOGIN",
            outcome="success",
            actor_id="EMP001",
            actor_role="employee",
            trace_id=self.trace_id
        )

        self.logger.record(
            event_type="HR_BALANCE",
            outcome="denied",
            actor_id="EMP001",
            actor_role="employee",
            subject_id="EMP002",
            reason="access_denied",
            trace_id=self.trace_id
        )

        self.logger.record(
            event_type="RAG_QUERY",
            outcome="success",
            actor_id="EMP003",
            actor_role="manager"
        )

        self.logger.record(
            event_type="LEAVE_CONFIRMATION",
            outcome="cancelled",
            actor_id="EMP001",
            actor_role="employee",
            reason="user_cancelled"
        )

        path_patch = patch.object(
            viewer,
            "AUDIT_DB",
            self.db_path
        )

        path_patch.start()

        self.addCleanup(path_patch.stop)

        logger_patch = patch.object(
            viewer,
            "audit_logger",
            self.logger
        )

        logger_patch.start()

        self.addCleanup(logger_patch.stop)

        user_patch = patch.object(
            viewer,
            "get_active_user",
            return_value=HR
        )

        self.user = user_patch.start()

        self.addCleanup(user_patch.stop)


    def test_01_hr_summary(self):

        result = viewer.get_audit_report(
            "/audit"
        )

        self.assertTrue(result["ok"])

        self.assertEqual(
            result["summary"]["denied"],
            1
        )


    def test_02_employee_denied(self):

        self.user.return_value = EMPLOYEE

        with patch.object(
            viewer,
            "_read_audit_report"
        ) as read:

            result = viewer.get_audit_report(
                "/audit"
            )

        self.assertFalse(result["ok"])

        read.assert_not_called()


    def test_03_manager_denied(self):

        self.user.return_value = MANAGER

        result = viewer.get_audit_report(
            "/audit"
        )

        self.assertFalse(result["ok"])


    def test_04_unlisted_hr_denied(self):

        self.user.return_value = {
            "employee_id": "EMP005",
            "role": "hr"
        }

        result = viewer.get_audit_report(
            "/audit"
        )

        self.assertFalse(result["ok"])


    def test_05_missing_session(self):

        self.user.return_value = None

        result = viewer.get_audit_report(
            "/audit"
        )

        self.assertFalse(result["ok"])

        self.assertNotIn("events", result)


    def test_06_event_filter(self):

        result = viewer.get_audit_report(
            "/audit event HR_BALANCE"
        )

        self.assertTrue(result["ok"])

        self.assertEqual(
            len(result["events"]),
            1
        )

        self.assertEqual(
            result["events"][0]["event_type"],
            "HR_BALANCE"
        )


    def test_07_outcome_filter(self):

        result = viewer.get_audit_report(
            "/audit outcome denied"
        )

        self.assertTrue(result["ok"])

        self.assertEqual(
            len(result["events"]),
            1
        )

        self.assertEqual(
            result["events"][0]["outcome"],
            "denied"
        )


    def test_08_actor_filter(self):

        result = viewer.get_audit_report(
            "/audit actor EMP001"
        )

        self.assertTrue(result["ok"])

        self.assertEqual(
            len(result["events"]),
            3
        )

        for event in result["events"]:

            self.assertEqual(
                event["actor_id"],
                "EMP001"
            )


    def test_09_subject_filter(self):

        result = viewer.get_audit_report(
            "/audit subject EMP002"
        )

        self.assertTrue(result["ok"])

        matching = [
            event
            for event in result["events"]
            if event["event_type"] == "HR_BALANCE"
        ]

        self.assertEqual(len(matching), 1)


    def test_10_trace_investigation(self):

        result = viewer.get_audit_report(
            f"/audit trace {self.trace_id}"
        )

        self.assertTrue(result["ok"])

        events = [
            event["event_type"]
            for event in result["events"]
        ]

        self.assertEqual(
            events,
            ["LOGIN", "HR_BALANCE"]
        )


    def test_11_incident_filter(self):

        result = viewer.get_audit_report(
            "/audit incidents"
        )

        self.assertTrue(result["ok"])

        for event in result["events"]:

            self.assertIn(
                event["outcome"],
                (
                    "denied",
                    "blocked",
                    "failed"
                )
            )


    def test_12_invalid_filter_rejected(self):

        with patch.object(
            viewer,
            "_read_audit_report"
        ) as read:

            result = viewer.get_audit_report(
                "/audit actor INVALID_ID"
            )

        self.assertFalse(result["ok"])

        read.assert_not_called()


    def test_13_initial_audit_failure(self):

        with patch.object(
            self.logger,
            "record",
            return_value=None
        ), patch.object(
            viewer,
            "_read_audit_report"
        ) as read:

            result = viewer.get_audit_report(
                "/audit"
            )

        self.assertFalse(result["ok"])

        read.assert_not_called()


    def test_14_database_failure(self):

        with patch.object(
            viewer,
            "_read_audit_report",
            side_effect=sqlite3.OperationalError(
                "Test database failure"
            )
        ):

            result = viewer.get_audit_report(
                "/audit"
            )

        self.assertFalse(result["ok"])

        self.assertNotIn("events", result)


    def test_15_final_audit_failure(self):

        with patch.object(
            self.logger,
            "record",
            side_effect=[
                str(uuid4()),
                None
            ]
        ):

            result = viewer.get_audit_report(
                "/audit"
            )

        self.assertFalse(result["ok"])

        self.assertNotIn("events", result)


    def test_16_session_expiration(self):

        self.user.side_effect = [
            HR,
            None
        ]

        result = viewer.get_audit_report(
            "/audit"
        )

        self.assertFalse(result["ok"])

        self.assertNotIn("events", result)


    def test_17_auditor_activity_logged(self):

        with request_trace() as trace_id:

            result = viewer.get_audit_report(
                "/audit"
            )

        self.assertTrue(result["ok"])

        conn = sqlite3.connect(self.db_path)

        try:

            rows = conn.execute(
                """
                SELECT outcome, actor_id, trace_id
                FROM audit_events
                WHERE event_type = ?
                ORDER BY rowid
                """,
                ("AUDIT_VIEW",)
            ).fetchall()

        finally:

            conn.close()

        self.assertEqual(
            rows,
            [
                ("started", "EMP004", trace_id),
                ("success", "EMP004", trace_id)
            ]
        )


    def test_18_no_answer_reason_supported(self):

        event_id = self.logger.record(
            event_type="RAG_QUERY",
            outcome="completed",
            actor_id="EMP001",
            actor_role="employee",
            reason="no_answer"
        )

        self.assertIsNotNone(event_id)


if __name__ == "__main__":

    unittest.main(verbosity=2)