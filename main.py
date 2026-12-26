import argparse
import re

from session_manager import login_with_session

from session_context import (
    bind_session,
    get_active_user,
    close_session
)

from agent import agent

from leave_workflow import run_leave_workflow
from review_workflow import run_review_workflow

from review_mcp_client import get_leave_requests_via_mcp

from guardrails import check_user_input
from rate_limiter import check_authenticated_request

from audit_logger import audit_logger, new_trace_id

from audit_context import (
    request_trace,
    record_request_event
)

from audit_viewer import (
    can_view_audit,
    display_audit_report
)


LEAVE_COMMANDS = {
    "/leave",
    "apply leave",
    "apply for leave",
    "i want to apply for leave"
}


REQUEST_COMMANDS = {
    "/requests",
    "show my leave requests",
    "show my leave applications",
    "my leave requests",
    "my leave applications",
    "check my leave status",
    "show my leave status"
}


REVIEW_COMMANDS = {
    "/review",
    "review leave",
    "manager review",
    "approve leave",
    "reject leave"
}


# Display leave request records
def display_leave_requests(user_id, target_id=None):

    print("\nRoute: Leave Request Tracking via MCP")

    result = get_leave_requests_via_mcp(
        user_id=user_id,
        target_id=target_id
    )

    if not result.get("ok"):

        print(
            "Saathi:",
            result.get(
                "error",
                "Unable to retrieve leave requests."
            )
        )

        return

    print(f"\nEmployee: {result['employee_name']}")

    print(
        f"Total leave requests: "
        f"{result['total_requests']}"
    )

    for request in result["requests"]:

        print("\n" + "-" * 45)

        print(
            f"Request ID: {request['request_id']}"
        )

        print(
            f"Leave type: {request['leave_type']}"
        )

        print(
            f"Start date: {request['start_date']}"
        )

        print(
            f"End date: {request['end_date']}"
        )

        print(
            f"Requested days: {request['days']}"
        )

        print(
            f"Status: {request['status']}"
        )


# Display leave application or review result
def display_workflow_result(result):

    if not isinstance(result, dict):

        print("Saathi: No workflow result available.")

        return

    message = result.get(
        "message",
        result.get(
            "error",
            "Operation completed."
        )
    )

    print("\nSaathi:", message)

    if result.get("request_id"):

        print(
            f"Request ID: {result['request_id']}"
        )

    if result.get("status"):

        print(
            f"Status: {result['status']}"
        )

    if "remaining_balance" in result:

        print(
            f"Remaining balance: "
            f"{result['remaining_balance']}"
        )


# Identify employee ID from request commands
def extract_request_target(question):

    patterns = [
        r"/requests\s+(emp\d+)",
        r"show\s+(emp\d+)\s+leave requests",
        r"show leave requests for\s+(emp\d+)"
    ]

    for pattern in patterns:

        match = re.fullmatch(
            pattern,
            question,
            flags=re.IGNORECASE
        )

        if match:

            return match.group(1).upper()

    return None


# Display role-based application menu
def display_menu(user):

    print("\n" + "=" * 45)

    print("Welcome to Saathi Enterprise AI")
    print("NovaTech Solutions")
    print("Session-authenticated prototype")

    print(f"Current user: {user['employee_id']}")
    print(f"Employee: {user['name']}")
    print(f"Role: {user['role']}")

    print("=" * 45)

    print("\nAvailable services:")

    print("1. Ask company policy questions")
    print("2. Check leave balances")
    print("3. Apply for leave: /leave")
    print("4. My leave applications: /requests")

    # Manager and HR services
    if user["role"] in ("manager", "hr"):

        print("5. Employee requests: /requests EMP001")

    # Manager-only services
    if user["role"] == "manager":

        print("6. Manager review: /review")

    # Authorized auditor services
    if can_view_audit(user):

        print("Security audit summary: /audit")

        print(
            "Security incidents: /audit incidents"
        )

        print(
            "Employee activity: /audit actor EMP001"
        )

        print(
            "Trace investigation: /audit trace UUID"
        )

    print("Type 'logout' or 'exit' to quit.")


# Dispatch requests to the appropriate service
def dispatch_request(question, user):

    current_user = user["employee_id"]

    current_role = user["role"]

    normalized = " ".join(
        question.lower().rstrip(".!?").split()
    )

    # Security audit reporting
    if (
        normalized == "/audit"
        or normalized.startswith("/audit ")
    ):

        print("Route: Security Audit Viewer")

        display_audit_report(question)

        return

    # Leave application workflow
    if normalized in LEAVE_COMMANDS:

        print("Route: Leave Application Workflow")

        result = run_leave_workflow(
            current_user
        )

        display_workflow_result(result)

        return

    # Own leave requests
    if normalized in REQUEST_COMMANDS:

        display_leave_requests(
            current_user
        )

        return

    # Another employee's leave requests
    target_id = extract_request_target(
        normalized
    )

    if target_id:

        display_leave_requests(
            current_user,
            target_id
        )

        return

    # Manager review workflow
    if normalized in REVIEW_COMMANDS:

        if current_role != "manager":

            print(
                "Saathi: Access denied. "
                "Manager role required."
            )

            record_request_event(
                user,
                "LEAVE_REVIEW",
                "denied",
                "access_denied"
            )

            return

        print("Route: Manager Review Workflow")

        result = run_review_workflow(
            current_user
        )

        display_workflow_result(result)

        return

    # Existing RAG and HR agent
    result = agent.invoke({
        "question": question,
        "user_id": current_user
    })

    print("Route:", result["route"])

    print("Saathi:", result["answer"])


