import argparse
import json

from typing import Any
from mcp.server import MCPServer

from leave_status import list_leave_requests

from leave_approval import (
    prepare_leave_review,
    submit_leave_review
)

from mcp_security import (
    validate_mcp_identity,
    record_mcp_event
)

from audit_logger import valid_uuid


# Identify the reason for a failed operation
def classify_failure(result):

    message = result.get(
        "message",
        result.get("error", "")
    )

    if isinstance(message, str):

        if message.startswith("Access denied"):

            return "denied", "access_denied"

    return "failed", "operation_failed"


# 1. Audited leave request tracking
def execute_list_requests(target_id=None):

    user = validate_mcp_identity()

    if user is None:

        record_mcp_event(
            event_type="LEAVE_TRACK",
            outcome="denied",
            subject_id=target_id,
            reason="session_invalid"
        )

        return {
            "ok": False,
            "error": "Invalid or expired session."
        }

    user_id = user["employee_id"]

    subject_id = (
        user_id if target_id is None else target_id
    )

    try:

        result = list_leave_requests(
            user_id=user_id,
            target_id=target_id
        )

    except Exception:

        record_mcp_event(
            event_type="LEAVE_TRACK",
            outcome="failed",
            user=user,
            subject_id=subject_id,
            reason="operation_failed"
        )

        return {
            "ok": False,
            "error": "Unable to retrieve leave requests."
        }

    if result.get("ok") is True:

        outcome = "success"
        reason = None

        subject_id = result["employee_id"]

    else:

        outcome, reason = classify_failure(result)

    event_id = record_mcp_event(
        event_type="LEAVE_TRACK",
        outcome=outcome,
        user=user,
        subject_id=subject_id,
        reason=reason
    )

    # Do not disclose data if auditing fails
    if not event_id:

        return {
            "ok": False,
            "error": (
                "Security audit unavailable. "
                "Leave requests not disclosed."
            )
        }

    return result


# 2. Audited manager review preview
def execute_prepare_review(request_id, decision):

    user = validate_mcp_identity()

    if user is None:

        record_mcp_event(
            event_type="LEAVE_REVIEW_PREVIEW",
            outcome="denied",
            resource_id=request_id,
            reason="session_invalid"
        )

        return {
            "ok": False,
            "message": "Invalid or expired session."
        }

    if user["role"] != "manager":

        record_mcp_event(
            event_type="LEAVE_REVIEW_PREVIEW",
            outcome="denied",
            user=user,
            resource_id=request_id,
            reason="access_denied"
        )

        return {
            "ok": False,
            "message": (
                "Access denied. Manager role required."
            )
        }

    if not valid_uuid(request_id):

        record_mcp_event(
            event_type="LEAVE_REVIEW_PREVIEW",
            outcome="failed",
            user=user,
            reason="operation_failed"
        )

        return {
            "ok": False,
            "message": "Invalid request ID."
        }

    try:

        result = prepare_leave_review(
            user_id=user["employee_id"],
            request_id=request_id,
            decision=decision
        )

    except Exception:

        record_mcp_event(
            event_type="LEAVE_REVIEW_PREVIEW",
            outcome="failed",
            user=user,
            resource_id=request_id,
            reason="operation_failed"
        )

        return {
            "ok": False,
            "message": "Unable to prepare review."
        }

    if result.get("ok") is True:

        outcome = "success"
        reason = None
        subject_id = result["employee_id"]

    else:

        outcome, reason = classify_failure(result)
        subject_id = None

    event_id = record_mcp_event(
        event_type="LEAVE_REVIEW_PREVIEW",
        outcome=outcome,
        user=user,
        subject_id=subject_id,
        resource_id=request_id,
        reason=reason
    )

    if not event_id:

        return {
            "ok": False,
            "message": (
                "Security audit unavailable. "
                "Review preview not disclosed."
            )
        }

    return result


