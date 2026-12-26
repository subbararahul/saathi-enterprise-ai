from typing import TypedDict, NotRequired
from uuid import uuid4

import json

from langgraph.graph import StateGraph, START, END

from langgraph.checkpoint.memory import InMemorySaver

from langgraph.types import interrupt, Command

from review_mcp_client import (
    prepare_review_via_mcp,
    submit_review_via_mcp
)

from session_manager import login_with_session

from session_context import (
    bind_session,
    get_active_user,
    close_session
)

from audit_logger import (
    audit_logger,
    valid_employee_id,
    valid_uuid
)

from audit_context import (
    get_current_trace_id,
    request_trace
)


# 1. Define workflow state
class ReviewState(TypedDict):

    user_id: str
    request_id: str
    decision: str
    trace_id: str

    preview: NotRequired[dict]
    confirmed: NotRequired[bool]
    result: NotRequired[dict]


# 2. Validate authenticated manager
def authenticated_manager(state):

    user = get_active_user()

    if user is None:
        return None

    if user["employee_id"] != state["user_id"]:
        return None

    if user["role"] != "manager":
        return None

    return user


# 3. Record workflow audit event
def record_review_event(
    state,
    outcome,
    user=None,
    reason=None
):

    preview = state.get("preview", {})

    subject_id = preview.get("employee_id")

    if not valid_employee_id(subject_id):

        subject_id = None

    resource_id = state.get("request_id")

    if not valid_uuid(resource_id):

        resource_id = None

    return audit_logger.record(
        event_type="LEAVE_REVIEW_CONFIRMATION",
        outcome=outcome,
        actor_id=(
            user["employee_id"]
            if user else None
        ),
        actor_role=(
            user["role"]
            if user else None
        ),
        subject_id=subject_id,
        resource_id=resource_id,
        reason=reason,
        trace_id=state["trace_id"]
    )


# 4. Prepare manager review via MCP
def prepare_node(state: ReviewState):

    if (
        get_current_trace_id()
        != state["trace_id"]
    ):

        return {
            "preview": {
                "ok": False,
                "message": "Request trace unavailable."
            }
        }

    preview = prepare_review_via_mcp(
        user_id=state["user_id"],
        request_id=state["request_id"],
        decision=state["decision"]
    )

    return {
        "preview": preview
    }


# 5. Validate preview
def validate_preview(state: ReviewState):

    if state["preview"].get("ok") is True:

        return "confirmation"

    return "invalid"


# 6. Pause for human confirmation
def confirmation_node(state: ReviewState):

    decision = interrupt(state["preview"])

    # Execution resumes here after the human responds.

    user = authenticated_manager(state)

    if decision is not True:

        event_id = record_review_event(
            state=state,
            outcome="cancelled",
            user=user,
            reason="user_cancelled"
        )

        message = "Manager review cancelled."

        if not event_id:

            message += (
                " Warning: Cancellation audit unavailable."
            )

        return {
            "confirmed": False,
            "result": {
                "ok": False,
                "message": message
            }
        }

    # Revalidate the manager after workflow interruption
    if user is None:

        record_review_event(
            state=state,
            outcome="denied",
            reason="session_invalid"
        )

        return {
            "confirmed": False,
            "result": {
                "ok": False,
                "message": (
                    "Session or manager authorization invalid."
                )
            }
        }

    # Record the confirmation before execution
    event_id = record_review_event(
        state=state,
        outcome="success",
        user=user
    )

    if not event_id:

        return {
            "confirmed": False,
            "result": {
                "ok": False,
                "message": (
                    "Security audit unavailable. "
                    "Manager decision not submitted."
                )
            }
        }

    return {
        "confirmed": True
    }


# 7. Route the confirmation
def check_confirmation(state: ReviewState):

    if state.get("confirmed") is True:

        return "submit"

    return "cancel"


# 8. Execute confirmed manager decision
def submit_node(state: ReviewState):

    user = authenticated_manager(state)

    if (
        user is None
        or state.get("confirmed") is not True
    ):

        return {
            "result": {
                "ok": False,
                "message": (
                    "Invalid session or confirmation."
                )
            }
        }

    if (
        get_current_trace_id()
        != state["trace_id"]
    ):

        return {
            "result": {
                "ok": False,
                "message": (
                    "Request trace unavailable. "
                    "Manager decision not submitted."
                )
            }
        }

    result = submit_review_via_mcp(
        user_id=user["employee_id"],
        preview=state["preview"],
        confirmed=True
    )

    return {
        "result": result
    }


# 9. Cancel manager review
def cancel_node(state: ReviewState):

    return {
        "result": state.get(
            "result",
            {
                "ok": False,
                "message": "Manager review cancelled."
            }
        )
    }


# 10. Handle invalid requests
def invalid_node(state: ReviewState):

    return {
        "result": state["preview"]
    }


# 11. Construct workflow graph
workflow = StateGraph(ReviewState)

workflow.add_node("prepare", prepare_node)

workflow.add_node(
    "confirmation",
    confirmation_node
)

workflow.add_node("submit", submit_node)

workflow.add_node("cancel", cancel_node)

workflow.add_node("invalid", invalid_node)


# 12. Connect workflow nodes
workflow.add_edge(START, "prepare")

workflow.add_conditional_edges(
    "prepare",
    validate_preview,
    {
        "confirmation": "confirmation",
        "invalid": "invalid"
    }
)

workflow.add_conditional_edges(
    "confirmation",
    check_confirmation,
    {
        "submit": "submit",
        "cancel": "cancel"
    }
)

workflow.add_edge("submit", END)
workflow.add_edge("cancel", END)
workflow.add_edge("invalid", END)


# 13. Compile workflow with checkpointing
review_graph = workflow.compile(
    checkpointer=InMemorySaver()
)


# 14. Execute workflow
def _run_review_workflow(user_id):

    request_id = input(
        "Request ID: "
    ).strip()

    decision = input(
        "Decision (approve/reject): "
    ).strip().lower()

    config = {
        "configurable": {
            "thread_id": str(uuid4())
        }
    }

    result = review_graph.invoke(
        {
            "user_id": user_id,
            "request_id": request_id,
            "decision": decision,
            "trace_id": get_current_trace_id()
        },
        config=config
    )

    if result.get("__interrupt__"):

        preview = result["__interrupt__"][0].value

        print(
            "\nManager workflow paused for confirmation."
        )

        print(json.dumps(preview, indent=4))

        confirmation = input(
            "\nConfirm decision? (yes/no): "
        ).strip().lower()

        result = review_graph.invoke(
            Command(
                resume=(confirmation == "yes")
            ),
            config=config
        )

    return result["result"]


# 15. Maintain trace context throughout workflow
def run_review_workflow(user_id):

    if get_current_trace_id() is not None:

        return _run_review_workflow(user_id)

    with request_trace():

        return _run_review_workflow(user_id)


# 16. Authenticated independent testing
def main():

    session = login_with_session()

    if session is None:
        return

    user = bind_session(session["token"])

    del session

    try:

        if user is None:
            return

        if user["role"] != "manager":

            print("Access denied. Manager role required.")

            return

        result = run_review_workflow(
            user["employee_id"]
        )

        print("\nFinal result:")

        print(json.dumps(result, indent=4))

    finally:

        close_session()


if __name__ == "__main__":

    main()