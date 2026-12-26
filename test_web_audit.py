import unittest

from copy import deepcopy
from unittest.mock import patch

from audit_logger import ALLOWED_OUTCOMES

from audit_viewer import parse_audit_command

from web_audit import (
    load_audit_report,
    build_audit_command
)

from web_services import (
    AUTH_ERROR,
    AUDIT_ERROR
)


AUDITOR = {
    "employee_id": "EMP004",
    "name": "Arjun",
    "role": "hr"
}

TRACE_ID = (
    "11111111-1111-4111-8111-111111111111"
)

TEST_EVENT = {
    "timestamp": "2026-12-25T15:00:00.000+00:00",
    "trace_id": TRACE_ID,
    "event_type": "LEAVE_REVIEW",
    "outcome": "success",
    "actor_id": "EMP003",
    "actor_role": "manager",
    "subject_id": "EMP001",
    "resource_id": (
        "22222222-2222-4222-8222-222222222222"
    ),
    "reason": "review_approved"
}


class TestWebAudit(unittest.TestCase):

    def start_patch(self, target, **kwargs):

        patcher = patch(target, **kwargs)

        mock = patcher.start()

        self.addCleanup(patcher.stop)

        return mock

    def setUp(self):

        self.mock_user = self.start_patch(
            "web_services.get_active_user",
            return_value=AUDITOR.copy()
        )

        self.mock_request_audit = self.start_patch(
            "web_services.record_request_event",
            return_value="test-event-id"
        )

        self.start_patch(
            "web_services.audit_logger.record",
            return_value="anonymous-event-id"
        )

        self.mock_access_audit = self.start_patch(
            "web_audit.record_audit_access",
            return_value="audit-access-event"
        )

        self.mock_rate = self.start_patch(
            "web_services.check_authenticated_request",
            return_value={
                "ok": True,
                "remaining": 9
            }
        )

        self.start_patch(
            "web_services.check_user_input",
            return_value={
                "ok": True,
                "reason": "allowed"
            }
        )

        self.mock_report = self.start_patch(
            "web_audit.get_audit_report",
            side_effect=self.make_report
        )

    # Helper: Generate simulated audit report
    def make_report(self, command):

        filters = parse_audit_command(command)

        mode = filters["mode"]

        summary = None

        if mode == "summary":

            summary = {
                outcome: 0
                for outcome in ALLOWED_OUTCOMES
            }

            summary["success"] = 1

        events = [
            deepcopy(TEST_EVENT)
        ]

        if mode == "incidents":

            events = []

        return {
            "ok": True,
            "mode": mode,
            "value": filters["value"],
            "summary": summary,
            "events": events,
            "truncated": False
        }

    # Test 1: Authorized HR summary
    def test_01_authorized_summary(self):

        result = load_audit_report("summary")

        self.assertTrue(result["ok"])

        self.assertEqual(
            result["total_events"],
            1
        )

        self.assertEqual(
            result["incident_events"],
            0
        )

    # Test 2: Employee denied
    def test_02_employee_denied(self):

        self.mock_user.return_value = {
            "employee_id": "EMP001",
            "name": "Alex",
            "role": "employee"
        }

        result = load_audit_report("summary")

        self.assertFalse(result["ok"])

        self.mock_report.assert_not_called()

    # Test 3: Manager denied
    def test_03_manager_denied(self):

        self.mock_user.return_value = {
            "employee_id": "EMP003",
            "name": "Priya",
            "role": "manager"
        }

        result = load_audit_report("summary")

        self.assertFalse(result["ok"])

        self.mock_report.assert_not_called()

    # Test 4: Unlisted HR employee denied
    def test_04_unlisted_hr_denied(self):

        self.mock_user.return_value = {
            "employee_id": "EMP005",
            "name": "Other HR",
            "role": "hr"
        }

        result = load_audit_report("summary")

        self.assertFalse(result["ok"])

        self.mock_report.assert_not_called()

    # Test 5: Missing authentication
    def test_05_missing_session(self):

        self.mock_user.return_value = None

        result = load_audit_report("summary")

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["message"],
            AUTH_ERROR
        )

        self.mock_report.assert_not_called()

    # Test 6: Filter normalization
    def test_06_filter_commands(self):

        cases = [
            (
                "event",
                "leave_review",
                "/audit event LEAVE_REVIEW"
            ),
            (
                "outcome",
                "SUCCESS",
                "/audit outcome success"
            ),
            (
                "actor",
                "emp003",
                "/audit actor EMP003"
            ),
            (
                "subject",
                "emp001",
                "/audit subject EMP001"
            ),
            (
                "trace",
                TRACE_ID,
                f"/audit trace {TRACE_ID}"
            )
        ]

        for mode, value, expected in cases:

            with self.subTest(mode=mode):

                command = build_audit_command(
                    mode,
                    value
                )

                self.assertEqual(
                    command,
                    expected
                )

                result = load_audit_report(
                    mode,
                    value
                )

                self.assertTrue(result["ok"])

    # Test 7: Invalid audit filter rejected
    def test_07_invalid_filter(self):

        invalid_cases = [
            ("unknown", ""),
            ("trace", "invalid-id"),
            ("event", "LOGIN extra"),
            ("event", "UNKNOWN_EVENT"),
            ("summary", "EMP001"),
            ("actor", ""),
            ("subject", None)
        ]

        for values in invalid_cases:

            with self.subTest(values=values):

                result = load_audit_report(*values)

                self.assertFalse(result["ok"])

        self.mock_report.assert_not_called()

    # Test 8: Backend retrieval failure
    def test_08_backend_failure(self):

        self.mock_report.side_effect = None

        self.mock_report.return_value = {
            "ok": False,
            "message": "Unable to retrieve audit records."
        }

        result = load_audit_report()

        self.assertFalse(result["ok"])

        self.assertNotIn(
            "events",
            result
        )

    # Test 9: Unexpected report mode
    def test_09_mode_mismatch(self):

        report = self.make_report(
            "/audit recent"
        )

        self.mock_report.side_effect = None

        self.mock_report.return_value = report

        result = load_audit_report("summary")

        self.assertFalse(result["ok"])

    # Test 10: Invalid audit event
    def test_10_invalid_audit_record(self):

        report = self.make_report(
            "/audit summary"
        )

        report["events"][0]["reason"] = (
            "invalid-unregistered-reason"
        )

        self.mock_report.side_effect = None

        self.mock_report.return_value = report

        result = load_audit_report()

        self.assertFalse(result["ok"])

        self.assertNotIn(
            "events",
            result
        )

    # Test 11: Mismatched trace record
    def test_11_trace_filter_mismatch(self):

        report = self.make_report(
            f"/audit trace {TRACE_ID}"
        )

        report["events"][0]["trace_id"] = (
            "33333333-3333-4333-8333-333333333333"
        )

        self.mock_report.side_effect = None

        self.mock_report.return_value = report

        result = load_audit_report(
            "trace",
            TRACE_ID
        )

        self.assertFalse(result["ok"])

    # Test 12: Invalid summary
    def test_12_invalid_summary(self):

        report = self.make_report(
            "/audit summary"
        )

        report["summary"]["success"] = -1

        self.mock_report.side_effect = None

        self.mock_report.return_value = report

        result = load_audit_report()

        self.assertFalse(result["ok"])

    # Test 13: Rate limit
    def test_13_rate_limit(self):

        self.mock_rate.return_value = {
            "ok": False,
            "reason": "rate_limit_exceeded",
            "retry_after_seconds": 30
        }

        result = load_audit_report()

        self.assertFalse(result["ok"])

        self.mock_report.assert_not_called()

    # Test 14: Final audit failure blocks disclosure
    def test_14_audit_failure(self):

        self.mock_request_audit.side_effect = [
            "request-event",
            "rate-event",
            "input-event",
            None
        ]

        result = load_audit_report()

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["message"],
            AUDIT_ERROR
        )

        self.assertNotIn(
            "events",
            result
        )

    # Test 15: Empty incident report
    def test_15_empty_incidents(self):

        result = load_audit_report(
            "incidents"
        )

        self.assertTrue(result["ok"])

        self.assertEqual(
            result["events"],
            []
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)