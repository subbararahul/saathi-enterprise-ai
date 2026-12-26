import unittest

from uuid import uuid4
from unittest.mock import patch

from leave_workflow import (
    prepare_node,
    confirmation_node,
    cancel_node
)

from leave_mcp_server import execute_confirmed_leave


class TestLeaveAudit(unittest.TestCase):

    def setUp(self):

        self.user = {
            "employee_id": "EMP001",
            "name": "Alex",
            "role": "employee"
        }

        self.request_id = str(uuid4())

        self.preview = {
            "ok": True,
            "employee_id": "EMP001"
        }

        self.state = {
            "user_id": "EMP001",
            "leave_type": "annual",
            "start_date": "2027-01-11",
            "end_date": "2027-01-11",
            "request_id": self.request_id,
            "trace_id": str(uuid4()),
            "preview": self.preview
        }

    def test_01_preview_logged(self):

        with (
            patch(
                "leave_workflow.get_active_user",
                return_value=self.user
            ),
            patch(
                "leave_workflow.prepare_leave_request",
                return_value=self.preview
            ),
            patch(
                "leave_workflow.record_leave_event",
                return_value="event"
            ) as logger
        ):

            result = prepare_node(self.state)

            self.assertTrue(result["preview"]["ok"])

            self.assertEqual(
                logger.call_args.args[1:3],
                ("LEAVE_PREVIEW", "success")
            )

    def test_02_preview_audit_failure(self):

        with (
            patch(
                "leave_workflow.get_active_user",
                return_value=self.user
            ),
            patch(
                "leave_workflow.prepare_leave_request",
                return_value=self.preview
            ),
            patch(
                "leave_workflow.record_leave_event",
                return_value=None
            )
        ):

            result = prepare_node(self.state)

            self.assertFalse(result["preview"]["ok"])

    def test_03_confirmation_logged(self):

        with (
            patch(
                "leave_workflow.interrupt",
                return_value=True
            ),
            patch(
                "leave_workflow.get_active_user",
                return_value=self.user
            ),
            patch(
                "leave_workflow.record_leave_event",
                return_value="event"
            ) as logger
        ):

            result = confirmation_node(self.state)

            self.assertTrue(result["confirmed"])

            self.assertEqual(
                logger.call_args.args[1:3],
                ("LEAVE_CONFIRMATION", "success")
            )

    def test_04_cancellation_logged(self):

        with (
            patch(
                "leave_workflow.interrupt",
                return_value=False
            ),
            patch(
                "leave_workflow.get_active_user",
                return_value=self.user
            ),
            patch(
                "leave_workflow.record_leave_event",
                return_value="event"
            ) as logger
        ):

            result = confirmation_node(self.state)

            self.assertFalse(result["confirmed"])

            cancelled = cancel_node({
                **self.state,
                **result
            })

            self.assertFalse(cancelled["result"]["ok"])

            self.assertEqual(
                logger.call_args.args[1:3],
                ("LEAVE_CONFIRMATION", "cancelled")
            )

    def test_05_missing_session(self):

        with (
            patch(
                "leave_mcp_server.validate_mcp_identity",
                return_value=None
            ),
            patch(
                "leave_mcp_server.record_mcp_event",
                return_value="event"
            ),
            patch(
                "leave_mcp_server.submit_leave_request"
            ) as submit
        ):

            result = execute_confirmed_leave(
                self.preview,
                self.request_id
            )

            self.assertFalse(result["ok"])

            submit.assert_not_called()

    def test_06_preview_identity_mismatch(self):

        with (
            patch(
                "leave_mcp_server.validate_mcp_identity",
                return_value=self.user
            ),
            patch(
                "leave_mcp_server.record_mcp_event",
                return_value="event"
            ),
            patch(
                "leave_mcp_server.submit_leave_request"
            ) as submit
        ):

            result = execute_confirmed_leave(
                {"employee_id": "EMP002"},
                self.request_id
            )

            self.assertFalse(result["ok"])

            submit.assert_not_called()

    def test_07_prewrite_audit_failure(self):

        with (
            patch(
                "leave_mcp_server.validate_mcp_identity",
                return_value=self.user
            ),
            patch(
                "leave_mcp_server.record_mcp_event",
                return_value=None
            ),
            patch(
                "leave_mcp_server.submit_leave_request"
            ) as submit
        ):

            result = execute_confirmed_leave(
                self.preview,
                self.request_id
            )

            self.assertFalse(result["ok"])

            submit.assert_not_called()

    def test_08_successful_submission_logged(self):

        with (
            patch(
                "leave_mcp_server.validate_mcp_identity",
                return_value=self.user
            ),
            patch(
                "leave_mcp_server.record_mcp_event",
                return_value="event"
            ) as logger,
            patch(
                "leave_mcp_server.submit_leave_request",
                return_value={
                    "ok": True,
                    "request_id": self.request_id,
                    "status": "pending"
                }
            )
        ):

            result = execute_confirmed_leave(
                self.preview,
                self.request_id
            )

            self.assertTrue(result["ok"])

            outcomes = [
                call.kwargs["outcome"]
                for call in logger.call_args_list
            ]

            self.assertEqual(
                outcomes,
                ["started", "success"]
            )

    def test_09_failed_submission_logged(self):

        with (
            patch(
                "leave_mcp_server.validate_mcp_identity",
                return_value=self.user
            ),
            patch(
                "leave_mcp_server.record_mcp_event",
                return_value="event"
            ) as logger,
            patch(
                "leave_mcp_server.submit_leave_request",
                return_value={
                    "ok": False,
                    "message": "Overlapping leave request exists."
                }
            )
        ):

            result = execute_confirmed_leave(
                self.preview,
                self.request_id
            )

            self.assertFalse(result["ok"])

            self.assertEqual(
                logger.call_args.kwargs["outcome"],
                "failed"
            )

    def test_10_postwrite_audit_failure(self):

        with (
            patch(
                "leave_mcp_server.validate_mcp_identity",
                return_value=self.user
            ),
            patch(
                "leave_mcp_server.record_mcp_event",
                side_effect=["event", None]
            ),
            patch(
                "leave_mcp_server.submit_leave_request",
                return_value={
                    "ok": True,
                    "request_id": self.request_id,
                    "status": "pending"
                }
            )
        ):

            result = execute_confirmed_leave(
                self.preview,
                self.request_id
            )

            self.assertTrue(result["ok"])

            self.assertFalse(result["audit_recorded"])


if __name__ == "__main__":

    unittest.main(verbosity=2)