import hashlib
import hmac

from dataclasses import dataclass
from datetime import date
from threading import Lock
from time import monotonic
from uuid import uuid4, UUID

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from leave_workflow import workflow

from session_context import (
    get_active_user,
    get_active_session_token
)

from audit_context import (
    get_current_trace_id,
    record_request_event
)

from web_services import (
    run_web_request,
    failure,
    AUTH_ERROR,
    AUDIT_ERROR
)


# Confirmation remains available for five minutes
CONFIRMATION_TTL = 300

# Limit the number of pending workflows
MAX_PENDING_WORKFLOWS = 100


@dataclass
class PendingLeave:

    user: dict
    session_fingerprint: str
    trace_id: str
    request_id: str
    graph: object
    config: dict
    expires_at: float


_pending = {}

_pending_lock = Lock()


# 1. Generate a fingerprint of the authenticated session
def session_fingerprint(user):

    if not isinstance(user, dict):

        return None

    try:

        token = get_active_session_token(
            user["employee_id"]
        )

        return hashlib.sha256(
            token.encode("utf-8")
        ).hexdigest()

    except (PermissionError, KeyError, AttributeError):

        return None


# 2. Validate opaque confirmation tickets
def valid_ticket(ticket):

    if not isinstance(ticket, str):

        return False

    if len(ticket) != 36:

        return False

    try:

        return str(UUID(ticket)) == ticket

    except ValueError:

        return False


# 3. Remove expired workflows
# Called only while the pending lock is held
def purge_expired():

    now = monotonic()

    expired = [
        ticket
        for ticket, entry in _pending.items()
        if entry.expires_at <= now
    ]

    for ticket in expired:

        del _pending[ticket]


# 4. Verify workflow ownership
def owns_workflow(entry, user, fingerprint):

    if entry is None:

        return False

    if fingerprint is None:

        return False

    return (
        entry.user == user
        and hmac.compare_digest(
            entry.session_fingerprint,
            fingerprint
        )
    )


# 5. Validate browser form values
def valid_leave_input(
    leave_type,
    start_date,
    end_date
):

    if leave_type not in ("annual", "sick"):

        return False

    if not isinstance(start_date, str):

        return False

    if not isinstance(end_date, str):

        return False

    try:

        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)

        if start.isoformat() != start_date:

            return False

        if end.isoformat() != end_date:

            return False

        if end < start:

            return False

    except ValueError:

        return False

    return True


# 6. Prepare and pause a new leave application
def begin_leave(
    leave_type,
    start_date,
    end_date
):

    pending_entry = None

    ticket = str(uuid4())

    def execute(user):

        nonlocal pending_entry

        if not valid_leave_input(
            leave_type,
            start_date,
            end_date
        ):

            return failure(
                "Please enter a valid leave type and date range."
            )

        fingerprint = session_fingerprint(user)

        if fingerprint is None:

            return failure(AUTH_ERROR)

        trace_id = get_current_trace_id()

        request_id = str(uuid4())

        # Separate graph checkpoint for this application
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
            "leave_type": leave_type,
            "start_date": start_date,
            "end_date": end_date,
            "request_id": request_id,
            "trace_id": trace_id
        }

        result = graph.invoke(
            state,
            config=config
        )

        # Invalid application: workflow finished
        if not result.get("__interrupt__"):

            final_result = result.get("result")

            if isinstance(final_result, dict):

                if final_result.get("ok") is False:

                    return final_result

            return failure(
                "Leave preview could not be prepared."
            )

        # Retrieve LangGraph interrupt preview
        preview = result["__interrupt__"][0].value

        if not isinstance(preview, dict):

            return failure(
                "Invalid leave preview."
            )

        if (
            preview.get("ok") is not True
            or preview.get("employee_id") != user["employee_id"]
        ):

            return failure(
                "Invalid leave preview."
            )

        # Retain server-side state, not browser-controlled state
        pending_entry = PendingLeave(
            user=dict(user),
            session_fingerprint=fingerprint,
            trace_id=trace_id,
            request_id=request_id,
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
        "Prepare leave application",
        execute
    )

    # Do not retain a ticket if the security pipeline failed
    if result.get("ok") is not True:

        return result

    if pending_entry is None:

        return failure(
            "Leave preview could not be prepared."
        )

    # Revalidate the current session
    user = get_active_user()

    fingerprint = session_fingerprint(user)

    if not owns_workflow(
        pending_entry,
        user,
        fingerprint
    ):

        return failure(AUTH_ERROR)

    with _pending_lock:

        purge_expired()

        if len(_pending) >= MAX_PENDING_WORKFLOWS:

            return failure(
                "Too many pending applications. "
                "Please try again later."
            )

        _pending[ticket] = pending_entry

    return result


# 7. Confirm or cancel an existing workflow
def finish_leave(ticket, action):

    original_entry = None

    user = get_active_user()

    fingerprint = session_fingerprint(user)

    # Obtain original trace only from trusted server state
    if valid_ticket(ticket) and action in ("confirm", "cancel"):

        with _pending_lock:

            purge_expired()

            candidate = _pending.get(ticket)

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

        current_fingerprint = session_fingerprint(
            current_user
        )

        if current_fingerprint is None:

            return failure(AUTH_ERROR)

        # Remove the ticket atomically before resuming
        with _pending_lock:

            purge_expired()

            entry = (
                _pending.get(ticket)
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

                del _pending[ticket]

        if not allowed:

            event_id = record_request_event(
                current_user,
                "LEAVE_CONFIRMATION",
                "denied",
                "access_denied"
            )

            if event_id is None:

                return failure(AUDIT_ERROR)

            return failure(
                "Confirmation is invalid, expired, "
                "or already used."
            )

        # Resume the same LangGraph checkpoint
        result = entry.graph.invoke(
            Command(
                resume=(action == "confirm")
            ),
            config=entry.config
        )

        final_result = result.get("result")

        if not isinstance(final_result, dict):

            raise ValueError(
                "Invalid workflow result."
            )

        return {
            **final_result,
            "stage": "finished"
        }

    return run_web_request(
        "Resolve leave application",
        execute,
        trace_id=trace_id,
        may_write=(action == "confirm")
    )