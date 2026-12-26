
import argparse

from typing import Any
from mcp.server import MCPServer

from hr_tools import get_leave_balance
from mcp_security import (
    validate_mcp_identity,
    record_mcp_event
)


mcp = MCPServer("Saathi Secure HR Server")


@mcp.tool()
def check_leave_balance(target_id: str | None = None) -> dict[str, Any]:

    user = validate_mcp_identity()

    if user is None:

        record_mcp_event(
            event_type="HR_BALANCE",
            outcome="denied",
            subject_id=target_id,
            reason="session_invalid"
        )

        return {
            "ok": False,
            "error": "Invalid or expired session."
        }

    actor_id = user["employee_id"]

    subject_id = target_id or actor_id

    try:

        result = get_leave_balance(
            user_id=actor_id,
            target_id=target_id
        )

    except Exception:

        record_mcp_event(
            event_type="HR_BALANCE",
            outcome="failed",
            user=user,
            subject_id=subject_id,
            reason="operation_failed"
        )

        return {
            "ok": False,
            "error": "Unable to retrieve leave balance."
        }

    if result.get("ok") is True:

        outcome = "success"
        reason = None

        subject_id = result.get(
            "employee_id",
            subject_id
        )

    elif result.get("error") == "Access denied.":

        outcome = "denied"
        reason = "access_denied"

    else:

        outcome = "failed"
        reason = "operation_failed"

    event_id = record_mcp_event(
        event_type="HR_BALANCE",
        outcome=outcome,
        user=user,
        subject_id=subject_id,
        reason=reason
    )

    if event_id is None:

        return {
            "ok": False,
            "error": "Security audit service unavailable."
        }

    return result


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.parse_args()

    mcp.run(transport="stdio")
