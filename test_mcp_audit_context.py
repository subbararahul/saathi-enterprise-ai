import os
import sqlite3
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from audit_context import request_trace

from audit_logger import (
    AuditLogger,
    new_trace_id,
    valid_uuid
)

from mcp_security import (
    SESSION_ENV,
    TRACE_ENV,
    get_mcp_environment,
    get_mcp_trace_id,
    validate_mcp_identity,
    record_mcp_event
)


class TestMCPAuditContext(unittest.TestCase):

    def setUp(self):

        self.temp_dir = TemporaryDirectory()

        self.addCleanup(self.temp_dir.cleanup)

        self.db_path = (
            Path(self.temp_dir.name) / "test_audit.db"
        )

        self.user = {
            "employee_id": "EMP001",
            "name": "Alex",
            "role": "employee"
        }

        self.logger_patch = patch(
            "mcp_security.audit_logger",
            AuditLogger(self.db_path)
        )

        self.logger_patch.start()

        self.addCleanup(self.logger_patch.stop)

    def test_01_trace_propagation(self):

        with request_trace() as trace_id:

            with patch(
                "mcp_security.get_active_session_token",
                return_value="DEMO_ONLY_TOKEN"
            ):

                environment = get_mcp_environment(
                    "EMP001"
                )

                self.assertEqual(
                    environment[TRACE_ENV],
                    trace_id
                )

    def test_02_standalone_trace_generation(self):

        with patch(
            "mcp_security.get_active_session_token",
            return_value="DEMO_ONLY_TOKEN"
        ):

            environment = get_mcp_environment(
                "EMP001"
            )

            self.assertTrue(
                valid_uuid(environment[TRACE_ENV])
            )

    def test_03_server_reads_trace(self):

        trace_id = new_trace_id()

        with patch.dict(
            os.environ,
            {TRACE_ENV: trace_id}
        ):

            self.assertEqual(
                get_mcp_trace_id(),
                trace_id
            )

    def test_04_invalid_trace_rejected(self):

        with patch.dict(
            os.environ,
            {TRACE_ENV: "INVALID_TRACE"}
        ):

            result = get_mcp_trace_id()

            self.assertTrue(valid_uuid(result))

            self.assertNotEqual(
                result,
                "INVALID_TRACE"
            )

    def test_05_trace_does_not_authenticate(self):

        with patch.dict(
            os.environ,
            {TRACE_ENV: new_trace_id()},
            clear=True
        ):

            with patch(
                "mcp_security.validate_session",
                return_value=None
            ):

                self.assertIsNone(
                    validate_mcp_identity()
                )

    def test_06_authenticated_event_logged(self):

        trace_id = new_trace_id()

        with patch.dict(
            os.environ,
            {TRACE_ENV: trace_id}
        ):

            event_id = record_mcp_event(
                event_type="HR_BALANCE",
                outcome="success",
                user=self.user,
                subject_id="EMP001"
            )

        self.assertIsNotNone(event_id)

        conn = sqlite3.connect(
            str(self.db_path)
        )

        try:

            row = conn.execute("""
                SELECT trace_id, actor_id, subject_id
                FROM audit_events
                WHERE event_id = ?
            """, (event_id,)).fetchone()

            self.assertEqual(
                row,
                (trace_id, "EMP001", "EMP001")
            )

        finally:

            conn.close()

    def test_07_unauthenticated_success_rejected(self):

        result = record_mcp_event(
            event_type="HR_BALANCE",
            outcome="success"
        )

        self.assertIsNone(result)

    def test_08_invalid_actor_rejected(self):

        result = record_mcp_event(
            event_type="HR_BALANCE",
            outcome="success",
            user={
                "employee_id": "EMP001",
                "role": "unknown"
            }
        )

        self.assertIsNone(result)

    def test_09_unauthorized_event_logged(self):

        event_id = record_mcp_event(
            event_type="HR_BALANCE",
            outcome="denied",
            user=self.user,
            subject_id="EMP002",
            reason="access_denied"
        )

        self.assertIsNotNone(event_id)

    def test_10_identity_mismatch_rejected(self):

        with patch(
            "mcp_security.get_active_session_token",
            side_effect=PermissionError(
                "Identity mismatch"
            )
        ):

            with self.assertRaises(PermissionError):

                get_mcp_environment("EMP002")


if __name__ == "__main__":

    unittest.main(verbosity=2)