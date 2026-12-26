from dataclasses import dataclass
from threading import Lock
from time import monotonic
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from review_workflow import workflow

from session_context import get_active_user

from audit_logger import valid_employee_id

from audit_context import get_current_trace_id

from web_manager import (
    is_manager,
    deny_manager_operation
)

from web_requests import (
    valid_request_id,
    validate_leave_record
)

from web_leave import (
    session_fingerprint,
    valid_ticket,
    owns_workflow
)

from web_services import (
    run_web_request,
    failure,
    AUTH_ERROR
)


CONFIRMATION_TTL = 300

MAX_PENDING_REVIEWS = 100


@dataclass
class PendingReview:

    user: dict
    session_fingerprint: str
    trace_id: str
    request_id: str
    decision: str
    balance_after: int
    graph: object
    config: dict
    expires_at: float


_pending_reviews = {}

_review_lock = Lock()


# 1. Remove expired manager review workflows
def purge_expired_reviews():

    now = monotonic()

    expired = [
        ticket
        for ticket, entry in _pending_reviews.items()
        if entry.expires_at <= now
    ]

    for ticket in expired:

        del _pending_reviews[ticket]


# 2. Validate the manager review preview
def valid_review_preview(
    preview,
    user,
    request_id,
    decision
):

    if not isinstance(preview, dict):

        return False

    if preview.get("ok") is not True:

        return False

    if preview.get("reviewer_id") != user["employee_id"]:

        return False

    if preview.get("request_id") != request_id:

        return False

    if preview.get("decision") != decision:

        return False

    if preview.get("current_status") != "pending":

        return False

    employee_id = preview.get("employee_id")

    if not valid_employee_id(employee_id):

        return False

    # Managers cannot approve their own leave
    if employee_id == user["employee_id"]:

        return False

    employee_name = preview.get("employee_name")

    if (
        not isinstance(employee_name, str)
        or not employee_name.strip()
        or len(employee_name) > 150
    ):

        return False

    # Reuse existing leave record validation
    record = {
        "request_id": request_id,
        "leave_type": preview.get("leave_type"),
        "start_date": preview.get("start_date"),
        "end_date": preview.get("end_date"),
        "days": preview.get("requested_days"),
        "status": preview.get("current_status")
    }

    if not validate_leave_record(record):

        return False

    before = preview.get("balance_before")

    after = preview.get("balance_after")

    if (
        type(before) is not int
        or type(after) is not int
        or before < 0
        or after < 0
    ):

        return False

    # Validate expected financial-like balance arithmetic
    if decision == "approve":

        if after != before - preview["requested_days"]:

            return False

    elif decision == "reject":

        if after != before:

            return False

    else:

        return False

    return True


