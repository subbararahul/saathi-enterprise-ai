import unittest

from unittest.mock import patch

import web_leave

from web_leave import (
    begin_leave,
    finish_leave
)

from audit_context import get_current_trace_id

from web_services import (
    AUTH_ERROR,
    AUDIT_ERROR
)


class TestWebLeave(unittest.TestCase):

    def setUp(self):

        self.user = {
            "employee_id": "EMP001",
            "name": "Alex",
            "role": "employee"
        }

        self.session_token = "mock-session-A"

        self.fail_completion = False

        self.request_traces = []

        self.submit_traces = []

        self.now = 1000.0

        # Reset pending workflow storage
        with web_leave._pending_lock:

            web_leave._pending.clear()

        self.addCleanup(self.clear_pending)

        # Mock session identity in all three modules
        for module in (
            "web_leave",
            "web_services",
            "leave_workflow"
        ):

            self.start_patch(
                f"{module}.get_active_user",
                side_effect=self.current_user
            )

        # Mock authenticated session token
        self.start_patch(
            "web_leave.get_active_session_token",
            side_effect=self.current_token
        )

        # Control confirmation ticket time
        self.start_patch(
            "web_leave.monotonic",
            side_effect=lambda: self.now
        )

        # Mock rate limiter
        self.mock_rate = self.start_patch(
            "web_services.check_authenticated_request",
            return_value={
                "ok": True,
                "remaining": 9
            }
        )

        # Mock input guardrails
        self.start_patch(
            "web_services.check_user_input",
            return_value={
                "ok": True,
                "reason": "allowed"
            }
        )

        # Mock request audit recording
        self.mock_request_audit = self.start_patch(
            "web_services.record_request_event",
            side_effect=self.capture_request_audit
        )

        # Mock workflow audit recording
        self.mock_workflow_audit = self.start_patch(
            "leave_workflow.audit_logger.record",
            return_value="test-audit-event"
        )

        # Mock leave preview business operation
        self.mock_prepare = self.start_patch(
            "leave_workflow.prepare_leave_request",
            side_effect=self.prepare_result
        )

        # Mock actual MCP submission
        self.mock_submit = self.start_patch(
            "leave_workflow.submit_leave_request",
            side_effect=self.submit_result
        )

    # Helper: Start a mock and register cleanup
    def start_patch(self, target, **kwargs):

        patcher = patch(target, **kwargs)

        mock = patcher.start()

        self.addCleanup(patcher.stop)

        return mock

    # Helper: Clear pending workflows
    def clear_pending(self):

        with web_leave._pending_lock:

            web_leave._pending.clear()

    # Helper: Return current user
    def current_user(self):

        if self.user is None:

            return None

        return dict(self.user)

    # Helper: Return current session
    def current_token(self, user_id):

        if self.user is None:

            raise PermissionError("Invalid session.")

        if self.user["employee_id"] != user_id:

            raise PermissionError("Identity mismatch.")

        return self.session_token

    # Helper: Capture request audit traces
    def capture_request_audit(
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

    # Helper: Simulate leave preview
    def prepare_result(
        self,
        user_id,
        leave_type,
        start_date,
        end_date
    ):

        return {
            "ok": True,
            "employee_id": user_id,
            "employee_name": self.user["name"],
            "leave_type": leave_type,
            "start_date": start_date,
            "end_date": end_date,
            "requested_days": 1,
            "available_balance": 4,
            "balance_after_approval": 3,
            "status": "awaiting_confirmation"
        }

    # Helper: Simulate confirmed MCP submission
    def submit_result(
        self,
        user_id,
        preview,
        request_id,
        confirmed
    ):

        self.submit_traces.append(
            get_current_trace_id()
        )

        return {
            "ok": True,
            "request_id": request_id,
            "status": "pending",
            "message": "Leave submitted for manager approval."
        }

    # Helper: Start a valid application
    def create_preview(self):

        result = begin_leave(
            "annual",
            "2027-01-12",
            "2027-01-12"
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

    # Test 1: Preview pauses without submission
    def test_01_preview_without_write(self):

        result = self.create_preview()

        self.assertIn(
            "ticket",
            result
        )

        self.assertEqual(
            result["preview"]["requested_days"],
            1
        )

        self.mock_submit.assert_not_called()

    # Test 2: Confirm resumes and submits
    def test_02_confirm_application(self):

        preview = self.create_preview()

        result = finish_leave(
            preview["ticket"],
            "confirm"
        )

        self.assertTrue(result["ok"])

        self.assertEqual(
            result["status"],
            "pending"
        )

        self.mock_submit.assert_called_once()

        arguments = self.mock_submit.call_args.kwargs

        self.assertEqual(
            arguments["user_id"],
            "EMP001"
        )

        self.assertIs(
            arguments["confirmed"],
            True
        )

    # Test 3: Cancel does not submit
    def test_03_cancel_application(self):

        preview = self.create_preview()

        result = finish_leave(
            preview["ticket"],
            "cancel"
        )

        self.assertFalse(result["ok"])

        self.assertIn(
            "cancelled",
            result["message"].lower()
        )

        self.mock_submit.assert_not_called()

    # Test 4: Reject duplicate confirmation
    def test_04_duplicate_confirmation(self):

        preview = self.create_preview()

        first = finish_leave(
            preview["ticket"],
            "confirm"
        )

        second = finish_leave(
            preview["ticket"],
            "confirm"
        )

        self.assertTrue(first["ok"])

        self.assertFalse(second["ok"])

        self.mock_submit.assert_called_once()

    # Test 5: Same employee, different session
    def test_05_different_session_denied(self):

        preview = self.create_preview()

        self.session_token = "mock-session-B"

        result = finish_leave(
            preview["ticket"],
            "confirm"
        )

        self.assertFalse(result["ok"])

        self.mock_submit.assert_not_called()

        # Original session remains authorized
        self.session_token = "mock-session-A"

        result = finish_leave(
            preview["ticket"],
            "confirm"
        )

        self.assertTrue(result["ok"])

        self.mock_submit.assert_called_once()

    # Test 6: Another employee cannot confirm
    def test_06_different_employee_denied(self):

        preview = self.create_preview()

        self.user = {
            "employee_id": "EMP002",
            "name": "Meera",
            "role": "employee"
        }

        self.session_token = "mock-session-B"

        result = finish_leave(
            preview["ticket"],
            "confirm"
        )

        self.assertFalse(result["ok"])

        self.mock_submit.assert_not_called()

    # Test 7: Expired ticket rejected
    def test_07_ticket_expiration(self):

        preview = self.create_preview()

        self.now += 301

        result = finish_leave(
            preview["ticket"],
            "confirm"
        )

        self.assertFalse(result["ok"])

        self.mock_submit.assert_not_called()

        self.assertNotIn(
            preview["ticket"],
            web_leave._pending
        )

    # Test 8: Invalid leave input
    def test_08_invalid_leave_input(self):

        invalid_inputs = [
            (
                "invalid",
                "2027-01-12",
                "2027-01-12"
            ),
            (
                "annual",
                "invalid-date",
                "2027-01-12"
            ),
            (
                "annual",
                "2027-01-15",
                "2027-01-12"
            )
        ]

        for values in invalid_inputs:

            with self.subTest(values=values):

                result = begin_leave(*values)

                self.assertFalse(result["ok"])

        self.mock_prepare.assert_not_called()

        self.mock_submit.assert_not_called()

    # Test 9: Missing session
    def test_09_missing_session(self):

        preview = self.create_preview()

        self.user = None

        result = finish_leave(
            preview["ticket"],
            "confirm"
        )

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["message"],
            AUTH_ERROR
        )

        self.mock_submit.assert_not_called()

    # Test 10: Rate-limited confirmation
    def test_10_rate_limited_confirmation(self):

        preview = self.create_preview()

        self.mock_rate.return_value = {
            "ok": False,
            "reason": "rate_limit_exceeded",
            "retry_after_seconds": 30
        }

        result = finish_leave(
            preview["ticket"],
            "confirm"
        )

        self.assertFalse(result["ok"])

        self.mock_submit.assert_not_called()

        # Ticket remains available until expiration
        self.assertIn(
            preview["ticket"],
            web_leave._pending
        )

        # Simulate successful retry
        self.mock_rate.return_value = {
            "ok": True,
            "remaining": 9
        }

        result = finish_leave(
            preview["ticket"],
            "confirm"
        )

        self.assertTrue(result["ok"])

        self.mock_submit.assert_called_once()

    # Test 11: Trace correlation across both requests
    def test_11_trace_correlation(self):

        previous_trace = get_current_trace_id()

        preview = self.create_preview()

        result = finish_leave(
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

        for call in self.mock_workflow_audit.call_args_list:

            self.assertEqual(
                call.kwargs["trace_id"],
                trace_id
            )

        self.assertEqual(
            get_current_trace_id(),
            previous_trace
        )

    # Test 12: Preserve result after final audit failure
    def test_12_postwrite_audit_failure(self):

        preview = self.create_preview()

        self.fail_completion = True

        result = finish_leave(
            preview["ticket"],
            "confirm"
        )

        self.assertTrue(result["ok"])

        self.assertEqual(
            result["status"],
            "pending"
        )

        self.assertIn(
            "request_audit_warning",
            result
        )

        self.mock_submit.assert_called_once()

    # Test 13: Preview audit failure leaves no ticket
    def test_13_preview_audit_failure(self):

        self.fail_completion = True

        result = begin_leave(
            "annual",
            "2027-01-12",
            "2027-01-12"
        )

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["message"],
            AUDIT_ERROR
        )

        self.assertEqual(
            len(web_leave._pending),
            0
        )

        self.mock_submit.assert_not_called()

    # Test 14: Invalid confirmation action
    def test_14_invalid_confirmation_action(self):

        preview = self.create_preview()

        result = finish_leave(
            preview["ticket"],
            "invalid-action"
        )

        self.assertFalse(result["ok"])

        self.mock_submit.assert_not_called()

        self.assertIn(
            preview["ticket"],
            web_leave._pending
        )

    # Test 15: Uncertain submission outcome
    def test_15_uncertain_submission_outcome(self):

        preview = self.create_preview()

        self.mock_submit.side_effect = RuntimeError(
            "Simulated submission failure"
        )

        result = finish_leave(
            preview["ticket"],
            "confirm"
        )

        self.assertFalse(result["ok"])

        self.assertIn(
            "could not be confirmed",
            result["message"]
        )

        self.assertNotIn(
            preview["ticket"],
            web_leave._pending
        )

        # The consumed ticket cannot be retried
        finish_leave(
            preview["ticket"],
            "confirm"
        )

        self.mock_submit.assert_called_once()

    # Test 16: Maximum pending workflow limit
    def test_16_pending_workflow_limit(self):

        with patch(
            "web_leave.MAX_PENDING_WORKFLOWS",
            1
        ):

            self.create_preview()

            result = begin_leave(
                "annual",
                "2027-01-13",
                "2027-01-13"
            )

            self.assertFalse(result["ok"])

            self.assertIn(
                "Too many pending applications",
                result["message"]
            )

            self.assertEqual(
                len(web_leave._pending),
                1
            )

            self.mock_submit.assert_not_called()


if __name__ == "__main__":

    unittest.main(verbosity=2)