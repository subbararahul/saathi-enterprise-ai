import unittest

from unittest.mock import patch

import web_review

from web_review import (
    begin_review,
    finish_review
)

from audit_context import get_current_trace_id

from web_services import (
    AUTH_ERROR,
    AUDIT_ERROR
)


REQUEST_ID = (
    "11111111-1111-4111-8111-111111111111"
)


class TestWebReview(unittest.TestCase):

    def start_patch(self, target, **kwargs):

        patcher = patch(target, **kwargs)

        mock = patcher.start()

        self.addCleanup(patcher.stop)

        return mock

    def setUp(self):

        self.user = {
            "employee_id": "EMP003",
            "name": "Priya",
            "role": "manager"
        }

        self.session_token = "mock-manager-session-A"

        self.now = 1000.0

        self.fail_completion = False

        self.request_traces = []

        self.submit_traces = []

        self.clear_pending()

        self.addCleanup(self.clear_pending)

        for module in (
            "web_review",
            "review_workflow",
            "web_services"
        ):

            self.start_patch(
                f"{module}.get_active_user",
                side_effect=self.current_user
            )

        self.start_patch(
            "web_leave.get_active_session_token",
            side_effect=lambda user_id: self.session_token
        )

        self.start_patch(
            "web_review.monotonic",
            side_effect=lambda: self.now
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

        self.start_patch(
            "web_manager.record_request_event",
            return_value="test-manager-audit"
        )

        self.mock_request_audit = self.start_patch(
            "web_services.record_request_event",
            side_effect=self.capture_audit
        )

        self.mock_workflow_audit = self.start_patch(
            "review_workflow.audit_logger.record",
            return_value="test-workflow-audit"
        )

        self.mock_prepare = self.start_patch(
            "review_workflow.prepare_review_via_mcp",
            side_effect=self.prepare_result
        )

        self.mock_submit = self.start_patch(
            "review_workflow.submit_review_via_mcp",
            side_effect=self.submit_result
        )

    def current_user(self):

        if self.user is None:

            return None

        return dict(self.user)

    def clear_pending(self):

        with web_review._review_lock:

            web_review._pending_reviews.clear()

    def capture_audit(
        self,
        user,
        event_type,
        outcome,
        reason=None
    ):

        self.request_traces.append(
            get_current_trace_id()
        )

        if (
            self.fail_completion
            and event_type == "REQUEST_COMPLETED"
        ):

            return None

        return "test-request-audit"

    def prepare_result(
        self,
        user_id,
        request_id,
        decision
    ):

        return {
            "ok": True,
            "reviewer_id": user_id,
            "request_id": request_id,
            "employee_id": "EMP001",
            "employee_name": "Alex",
            "leave_type": "annual",
            "start_date": "2027-01-12",
            "end_date": "2027-01-12",
            "requested_days": 1,
            "current_status": "pending",
            "decision": decision,
            "balance_before": 4,
            "balance_after": (
                3 if decision == "approve" else 4
            )
        }

    def submit_result(
        self,
        user_id,
        preview,
        confirmed
    ):

        self.submit_traces.append(
            get_current_trace_id()
        )

        return {
            "ok": True,
            "request_id": preview["request_id"],
            "employee_name": preview["employee_name"],
            "status": (
                "approved"
                if preview["decision"] == "approve"
                else "rejected"
            ),
            "remaining_balance": preview["balance_after"],
            "message": "Manager decision completed."
        }

    def create_preview(self, decision="approve"):

        result = begin_review(
            REQUEST_ID,
            decision
        )

        self.assertTrue(
            result["ok"],
            result
        )

        self.assertEqual(
            result["stage"],
            "preview"
        )

        return result

    # Test 1: Preview does not execute write
    def test_01_preview_without_write(self):

        result = self.create_preview()

        self.assertEqual(
            result["preview"]["balance_after"],
            3
        )

        self.mock_submit.assert_not_called()

    # Test 2: Manager confirms approval
    def test_02_confirm_approval(self):

        preview = self.create_preview()

        result = finish_review(
            preview["ticket"],
            "confirm"
        )

        self.assertTrue(result["ok"])

        self.assertEqual(
            result["status"],
            "approved"
        )

        self.assertEqual(
            result["remaining_balance"],
            3
        )

        self.mock_submit.assert_called_once()

    # Test 3: Manager confirms rejection
    def test_03_confirm_rejection(self):

        preview = self.create_preview("reject")

        result = finish_review(
            preview["ticket"],
            "confirm"
        )

        self.assertTrue(result["ok"])

        self.assertEqual(
            result["status"],
            "rejected"
        )

        self.assertEqual(
            result["remaining_balance"],
            4
        )

    # Test 4: Manager cancels decision
    def test_04_cancel_review(self):

        preview = self.create_preview()

        result = finish_review(
            preview["ticket"],
            "cancel"
        )

        self.assertFalse(result["ok"])

        self.mock_submit.assert_not_called()

    # Test 5: Duplicate confirmation denied
    def test_05_duplicate_confirmation(self):

        preview = self.create_preview()

        first = finish_review(
            preview["ticket"],
            "confirm"
        )

        second = finish_review(
            preview["ticket"],
            "confirm"
        )

        self.assertTrue(first["ok"])

        self.assertFalse(second["ok"])

        self.mock_submit.assert_called_once()

    # Test 6: Non-manager roles denied
    def test_06_non_manager_denied(self):

        for role in ("employee", "hr"):

            with self.subTest(role=role):

                self.user["role"] = role

                result = begin_review(
                    REQUEST_ID,
                    "approve"
                )

                self.assertFalse(result["ok"])

        self.mock_prepare.assert_not_called()

        self.mock_submit.assert_not_called()

    # Test 7: Another session denied
    def test_07_session_mismatch(self):

        preview = self.create_preview()

        self.session_token = "mock-manager-session-B"

        result = finish_review(
            preview["ticket"],
            "confirm"
        )

        self.assertFalse(result["ok"])

        self.mock_submit.assert_not_called()

    # Test 8: Another manager denied
    def test_08_manager_identity_mismatch(self):

        preview = self.create_preview()

        self.user["employee_id"] = "EMP006"

        self.user["name"] = "Another Manager"

        result = finish_review(
            preview["ticket"],
            "confirm"
        )

        self.assertFalse(result["ok"])

        self.mock_submit.assert_not_called()

    # Test 9: Role changes after preview
    def test_09_role_change(self):

        preview = self.create_preview()

        self.user["role"] = "employee"

        result = finish_review(
            preview["ticket"],
            "confirm"
        )

        self.assertFalse(result["ok"])

        self.mock_submit.assert_not_called()

    # Test 10: Ticket expiration
    def test_10_ticket_expiration(self):

        preview = self.create_preview()

        self.now += 301

        result = finish_review(
            preview["ticket"],
            "confirm"
        )

        self.assertFalse(result["ok"])

        self.mock_submit.assert_not_called()

    # Test 11: Invalid manager review preview
    def test_11_invalid_preview(self):

        invalid_fields = [
            ("reviewer_id", "EMP005"),
            ("employee_id", "EMP003"),
            ("decision", "reject"),
            ("balance_after", 999),
            ("current_status", "approved")
        ]

        for field, value in invalid_fields:

            with self.subTest(field=field):

                preview = self.prepare_result(
                    "EMP003",
                    REQUEST_ID,
                    "approve"
                )

                preview[field] = value

                self.mock_prepare.side_effect = None

                self.mock_prepare.return_value = preview

                result = begin_review(
                    REQUEST_ID,
                    "approve"
                )

                self.assertFalse(result["ok"])

        self.mock_submit.assert_not_called()

        self.assertEqual(
            len(web_review._pending_reviews),
            0
        )

    # Test 12: Backend rejects manager permissions
    def test_12_backend_access_denied(self):

        self.mock_prepare.side_effect = None

        self.mock_prepare.return_value = {
            "ok": False,
            "message": "Access denied."
        }

        result = begin_review(
            REQUEST_ID,
            "approve"
        )

        self.assertFalse(result["ok"])

        self.mock_submit.assert_not_called()

    # Test 13: Trace correlation
    def test_13_trace_correlation(self):

        previous_trace = get_current_trace_id()

        preview = self.create_preview()

        result = finish_review(
            preview["ticket"],
            "confirm"
        )

        self.assertTrue(result["ok"])

        self.assertEqual(
            len(self.submit_traces),
            1
        )

        trace_id = self.submit_traces[0]

        self.assertIsNotNone(trace_id)

        self.assertEqual(
            len(self.request_traces),
            8
        )

        for recorded_trace in self.request_traces:

            self.assertEqual(
                recorded_trace,
                trace_id
            )

        self.assertEqual(
            get_current_trace_id(),
            previous_trace
        )

    # Test 14: Post-write audit failure
    def test_14_postwrite_audit_failure(self):

        preview = self.create_preview()

        self.fail_completion = True

        result = finish_review(
            preview["ticket"],
            "confirm"
        )

        self.assertTrue(result["ok"])

        self.assertEqual(
            result["status"],
            "approved"
        )

        self.assertIn(
            "request_audit_warning",
            result
        )

    # Test 15: Invalid review input
    def test_15_invalid_input(self):

        invalid_cases = [
            ("invalid-id", "approve"),
            (REQUEST_ID, "invalid-decision")
        ]

        for values in invalid_cases:

            with self.subTest(values=values):

                result = begin_review(*values)

                self.assertFalse(result["ok"])

        self.mock_prepare.assert_not_called()

    # Test 16: Rate-limited confirmation
    def test_16_rate_limited_confirmation(self):

        preview = self.create_preview()

        self.mock_rate.return_value = {
            "ok": False,
            "reason": "rate_limit_exceeded",
            "retry_after_seconds": 30
        }

        result = finish_review(
            preview["ticket"],
            "confirm"
        )

        self.assertFalse(result["ok"])

        self.mock_submit.assert_not_called()

        self.assertIn(
            preview["ticket"],
            web_review._pending_reviews
        )

    # Test 17: Missing session
    def test_17_missing_session(self):

        preview = self.create_preview()

        self.user = None

        result = finish_review(
            preview["ticket"],
            "confirm"
        )

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["message"],
            AUTH_ERROR
        )

        self.mock_submit.assert_not_called()

    # Test 18: Preview audit failure
    def test_18_preview_audit_failure(self):

        self.fail_completion = True

        result = begin_review(
            REQUEST_ID,
            "approve"
        )

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["message"],
            AUDIT_ERROR
        )

        self.assertEqual(
            len(web_review._pending_reviews),
            0
        )

        self.mock_submit.assert_not_called()


if __name__ == "__main__":

    unittest.main(verbosity=2)