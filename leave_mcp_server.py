import argparse
import json

from typing import Any
from mcp.server import MCPServer

from submit_leave import submit_leave_request

from mcp_security import (
    validate_mcp_identity,
    record_mcp_event
)

from audit_logger import valid_uuid


def execute_confirmed_leave(preview, request_id):

    # Validate employee session
    user = validate_mcp_identity()

    if user is None:

        record_mcp_event(
            event_type="LEAVE_SUBMIT",
            outcome="denied",
            resource_id=request_id,
            reason="session_invalid"
        )

        return {
            "ok": False,
            "message": "Invalid or expired session."
        }

    user_id = user["employee_id"]

    # Validate request ID
    if not valid_uuid(request_id):

        record_mcp_event(
            event_type="LEAVE_SUBMIT",
            outcome="failed",
            user=user,
            subject_id=user_id,
            reason="operation_failed"
        )

        return {
            "ok": False,
            "message": "Invalid request identifier."
        }

    # Verify that the preview belongs to the user
    if (
        not isinstance(preview, dict)
        or preview.get("employee_id") != user_id
    ):

        record_mcp_event(
            event_type="LEAVE_SUBMIT",
            outcome="denied",
            user=user,
            resource_id=request_id,
            reason="access_denied"
        )

        return {
            "ok": False,
            "message": "Preview identity mismatch."
        }

    # Persist audit event BEFORE performing a database write
    started_event = record_mcp_event(
        event_type="LEAVE_SUBMIT",
        outcome="started",
        user=user,
        subject_id=user_id,
        resource_id=request_id
    )

    if started_event is None:

        return {
            "ok": False,
            "message": (
                "Security audit service unavailable. "
                "Application not submitted."
            )
        }

    # Execute existing business logic
    try:

        result = submit_leave_request(
            user_id=user_id,
            preview=preview,
            request_id=request_id,
            confirmed=True
        )

    except Exception:

        record_mcp_event(
            event_type="LEAVE_SUBMIT",
            outcome="failed",
            user=user,
            subject_id=user_id,
            resource_id=request_id,
            reason="operation_failed"
        )

        return {
            "ok": False,
            "message": (
                "Leave operation could not be confirmed. "
                "Check request status before retrying."
            )
        }

    # Resolve actual operation outcome
    if result.get("ok") is True:

        outcome = "success"
        reason = None

    else:

        outcome = "failed"
        reason = "operation_failed"

    # Persist final operation outcome
    final_event = record_mcp_event(
        event_type="LEAVE_SUBMIT",
        outcome=outcome,
        user=user,
        subject_id=user_id,
        resource_id=request_id,
        reason=reason
    )

    if final_event is None:

        # The database operation may already be committed.
        # Never falsely report that it was rolled back.
        result = dict(result)

        result["audit_recorded"] = False

        result["message"] = (
            result.get("message", "Operation completed.")
            + " Audit recording could not be confirmed. "
            "Check request status before retrying."
        )

    return result


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--request-id",
        required=True
    )

    parser.add_argument(
        "--preview-json",
        required=True
    )

    args = parser.parse_args()

    try:

        preview = json.loads(args.preview_json)

    except json.JSONDecodeError:

        parser.error("Invalid preview JSON.")

    if not isinstance(preview, dict):

        parser.error("Invalid preview structure.")

    mcp = MCPServer("Saathi Secure Leave Server")

    @mcp.tool()
    def submit_confirmed_leave() -> dict[str, Any]:

        """Submit an authenticated leave application."""

        return execute_confirmed_leave(
            preview,
            args.request_id
        )

    mcp.run(transport="stdio")


if __name__ == "__main__":

    main()