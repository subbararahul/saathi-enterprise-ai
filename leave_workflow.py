from typing import TypedDict, NotRequired
from uuid import uuid4

from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import interrupt, Command

from leave_actions import prepare_leave_request
from leave_mcp_client import (
    submit_leave_via_mcp as submit_leave_request
)

from session_manager import login_with_session

from session_context import (
    bind_session,
    get_active_user,
    close_session
)

from audit_logger import (
    audit_logger,
    valid_employee_id
)

from audit_context import (
    get_current_trace_id,
    request_trace
)


# Define workflow state
class LeaveState(TypedDict):

    user_id: str
    leave_type: str
    start_date: str
    end_date: str
    request_id: str
    trace_id: str

    preview: NotRequired[dict]
    confirmed: NotRequired[bool]
    result: NotRequired[dict]


# Verify the current workflow identity
def authenticated_user(state):

    user = get_active_user()

    if not isinstance(user, dict):
        return None

    if user.get("employee_id") != state["user_id"]:
        return None

    return user


# Record structured workflow audit events
def record_leave_event(
    state,
    event_type,
    outcome,
    user=None,
    reason=None
):

    subject_id = state["user_id"]

    if not valid_employee_id(subject_id):
        subject_id = None

    return audit_logger.record(
        event_type=event_type,
        outcome=outcome,
        actor_id=(
            user.get("employee_id")
            if user else None
        ),
        actor_role=(
            user.get("role")
            if user else None
        ),
        subject_id=subject_id,
        resource_id=state["request_id"],
        trace_id=state["trace_id"],
        reason=reason
    )


# Prepare the application
def prepare_node(state: LeaveState):

    user = authenticated_user(state)

    if user is None:

        record_leave_event(
            state,
            "LEAVE_PREVIEW",
            "denied",
            reason="session_invalid"
        )

        return {
            "preview": {
                "ok": False,
                "message": "Invalid session or identity mismatch."
            }
        }

    try:

        preview = prepare_leave_request(
            state["user_id"],
            state["leave_type"],
            state["start_date"],
            state["end_date"]
        )

    except Exception:

        preview = {
            "ok": False,
            "message": "Leave preview could not be prepared."
        }

    event_id = record_leave_event(
        state,
        "LEAVE_PREVIEW",
        "success" if preview["ok"] else "failed",
        user=user,
        reason=(
            None
            if preview["ok"]
            else "operation_failed"
        )
    )

    if event_id is None:

        return {
            "preview": {
                "ok": False,
                "message": "Security audit service unavailable."
            }
        }

    return {
        "preview": preview
    }


# Pause the workflow for human confirmation
def confirmation_node(state: LeaveState):

    decision = interrupt(state["preview"])

    # Audit only AFTER the human decision
    user = authenticated_user(state)

    if decision is not True:

        event_id = record_leave_event(
            state,
            "LEAVE_CONFIRMATION",
            "cancelled",
            user=user,
            reason="user_cancelled"
        )

        message = "Application cancelled."

        if event_id is None:

            message += " Audit recording could not be confirmed."

        return {
            "confirmed": False,
            "result": {
                "ok": False,
                "message": message
            }
        }

    # Revalidate session after the human confirmation
    if user is None:

        record_leave_event(
            state,
            "LEAVE_CONFIRMATION",
            "denied",
            reason="session_invalid"
        )

        return {
            "confirmed": False,
            "result": {
                "ok": False,
                "message": "Session expired. Application not submitted."
            }
        }

    event_id = record_leave_event(
        state,
        "LEAVE_CONFIRMATION",
        "success",
        user=user
    )

    if event_id is None:

        return {
            "confirmed": False,
            "result": {
                "ok": False,
                "message": (
                    "Security audit service unavailable. "
                    "Application not submitted."
                )
            }
        }

    return {
        "confirmed": True
    }


