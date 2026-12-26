import math
import re
import sqlite3
import time

from pathlib import Path

from session_context import get_active_user


BASE_DIR = Path(__file__).resolve().parent

RATE_LIMIT_DB = BASE_DIR / "rate_limits.db"

REQUEST_LIMIT = 10
WINDOW_SECONDS = 60


class RequestRateLimiter:

    def __init__(
        self,
        db_path=RATE_LIMIT_DB,
        limit=REQUEST_LIMIT,
        window_seconds=WINDOW_SECONDS
    ):

        if limit <= 0 or window_seconds <= 0:
            raise ValueError("Rate limit settings must be positive.")

        self.db_path = db_path
        self.limit = limit
        self.window_seconds = window_seconds

    def consume(self, employee_id):

        # Validate employee identifier
        if not isinstance(employee_id, str) or not re.fullmatch(
            r"EMP[0-9]+", employee_id
        ):

            return {
                "ok": False,
                "reason": "invalid_identity",
                "remaining": 0,
                "retry_after_seconds": None
            }

        conn = None

        try:

            conn = sqlite3.connect(
                str(self.db_path),
                timeout=5
            )

            # Start an atomic write transaction
            conn.execute("BEGIN IMMEDIATE")

            # Create rate-limit storage
            conn.execute("""
                CREATE TABLE IF NOT EXISTS request_events (
                    event_id INTEGER PRIMARY KEY,
                    employee_id TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_request_events
                ON request_events(employee_id, created_at)
            """)

            now = time.time()

            window_start = now - self.window_seconds

            # Delete expired request events
            conn.execute("""
                DELETE FROM request_events
                WHERE created_at <= ?
            """, (window_start,))

            # Count recent requests for the current employee
            count, oldest = conn.execute("""
                SELECT COUNT(*), MIN(created_at)
                FROM request_events
                WHERE employee_id = ?
            """, (employee_id,)).fetchone()

            # Reject requests when the limit is reached
            if count >= self.limit:

                retry_after = max(
                    1,
                    math.ceil(
                        oldest + self.window_seconds - now
                    )
                )

                conn.commit()

                return {
                    "ok": False,
                    "reason": "rate_limit_exceeded",
                    "remaining": 0,
                    "retry_after_seconds": retry_after
                }

            # Record the accepted request
            conn.execute("""
                INSERT INTO request_events (
                    employee_id,
                    created_at
                )
                VALUES (?, ?)
            """, (employee_id, now))

            conn.commit()

            return {
                "ok": True,
                "reason": "allowed",
                "remaining": self.limit - count - 1,
                "retry_after_seconds": 0
            }

        except sqlite3.Error:

            if conn is not None:
                conn.rollback()

            return {
                "ok": False,
                "reason": "rate_limit_unavailable",
                "remaining": 0,
                "retry_after_seconds": None
            }

        finally:

            if conn is not None:
                conn.close()


request_limiter = RequestRateLimiter()


def check_authenticated_request():

    # Derive identity from the authenticated session
    user = get_active_user()

    if not isinstance(user, dict):

        return {
            "ok": False,
            "reason": "unauthenticated",
            "remaining": 0,
            "retry_after_seconds": None
        }

    return request_limiter.consume(
        user.get("employee_id")
    )