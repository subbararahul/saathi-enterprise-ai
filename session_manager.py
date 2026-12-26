
import sqlite3
import secrets
import hashlib
import time
import re

from contextlib import closing
from getpass import getpass
from unittest.mock import patch

from auth import AUTH_DB, verify_login, get_employee


SESSION_LIFETIME = 30 * 60


# 1. Create sessions table
def initialize_sessions():

    with closing(sqlite3.connect(AUTH_DB)) as conn:

        with conn:

            conn.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash BLOB PRIMARY KEY NOT NULL,
                    employee_id TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    revoked_at INTEGER,
                    FOREIGN KEY (employee_id)
                        REFERENCES credentials(employee_id)
                        ON DELETE CASCADE
                )
            """)


# 2. Hash the session token
def hash_token(token):

    return hashlib.sha256(
        token.encode("utf-8")
    ).digest()


# 3. Authenticate and generate a session
def authenticate_session(employee_id, password):

    user = verify_login(employee_id, password)

    if user is None:
        return None

    initialize_sessions()

    token = secrets.token_urlsafe(32)

    current_time = int(time.time())

    expires_at = current_time + SESSION_LIFETIME

    with closing(sqlite3.connect(AUTH_DB)) as conn:

        conn.execute("PRAGMA foreign_keys = ON")

        with conn:

            conn.execute("""
                INSERT INTO sessions (
                    token_hash,
                    employee_id,
                    created_at,
                    expires_at
                )
                VALUES (?, ?, ?, ?)
            """, (
                hash_token(token),
                user["employee_id"],
                current_time,
                expires_at
            ))

    return {
        "user": user,
        "token": token
    }


# 4. Validate the session
def validate_session(token):

    if not isinstance(token, str):
        return None

    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None

    if not AUTH_DB.exists():
        return None

    try:

        with closing(sqlite3.connect(
            AUTH_DB.as_uri() + "?mode=ro",
            uri=True
        )) as conn:

            conn.row_factory = sqlite3.Row

            session = conn.execute("""
                SELECT s.employee_id
                FROM sessions s

                JOIN credentials c
                ON s.employee_id = c.employee_id

                WHERE s.token_hash = ?
                AND s.revoked_at IS NULL
                AND s.expires_at > ?
            """, (
                hash_token(token),
                int(time.time())
            )).fetchone()

        if session is None:
            return None

        return get_employee(session["employee_id"])

    except sqlite3.Error:

        return None


# 5. Revoke session during logout
def revoke_session(token):

    if not isinstance(token, str):
        return False

    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return False

    if not AUTH_DB.exists():
        return False

    with closing(sqlite3.connect(AUTH_DB)) as conn:

        with conn:

            cursor = conn.execute("""
                UPDATE sessions

                SET revoked_at = ?

                WHERE token_hash = ?
                AND revoked_at IS NULL
            """, (
                int(time.time()),
                hash_token(token)
            ))

            return cursor.rowcount == 1


# 6. Login with session creation
def login_with_session():

    print("\nSaathi Secure Session Login")

    for attempt in range(3):

        employee_id = input(
            "Employee ID: "
        ).strip().upper()

        password = getpass("Password: ")

        session = authenticate_session(
            employee_id,
            password
        )

        if session is not None:

            print("\nLogin successful!")

            print("Employee:", session["user"]["name"])

            print("Role:", session["user"]["role"])

            print("Secure session created.")

            return session

        print("Invalid employee ID or password.")

        print("Attempts remaining:", 2 - attempt)

    return None


# 7. Test the complete session lifecycle
def test_sessions():

    session = login_with_session()

    if session is None:
        return

    token = session["token"]

    try:

        print("\nTest 1: Validate authenticated session")

        print(validate_session(token))

        print("\nTest 2: Reject invalid token")

        invalid_token = secrets.token_urlsafe(32)

        print(
            "Invalid token rejected:",
            validate_session(invalid_token) is None
        )

        print("\nTest 3: Reject expired session")

        future_time = (
            time.time() + SESSION_LIFETIME + 1
        )

        with patch.object(
            time,
            "time",
            return_value=future_time
        ):

            print(
                "Expired session rejected:",
                validate_session(token) is None
            )

    finally:

        print("\nTest 4: Revoke session")

        print(
            "Session revoked:",
            revoke_session(token)
        )

    print("\nTest 5: Validate after logout")

    print(
        "Revoked session rejected:",
        validate_session(token) is None
    )


if __name__ == "__main__":

    test_sessions()