# Submit the confirmed application
def submit_node(state: LeaveState):

    user = authenticated_user(state)

    if user is None or state.get("confirmed") is not True:

        record_leave_event(
            state,
            "LEAVE_SUBMIT",
            "denied",
            user=user,
            reason=(
                "session_invalid"
                if user is None
                else "user_cancelled"
            )
        )

        return {
            "result": {
                "ok": False,
                "message": "Application submission denied."
            }
        }

    # Ensure MCP receives the correct request trace
    if get_current_trace_id() != state["trace_id"]:

        record_leave_event(
            state,
            "LEAVE_SUBMIT",
            "failed",
            user=user,
            reason="security_service_unavailable"
        )

        return {
            "result": {
                "ok": False,
                "message": "Request trace unavailable. Application not submitted."
            }
        }

    result = submit_leave_request(
        user_id=state["user_id"],
        preview=state["preview"],
        request_id=state["request_id"],
        confirmed=state["confirmed"]
    )

    return {
        "result": result
    }


# Cancel the application
def cancel_node(state: LeaveState):

    return {
        "result": state.get(
            "result",
            {
                "ok": False,
                "message": "Application cancelled."
            }
        )
    }


# Handle validation failure
def invalid_node(state: LeaveState):

    return {
        "result": state["preview"]
    }


# Construct the LangGraph workflow
workflow = StateGraph(LeaveState)

workflow.add_node("prepare", prepare_node)
workflow.add_node("confirmation", confirmation_node)
workflow.add_node("submit", submit_node)
workflow.add_node("cancel", cancel_node)
workflow.add_node("invalid", invalid_node)

workflow.add_edge(START, "prepare")

workflow.add_conditional_edges(
    "prepare",
    lambda state: (
        "valid" if state["preview"]["ok"] else "invalid"
    ),
    {
        "valid": "confirmation",
        "invalid": "invalid"
    }
)

workflow.add_conditional_edges(
    "confirmation",
    lambda state: (
        "yes" if state["confirmed"] else "no"
    ),
    {
        "yes": "submit",
        "no": "cancel"
    }
)

workflow.add_edge("submit", END)
workflow.add_edge("cancel", END)
workflow.add_edge("invalid", END)


# Store workflow state while paused
leave_graph = workflow.compile(
    checkpointer=InMemorySaver()
)


def _run_leave_workflow(user_id):

    leave_type = input("Leave type (annual/sick): ")

    start_date = input("Start date (YYYY-MM-DD): ")

    end_date = input("End date (YYYY-MM-DD): ")

    config = {
        "configurable": {
            "thread_id": str(uuid4())
        }
    }

    # Start the workflow
    result = leave_graph.invoke(
        {
            "user_id": user_id,
            "leave_type": leave_type,
            "start_date": start_date,
            "end_date": end_date,
            "request_id": str(uuid4()),
            "trace_id": get_current_trace_id()
        },
        config=config
    )

    # Display the paused application
    if result.get("__interrupt__"):

        print("\nWorkflow paused for human confirmation.")

        preview = result["__interrupt__"][0].value

        for key, value in preview.items():

            print(f"{key}: {value}")

        decision = input(
            "\nConfirm application? (yes/no): "
        )

        # Resume the workflow
        result = leave_graph.invoke(
            Command(
                resume=decision.strip().lower() == "yes"
            ),
            config=config
        )

    return result["result"]


def run_leave_workflow(user_id):

    # Reuse main application's current trace
    if get_current_trace_id() is not None:

        return _run_leave_workflow(user_id)

    # Create a trace for standalone workflow execution
    with request_trace():

        return _run_leave_workflow(user_id)


def main():

    session = login_with_session()

    if session is None:
        return

    bind_session(session["token"])

    del session

    try:

        user = get_active_user()

        if user is None:

            print("Invalid session.")
            return

        final_result = run_leave_workflow(
            user["employee_id"]
        )

        print("\nFinal result:", final_result)

    finally:

        close_session()


if __name__ == "__main__":

    main()