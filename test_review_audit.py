import unittest

from unittest.mock import patch

from uuid import uuid4

import review_mcp_server as server

import review_workflow as workflow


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

REQUEST_ID = str(uuid4())

PREVIEW = {
    "ok": True,
    "reviewer_id": "EMP003",
    "request_id": REQUEST_ID,
    "employee_id": "EMP001",
    "employee_name": "Alex",
    "leave_type": "annual",
    "start_date": "2027-01-11",
    "end_date": "2027-01-11",
    "requested_days": 1,
    "current_status": "pending",
    "decision": "approve",
    "balance_before": 5,
    "balance_after": 4
}


class TestReviewAudit(unittest.TestCase):

    def setUp(self):

        identity_patch = patch.object(
            server,
            "validate_mcp_identity",
            return_value=MANAGER
        )

        self.identity = identity_patch.start()

        self.addCleanup(identity_patch.stop)

        audit_patch = patch.object(
            server,
            "record_mcp_event",
            return_value=str(uuid4())
        )

        self.audit = audit_patch.start()

        self.addCleanup(audit_patch.stop)

        prepare_patch = patch.object(
            server,
            "prepare_leave_review",
            return_value=dict(PREVIEW)
        )

        self.prepare = prepare_patch.start()

        self.addCleanup(prepare_patch.stop)

        submit_patch = patch.object(
            server,
            "submit_leave_review",
            return_value={
                "ok": True,
                "request_id": REQUEST_ID,
                "status": "approved",
                "remaining_balance": 4
            }
        )

        self.submit = submit_patch.start()

        self.addCleanup(submit_patch.stop)


    def test_01_tracking_success(self):

        with patch.object(
            server,
            "list_leave_requests",
            return_value={
                "ok": True,
                "employee_id": "EMP001",
                "requests": []
            }
        ):

            result = server.execute_list_requests(
                "EMP001"
            )

        self.assertTrue(result["ok"])

        event = self.audit.call_args.kwargs

        self.assertEqual(
            event["event_type"],
            "LEAVE_TRACK"
        )

        self.assertEqual(
            event["outcome"],
            "success"
        )


    def test_02_tracking_access_denied(self):

        self.identity.return_value = EMPLOYEE

        with patch.object(
            server,
            "list_leave_requests",
            return_value={
                "ok": False,
                "error": "Access denied."
            }
        ):

            result = server.execute_list_requests(
                "EMP002"
            )

        self.assertFalse(result["ok"])

        event = self.audit.call_args.kwargs

        self.assertEqual(
            event["outcome"],
            "denied"
        )


    def test_03_tracking_audit_failure(self):

        self.audit.return_value = None

        with patch.object(
            server,
            "list_leave_requests",
            return_value={
                "ok": True,
                "employee_id": "EMP001",
                "requests": []
            }
        ):

            result = server.execute_list_requests(
                "EMP001"
            )

        self.assertFalse(result["ok"])

        self.assertNotIn("requests", result)


    def test_04_review_preview_logged(self):

        result = server.execute_prepare_review(
            REQUEST_ID,
            "approve"
        )

        self.assertTrue(result["ok"])

        event = self.audit.call_args.kwargs

        self.assertEqual(
            event["event_type"],
            "LEAVE_REVIEW_PREVIEW"
        )

        self.assertEqual(
            event["outcome"],
            "success"
        )


    def test_05_employee_review_denied(self):

        self.identity.return_value = EMPLOYEE

        result = server.execute_prepare_review(
            REQUEST_ID,
            "approve"
        )

        self.assertFalse(result["ok"])

        self.prepare.assert_not_called()

        self.assertEqual(
            self.audit.call_args.kwargs["outcome"],
            "denied"
        )


    def test_06_invalid_session(self):

        self.identity.return_value = None

        result = server.execute_confirmed_review(
            dict(PREVIEW)
        )

        self.assertFalse(result["ok"])

        self.submit.assert_not_called()

        self.assertEqual(
            self.audit.call_args.kwargs["reason"],
            "session_invalid"
        )


    def test_07_reviewer_identity_mismatch(self):

        preview = dict(PREVIEW)

        preview["reviewer_id"] = "EMP002"

        result = server.execute_confirmed_review(
            preview
        )

        self.assertFalse(result["ok"])

        self.submit.assert_not_called()


    def test_08_prewrite_audit_failure(self):

        self.audit.return_value = None

        result = server.execute_confirmed_review(
            dict(PREVIEW)
        )

        self.assertFalse(result["ok"])

        self.submit.assert_not_called()


    def test_09_successful_approval(self):

        result = server.execute_confirmed_review(
            dict(PREVIEW)
        )

        self.assertTrue(result["ok"])

        self.submit.assert_called_once()

        outcomes = [
            call.kwargs["outcome"]
            for call in self.audit.call_args_list
        ]

        self.assertEqual(
            outcomes,
            ["started", "success"]
        )

        self.assertEqual(
            self.audit.call_args.kwargs["reason"],
            "review_approved"
        )


    def test_10_successful_rejection(self):

        preview = dict(PREVIEW)

        preview["decision"] = "reject"
        preview["balance_after"] = 5

        self.prepare.return_value = preview

        self.submit.return_value = {
            "ok": True,
            "status": "rejected",
            "remaining_balance": 5
        }

        result = server.execute_confirmed_review(
            preview
        )

        self.assertTrue(result["ok"])

        self.assertEqual(
            self.audit.call_args.kwargs["reason"],
            "review_rejected"
        )


    def test_11_failed_review_execution(self):

        self.submit.return_value = {
            "ok": False,
            "message": "Review failed."
        }

        result = server.execute_confirmed_review(
            dict(PREVIEW)
        )

        self.assertFalse(result["ok"])

        self.assertEqual(
            self.audit.call_args.kwargs["outcome"],
            "failed"
        )


    def test_12_postwrite_audit_failure(self):

        self.audit.side_effect = [
            str(uuid4()),
            None
        ]

        result = server.execute_confirmed_review(
            dict(PREVIEW)
        )

        self.assertTrue(result["ok"])

        self.assertFalse(
            result["audit_recorded"]
        )

        self.submit.assert_called_once()


    def test_13_confirmation_audit(self):

        state = {
            "user_id": "EMP003",
            "request_id": REQUEST_ID,
            "decision": "approve",
            "trace_id": str(uuid4()),
            "preview": dict(PREVIEW)
        }

        with patch.object(
            workflow,
            "interrupt",
            return_value=True
        ), patch.object(
            workflow,
            "get_active_user",
            return_value=MANAGER
        ), patch.object(
            workflow.audit_logger,
            "record",
            return_value=str(uuid4())
        ) as audit:

            result = workflow.confirmation_node(
                state
            )

        self.assertTrue(result["confirmed"])

        self.assertEqual(
            audit.call_args.kwargs["outcome"],
            "success"
        )


    def test_14_cancellation_audit(self):

        state = {
            "user_id": "EMP003",
            "request_id": REQUEST_ID,
            "decision": "approve",
            "trace_id": str(uuid4()),
            "preview": dict(PREVIEW)
        }

        with patch.object(
            workflow,
            "interrupt",
            return_value=False
        ), patch.object(
            workflow,
            "get_active_user",
            return_value=MANAGER
        ), patch.object(
            workflow.audit_logger,
            "record",
            return_value=str(uuid4())
        ) as audit:

            result = workflow.confirmation_node(
                state
            )

        self.assertFalse(result["confirmed"])

        self.assertEqual(
            audit.call_args.kwargs["outcome"],
            "cancelled"
        )


    def test_15_changed_preview_blocked(self):

        self.prepare.return_value = {
            **PREVIEW,
            "balance_before": 4,
            "balance_after": 3
        }

        result = server.execute_confirmed_review(
            dict(PREVIEW)
        )

        self.assertFalse(result["ok"])

        self.submit.assert_not_called()


if __name__ == "__main__":

    unittest.main(verbosity=2)