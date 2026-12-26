from contextvars import ContextVar
from contextlib import contextmanager
from uuid import UUID

from audit_logger import (
    audit_logger,
    new_trace_id
)


_current_trace_id = ContextVar(
    "current_trace_id",
    default=None
)


def get_current_trace_id():

    return _current_trace_id.get()


@contextmanager
def request_trace(trace_id=None):

    # Generate a new trace when starting a request
    if trace_id is None:

        trace_id = new_trace_id()

    # Validate an existing server-provided trace
    if not isinstance(trace_id, str):

        raise ValueError("Invalid trace ID.")

    try:

        if str(UUID(trace_id)) != trace_id:

            raise ValueError("Invalid trace ID.")

    except ValueError:

        raise ValueError("Invalid trace ID.") from None

    token = _current_trace_id.set(trace_id)

    try:

        yield trace_id

    finally:

        _current_trace_id.reset(token)


def record_request_event(
    user,
    event_type,
    outcome,
    reason=None
):

    if not isinstance(user, dict):

        return None

    return audit_logger.record(
        event_type=event_type,
        outcome=outcome,
        actor_id=user.get("employee_id"),
        actor_role=user.get("role"),
        trace_id=get_current_trace_id(),
        reason=reason
    )