# 3. Audited manager review execution
def execute_confirmed_review(preview):

    request_id = None

    if isinstance(preview, dict):

        request_id = preview.get("request_id")

    user = validate_mcp_identity()

    if user is None:

        record_mcp_event(
            event_type="LEAVE_REVIEW",
            outcome="denied",
            resource_id=request_id,
            reason="session_invalid"
        )

        return {
            "ok": False,
            "message": "Invalid or expired session."
        }

    if user["role"] != "manager":

        record_mcp_event(
            event_type="LEAVE_REVIEW",
            outcome="denied",
            user=user,
            resource_id=request_id,
            reason="access_denied"
        )

        return {
            "ok": False,
            "message": (
                "Access denied. Manager role required."
            )
        }

    user_id = user["employee_id"]

    if (
        not isinstance(preview, dict)
        or preview.get("reviewer_id") != user_id
    ):

        record_mcp_event(
            event_type="LEAVE_REVIEW",
            outcome="denied",
            user=user,
            resource_id=request_id,
            reason="access_denied"
        )

        return {
            "ok": False,
            "message": "Reviewer identity mismatch."
        }

    if (
        preview.get("ok") is not True
        or not valid_uuid(request_id)
        or preview.get("decision") not in (
            "approve",
            "reject"
        )
    ):

        record_mcp_event(
            event_type="LEAVE_REVIEW",
            outcome="failed",
            user=user,
            resource_id=request_id,
            reason="operation_failed"
        )

        return {
            "ok": False,
            "message": "Invalid review preview."
        }

    # Revalidate against trusted database information
    try:

        current = prepare_leave_review(
            user_id=user_id,
            request_id=request_id,
            decision=preview["decision"]
        )

    except Exception:

        record_mcp_event(
            event_type="LEAVE_REVIEW",
            outcome="failed",
            user=user,
            resource_id=request_id,
            reason="operation_failed"
        )

        return {
            "ok": False,
            "message": "Unable to validate review."
        }

    if current.get("ok") is not True:

        outcome, reason = classify_failure(current)

        record_mcp_event(
            event_type="LEAVE_REVIEW",
            outcome=outcome,
            user=user,
            resource_id=request_id,
            reason=reason
        )

        return current

    if current != preview:

        record_mcp_event(
            event_type="LEAVE_REVIEW",
            outcome="failed",
            user=user,
            resource_id=request_id,
            reason="operation_failed"
        )

        return {
            "ok": False,
            "message": (
                "Review details changed. "
                "Generate a new preview."
            )
        }

    subject_id = current["employee_id"]

    # Audit BEFORE changing the database
    event_id = record_mcp_event(
        event_type="LEAVE_REVIEW",
        outcome="started",
        user=user,
        subject_id=subject_id,
        resource_id=request_id
    )

    if not event_id:

        return {
            "ok": False,
            "message": (
                "Security audit unavailable. "
                "Manager decision not submitted."
            )
        }

    # Execute existing transaction logic
    try:

        result = submit_leave_review(
            user_id=user_id,
            preview=preview,
            confirmed=True
        )

    except Exception:

        record_mcp_event(
            event_type="LEAVE_REVIEW",
            outcome="failed",
            user=user,
            subject_id=subject_id,
            resource_id=request_id,
            reason="operation_failed"
        )

        return {
            "ok": False,
            "message": (
                "Review execution failed. "
                "Check request status before retrying."
            )
        }

    # Classify the final outcome
    if result.get("ok") is True:

        outcome = "success"

        reason = {
            "approved": "review_approved",
            "rejected": "review_rejected"
        }.get(result.get("status"))

    else:

        outcome, reason = classify_failure(result)

    final_event = record_mcp_event(
        event_type="LEAVE_REVIEW",
        outcome=outcome,
        user=user,
        subject_id=subject_id,
        resource_id=request_id,
        reason=reason
    )

    # A database transaction may already be committed.
    # Preserve the real result if final auditing fails.
    if not final_event:

        result = dict(result)

        result["audit_recorded"] = False

        result["message"] = (
            result.get("message", "Review processed.")
            + " Warning: Final audit could not be recorded."
            + " Check request status before retrying."
        )

    return result


# 4. Configure MCP server
def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        choices=["read", "write"],
        required=True
    )

    parser.add_argument("--preview-json")

    args = parser.parse_args()

    mcp = MCPServer(
        "Saathi Secure Review Server"
    )

    # Read-only tools
    if args.mode == "read":

        @mcp.tool()
        def list_requests(
            target_id: str | None = None
        ) -> dict[str, Any]:

            """Retrieve authorized leave requests."""

            return execute_list_requests(target_id)

        @mcp.tool()
        def prepare_review(
            request_id: str,
            decision: str
        ) -> dict[str, Any]:

            """Prepare an authenticated manager review."""

            return execute_prepare_review(
                request_id,
                decision
            )

    # Confirmed write tool
    else:

        if not args.preview_json:

            parser.error(
                "Confirmed preview is required."
            )

        try:

            preview = json.loads(args.preview_json)

        except json.JSONDecodeError:

            parser.error("Invalid preview JSON.")

        if not isinstance(preview, dict):

            parser.error("Invalid preview structure.")

        @mcp.tool()
        def submit_confirmed_review() -> dict[str, Any]:

            """Execute an authenticated manager decision."""

            return execute_confirmed_review(preview)

    mcp.run(transport="stdio")


if __name__ == "__main__":

    main()