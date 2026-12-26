import os

from session_context import get_active_session_token
from session_manager import validate_session

from audit_context import get_current_trace_id

from audit_logger import (
    audit_logger,
    new_trace_id,
    valid_uuid,
    valid_employee_id
)


SESSION_ENV = "SAATHI_SESSION_TOKEN"

TRACE_ENV = "SAATHI_TRACE_ID"


# Fallback trace for standalone MCP server processes
_fallback_trace_id = new_trace_id()


def get_mcp_environment(user_id):

    # Retrieve the authenticated session token
    token = get_active_session_token(user_id)

    # Retrieve the current request trace
    trace_id = get_current_trace_id()

    if not valid_uuid(trace_id):

        trace_id = new_trace_id()

    return {
        SESSION_ENV: token,
        TRACE_ENV: trace_id
    }


def validate_mcp_identity():

    token = os.environ.get(SESSION_ENV)

    return validate_session(token)


def get_mcp_trace_id():

    trace_id = os.environ.get(TRACE_ENV)

    if valid_uuid(trace_id):

        return trace_id

    return _fallback_trace_id


def record_mcp_event(
    event_type,
    outcome,
    *,
    user=None,
    subject_id=None,
    resource_id=None,
    reason=None
):

    actor_id = None
    actor_role = None

    # Only use authenticated identity information
    if user is not None:

        if not isinstance(user, dict):
            return None

        actor_id = user.get("employee_id")
        actor_role = user.get("role")

        if not valid_employee_id(actor_id):
            return None

        if actor_role not in ("employee", "manager", "hr"):
            return None

    # Successful MCP operations require authenticated identity
    elif outcome in ("started", "success", "completed"):

        return None

    # Reject malformed identifiers without logging their raw values
    if not valid_employee_id(subject_id):

        subject_id = None

    if not valid_uuid(resource_id):

        resource_id = None

    return audit_logger.record(
        event_type=event_type,
        outcome=outcome,
        actor_id=actor_id,
        actor_role=actor_role,
        subject_id=subject_id,
        resource_id=resource_id,
        reason=reason,
        trace_id=get_mcp_trace_id()
    )