# 3. Begin manager review workflow
def begin_review(request_id, decision):

    pending_entry = None

    ticket = str(uuid4())

    def execute(user):

        nonlocal pending_entry

        if not is_manager(user):

            return deny_manager_operation(
                user,
                "LEAVE_REVIEW_PREVIEW",
                "Access denied. Manager role required."
            )

        if (
            not valid_request_id(request_id)
            or decision not in ("approve", "reject")
        ):

            return deny_manager_operation(
                user,
                "LEAVE_REVIEW_PREVIEW",
                "Invalid request or review decision."
            )

        fingerprint = session_fingerprint(user)

        if fingerprint is None:

            return failure(AUTH_ERROR)

        trace_id = get_current_trace_id()

        # Create an independent manager workflow checkpoint
        graph = workflow.compile(
            checkpointer=InMemorySaver()
        )

        config = {
            "configurable": {
                "thread_id": str(uuid4())
            }
        }

        state = {
            "user_id": user["employee_id"],
            "request_id": request_id,
            "decision": decision,
            "trace_id": trace_id
        }

        result = graph.invoke(
            state,
            config=config
        )

        # Invalid or unauthorized request
        if not result.get("__interrupt__"):

            final_result = result.get("result")

            if isinstance(final_result, dict):

                if final_result.get("ok") is False:

                    return final_result

            return failure(
                "Manager review could not be prepared."
            )

        # Retrieve preview from LangGraph interrupt
        preview = result["__interrupt__"][0].value

        if not valid_review_preview(
            preview,
            user,
            request_id,
            decision
        ):

            return failure(
                "Invalid manager review preview."
            )

        # Retain trusted state on the server
        pending_entry = PendingReview(
            user=dict(user),
            session_fingerprint=fingerprint,
            trace_id=trace_id,
            request_id=request_id,
            decision=decision,
            balance_after=preview["balance_after"],
            graph=graph,
            config=config,
            expires_at=monotonic() + CONFIRMATION_TTL
        )

        return {
            "ok": True,
            "stage": "preview",
            "ticket": ticket,
            "preview": dict(preview)
        }

    result = run_web_request(
        "Prepare manager leave review",
        execute
    )

    # Do not store a ticket after a security failure
    if result.get("ok") is not True:

        return result

    if pending_entry is None:

        return failure(
            "Manager review could not be prepared."
        )

    user = get_active_user()

    fingerprint = session_fingerprint(user)

    if not is_manager(user):

        return failure(AUTH_ERROR)

    if not owns_workflow(
        pending_entry,
        user,
        fingerprint
    ):

        return failure(AUTH_ERROR)

    with _review_lock:

        purge_expired_reviews()

        if len(_pending_reviews) >= MAX_PENDING_REVIEWS:

            return failure(
                "Too many pending reviews. "
                "Please try again later."
            )

        _pending_reviews[ticket] = pending_entry

    return result


# 4. Resume a confirmed manager review
def finish_review(ticket, action):

    original_entry = None

    user = get_active_user()

    fingerprint = session_fingerprint(user)

    # Read the original trace from server-side state
    if (
        is_manager(user)
        and valid_ticket(ticket)
        and action in ("confirm", "cancel")
    ):

        with _review_lock:

            purge_expired_reviews()

            candidate = _pending_reviews.get(ticket)

            if owns_workflow(
                candidate,
                user,
                fingerprint
            ):

                original_entry = candidate

    trace_id = (
        original_entry.trace_id
        if original_entry is not None
        else None
    )

    def execute(current_user):

        if not is_manager(current_user):

            return deny_manager_operation(
                current_user,
                "LEAVE_REVIEW_CONFIRMATION",
                "Access denied. Manager role required."
            )

        current_fingerprint = session_fingerprint(
            current_user
        )

        if current_fingerprint is None:

            return failure(AUTH_ERROR)

        # Consume the ticket atomically
        with _review_lock:

            purge_expired_reviews()

            entry = (
                _pending_reviews.get(ticket)
                if valid_ticket(ticket)
                else None
            )

            allowed = (
                original_entry is not None
                and entry is original_entry
                and action in ("confirm", "cancel")
                and owns_workflow(
                    entry,
                    current_user,
                    current_fingerprint
                )
            )

            if allowed:

                del _pending_reviews[ticket]

        if not allowed:

            return deny_manager_operation(
                current_user,
                "LEAVE_REVIEW_CONFIRMATION",
                "Review confirmation is invalid, "
                "expired, or already used."
            )

        # Resume the original LangGraph workflow
        result = entry.graph.invoke(
            Command(
                resume=(action == "confirm")
            ),
            config=entry.config
        )

        final_result = result.get("result")

        if not isinstance(final_result, dict):

            raise ValueError(
                "Invalid manager review result."
            )

        # Validate successful write response
        if final_result.get("ok") is True:

            expected_status = (
                "approved"
                if entry.decision == "approve"
                else "rejected"
            )

            if (
                action != "confirm"
                or final_result.get("request_id")
                != entry.request_id
                or final_result.get("status")
                != expected_status
                or type(
                    final_result.get("remaining_balance")
                ) is not int
                or final_result.get("remaining_balance")
                != entry.balance_after
            ):

                return failure(
                    "Manager decision outcome could not be "
                    "confirmed. Check request status before retrying."
                )

        return {
            **final_result,
            "stage": "finished"
        }

    return run_web_request(
        "Resolve manager leave review",
        execute,
        trace_id=trace_id,
        may_write=(action == "confirm")
    )