# Main application
def main():

    parser = argparse.ArgumentParser(
        description="Saathi Enterprise AI"
    )

    parser.parse_args()

    # Authenticate user
    session = login_with_session()

    if not session:

        return

    # Bind authenticated session
    bind_session(session["token"])

    del session

    user = get_active_user()

    if user is None:

        close_session()

        print(
            "Saathi: Session validation failed."
        )

        return

    # Retain verified identity for lifecycle auditing
    session_user = user

    session_trace_id = new_trace_id()

    try:

        # Record actual application session start
        event_id = audit_logger.record(
            event_type="SESSION_STARTED",
            outcome="success",
            actor_id=session_user["employee_id"],
            actor_role=session_user["role"],
            trace_id=session_trace_id
        )

        if event_id is None:

            print(
                "Saathi: Security audit service unavailable."
            )

            return

        display_menu(user)

        while True:

            try:

                question = input(
                    "\nYou: "
                ).strip()

            except (KeyboardInterrupt, EOFError):

                print("\nClosing Saathi.")

                break

            normalized = question.lower()

            # Logout is always available
            if normalized in (
                "exit",
                "logout"
            ):

                break

            # Validate session on each request
            user = get_active_user()

            if user is None:

                audit_logger.record(
                    event_type="SESSION_EXPIRED",
                    outcome="denied",
                    actor_id=session_user["employee_id"],
                    actor_role=session_user["role"],
                    trace_id=session_trace_id,
                    reason="session_invalid"
                )

                print(
                    "Saathi: Your session is no longer valid."
                )

                break

            if not question:

                continue

            # Create separate trace for each request
            with request_trace():

                event_id = record_request_event(
                    user,
                    "REQUEST_RECEIVED",
                    "started"
                )

                if event_id is None:

                    print(
                        "Saathi: Request unavailable "
                        "due to audit service failure."
                    )

                    break

                # Rate limiting
                rate_result = (
                    check_authenticated_request()
                )

                if not rate_result["ok"]:

                    if (
                        rate_result["reason"]
                        == "rate_limit_exceeded"
                    ):

                        record_request_event(
                            user,
                            "RATE_LIMIT",
                            "blocked",
                            "rate_limit_exceeded"
                        )

                        retry_after = (
                            rate_result[
                                "retry_after_seconds"
                            ]
                        )

                        print(
                            "\nRoute: Rate limiter"
                        )

                        print(
                            "Saathi: Request limit exceeded. "
                            f"Please try again in "
                            f"{retry_after} seconds."
                        )

                        continue

                    record_request_event(
                        user,
                        "RATE_LIMIT",
                        "failed",
                        "security_service_unavailable"
                    )

                    print(
                        "Saathi: Request temporarily "
                        "unavailable due to security controls."
                    )

                    if (
                        rate_result["reason"]
                        == "unauthenticated"
                    ):

                        break

                    continue

                # Record successful rate limit check
                if record_request_event(
                    user,
                    "RATE_LIMIT",
                    "success"
                ) is None:

                    print(
                        "Saathi: Audit service unavailable."
                    )

                    break

                print(
                    f"Request allowance remaining: "
                    f"{rate_result['remaining']}"
                )

                # Input guardrails
                guardrail_result = (
                    check_user_input(question)
                )

                if not guardrail_result["ok"]:

                    record_request_event(
                        user,
                        "INPUT_GUARDRAIL",
                        "blocked",
                        "input_blocked"
                    )

                    print(
                        "Route: Input guardrail"
                    )

                    print(
                        "Saathi:",
                        guardrail_result.get(
                            "message",
                            "Request blocked by security controls."
                        )
                    )

                    continue

                # Record successful input validation
                if record_request_event(
                    user,
                    "INPUT_GUARDRAIL",
                    "success"
                ) is None:

                    print(
                        "Saathi: Audit service unavailable."
                    )

                    break

                # Dispatch the authorized request
                try:

                    dispatch_request(
                        question,
                        user
                    )

                except (
                    KeyboardInterrupt,
                    EOFError
                ):

                    record_request_event(
                        user,
                        "REQUEST_ERROR",
                        "cancelled",
                        "user_cancelled"
                    )

                    print(
                        "\nSaathi: Request interrupted."
                    )

                    break

                except Exception:

                    record_request_event(
                        user,
                        "REQUEST_ERROR",
                        "failed",
                        "operation_failed"
                    )

                    print(
                        "Saathi: The request could not be completed. "
                        "Check its status before retrying any action."
                    )

                    continue

                # Dispatcher returned normally
                completed_event = record_request_event(
                    user,
                    "REQUEST_COMPLETED",
                    "completed"
                )

                if completed_event is None:

                    print(
                        "Saathi: Audit recording failed. "
                        "An operation may already have completed. "
                        "Check its status before retrying."
                    )

                    break

    finally:

        # Revoke session on logout
        revoked = close_session()

        audit_logger.record(
            event_type="LOGOUT",
            outcome=(
                "success"
                if revoked
                else "failed"
            ),
            actor_id=session_user["employee_id"],
            actor_role=session_user["role"],
            trace_id=session_trace_id,
            reason=(
                None
                if revoked
                else "security_service_unavailable"
            )
        )

        if revoked:

            print(
                "Saathi: Logged out. "
                "Session revoked successfully."
            )

        else:

            print(
                "Saathi: Session revocation could not be confirmed."
            )


if __name__ == "__main__":

    main()