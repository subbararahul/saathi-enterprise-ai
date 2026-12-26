import sqlite3

from contextvars import ContextVar
from contextlib import contextmanager

from session_manager import (
    validate_session,
    revoke_session
)


# Session token isolated by execution context
_active_token = ContextVar(
    "active_session_token",
    default=None
)


# 1. Bind an authenticated session
def bind_session(token):

    # Prevent accidental reuse of an older session
    _active_token.set(None)

    user = validate_session(token)

    if user is None:

        return None

    _active_token.set(token)

    return user


# 2. Retrieve current authenticated identity
def get_active_user():

    token = _active_token.get()

    return validate_session(token)


# 3. Retrieve token for authenticated MCP calls
def get_active_session_token(user_id):

    token = _active_token.get()

    user = validate_session(token)

    if user is None:

        raise PermissionError(
            "Session expired or invalid."
        )

    if user["employee_id"] != user_id:

        raise PermissionError(
            "Session identity mismatch."
        )

    return token


# 4. Clear the current execution context
# without revoking the actual database session
def clear_session_context():

    _active_token.set(None)


# 5. Temporarily bind a session to one request
@contextmanager
def session_scope(token):

    # Save previous context and begin with no identity
    previous_context = _active_token.set(None)

    try:

        user = bind_session(token)

        yield user

    finally:

        # Restore the previous execution context
        # even when an exception occurs
        _active_token.reset(previous_context)


# 6. Close and revoke authenticated session
def close_session():

    token = _active_token.get()

    # Immediately remove local session context
    clear_session_context()

    if token is None:

        return False

    try:

        return revoke_session(token)

    except sqlite3.Error:

        return False