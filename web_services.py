import asyncio

from threading import Lock

from agent import agent

from mcp_client import get_leave_balance_mcp

from session_context import get_active_user

from guardrails import check_user_input

from rate_limiter import (
    check_authenticated_request
)

from audit_logger import audit_logger

from audit_context import (
    request_trace,
    record_request_event
)


# Prevent simultaneous local agent execution
_agent_lock = Lock()


AUTH_ERROR = (
    "Authentication required or session expired."
)

AUDIT_ERROR = (
    "Security audit unavailable. "
    "Request not completed."
)


# 1. Standard error response
def failure(message):

    return {
        "ok": False,
        "message": message
    }


# 2. Common security pipeline for web operations
def run_web_request(
    question,
    operation,
    trace_id=None,
    may_write=False
):

    with request_trace(trace_id):

        user = get_active_user()

        # Authentication
        if user is None:

            audit_logger.record(
                event_type="REQUEST_RECEIVED",
                outcome="denied",
                reason="session_invalid"
            )

            return failure(AUTH_ERROR)

        # Record request start
        event_id = record_request_event(
            user,
            "REQUEST_RECEIVED",
            "started"
        )

        if event_id is None:

            return failure(AUDIT_ERROR)

        # Request rate limiter
        try:

            rate = check_authenticated_request()

        except Exception:

            record_request_event(
                user,
                "RATE_LIMIT",
                "failed",
                "security_service_unavailable"
            )

            return failure(
                "Request security service unavailable."
            )

        if not rate.get("ok"):

            if (
                rate.get("reason")
                == "rate_limit_exceeded"
            ):

                record_request_event(
                    user,
                    "RATE_LIMIT",
                    "blocked",
                    "rate_limit_exceeded"
                )

                retry_after = rate.get(
                    "retry_after_seconds",
                    60
                )

                return failure(
                    "Request limit exceeded. "
                    f"Try again in {retry_after} seconds."
                )

            record_request_event(
                user,
                "RATE_LIMIT",
                "failed",
                "security_service_unavailable"
            )

            return failure(
                "Request security service unavailable."
            )

        if record_request_event(
            user,
            "RATE_LIMIT",
            "success"
        ) is None:

            return failure(AUDIT_ERROR)

        # Input guardrails
        security = check_user_input(question)

        if not security.get("ok"):

            record_request_event(
                user,
                "INPUT_GUARDRAIL",
                "blocked",
                "input_blocked"
            )

            return failure(
                "Request blocked by security controls."
            )

        if record_request_event(
            user,
            "INPUT_GUARDRAIL",
            "success"
        ) is None:

            return failure(AUDIT_ERROR)

        # Recheck authorization
        if get_active_user() != user:

            record_request_event(
                user,
                "REQUEST_ERROR",
                "denied",
                "session_invalid"
            )

            return failure(AUTH_ERROR)

        # Execute selected service
        try:

            result = operation(user)

            if not isinstance(result, dict):

                raise ValueError(
                    "Invalid service response."
                )

        except Exception:

            record_request_event(
                user,
                "REQUEST_ERROR",
                "failed",
                "operation_failed"
            )

            # Database write may already have occurred
            if may_write:

                return failure(
                    "The operation outcome could not be confirmed. "
                    "Check your leave requests before retrying."
                )

            return failure(
                "Unable to complete the request."
            )

        # Verify session after execution
        if get_active_user() != user:

            record_request_event(
                user,
                "REQUEST_ERROR",
                "denied",
                "session_invalid"
            )

            return failure(AUTH_ERROR)

        # Record completion before disclosing data
        completed = record_request_event(
            user,
            "REQUEST_COMPLETED",
            "completed"
        )

        if completed is None:

            # Read operations must fail closed
            if not may_write:

                return failure(AUDIT_ERROR)

            # Preserve the result of a possible database write
            result["request_audit_warning"] = (
                "Final request audit could not be recorded. "
                "Check the request status before retrying."
            )

        # Final session validation
        if get_active_user() != user:

            return failure(AUTH_ERROR)

        result["remaining"] = rate.get(
            "remaining"
        )

        return result


# 3. Execute existing AI agent
def ask_question(question):

    def execute(user):

        # Serialize access to the laptop's local AI
        acquired = _agent_lock.acquire(
            timeout=10
        )

        if not acquired:

            return failure(
                "The local AI assistant is busy. "
                "Please try again."
            )

        try:

            # Recheck session after waiting
            if get_active_user() != user:

                return failure(AUTH_ERROR)

            result = agent.invoke({
                "question": question,
                "user_id": user["employee_id"]
            })

            route = result.get("route")
            answer = result.get("answer")

            if route not in ("rag", "hr"):

                raise ValueError(
                    "Invalid agent route."
                )

            if not isinstance(answer, str):

                raise ValueError(
                    "Invalid agent answer."
                )

            return {
                "ok": True,
                "route": route,
                "answer": answer,
                "question": question
            }

        finally:

            _agent_lock.release()

    return run_web_request(
        question,
        execute
    )


# 4. Retrieve actual employee leave balance
def load_leave_balance():

    def execute(user):

        user_id = user["employee_id"]

        result = asyncio.run(
            get_leave_balance_mcp(
                user_id=user_id,
                target_id=user_id
            )
        )

        if not isinstance(result, dict):

            return failure(
                "Invalid leave balance response."
            )

        if result.get("ok") is not True:

            return failure(
                "Unable to retrieve leave balance."
            )

        # Only accept the authenticated user's data
        if result.get("employee_id") != user_id:

            return failure(
                "Leave balance identity mismatch."
            )

        annual = result.get("annual_leave")

        sick = result.get("sick_leave")

        if (
            type(annual) is not int
            or type(sick) is not int
            or annual < 0
            or sick < 0
        ):

            return failure(
                "Invalid leave balance data."
            )

        return {
            "ok": True,
            "annual_leave": annual,
            "sick_leave": sick
        }

    return run_web_request(
        "What is my leave balance?",
        execute
    )