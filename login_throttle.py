import re
import sqlite3
import time
import math

from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent

LOGIN_THROTTLE_DB = BASE_DIR / "login_throttle.db"

MAX_FAILED_ATTEMPTS = 5
FAILURE_WINDOW_SECONDS = 300
LOCKOUT_SECONDS = 60


class LoginThrottle:

    def __init__(
        self,
        db_path=LOGIN_THROTTLE_DB,
        max_failures=MAX_FAILED_ATTEMPTS,
        window_seconds=FAILURE_WINDOW_SECONDS,
        lockout_seconds=LOCKOUT_SECONDS
    ):

        if min(
            max_failures,
            window_seconds,
            lockout_seconds
        ) <= 0:

            raise ValueError("Login throttle settings must be positive.")

        self.db_path = db_path
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self.lockout_seconds = lockout_seconds

    def authenticate(
        self,
        employee_id,
        password,
        verify_credentials
    ):

        # Normalize employee identifier
        if isinstance(employee_id, str):

            employee_id = employee_id.strip().upper()

        else:

            employee_id = ""

        valid_identity = bool(
            re.fullmatch(r"EMP[0-9]{1,8}", employee_id)
        )

        # Invalid identifiers share a single bucket
        identity_key = (
            employee_id
            if valid_identity
            else "INVALID_IDENTITY"
        )

        conn = None

        try:

            conn = sqlite3.connect(
                str(self.db_path),
                timeout=5
            )

            # Serialize login checks and failure updates
            conn.execute("BEGIN IMMEDIATE")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS login_attempts (
                    identity_key TEXT PRIMARY KEY,
                    failed_count INTEGER NOT NULL,
                    window_started_at REAL NOT NULL,
                    locked_until REAL NOT NULL
                )
            """)

            now = time.time()

            # Remove expired failure records
            conn.execute("""
                DELETE FROM login_attempts
                WHERE window_started_at <= ?
                AND locked_until <= ?
            """, (
                now - self.window_seconds,
                now
            ))

            row = conn.execute("""
                SELECT
                    failed_count,
                    window_started_at,
                    locked_until
                FROM login_attempts
                WHERE identity_key = ?
            """, (identity_key,)).fetchone()

            failed_count = 0
            window_started_at = now
            locked_until = 0

            if row:

                failed_count = row[0]
                window_started_at = row[1]
                locked_until = row[2]

                # Reject login during active lockout
                if locked_until > now:

                    retry_after = max(
                        1,
                        math.ceil(locked_until - now)
                    )

                    conn.commit()

                    return {
                        "ok": False,
                        "reason": "temporarily_throttled",
                        "user": None,
                        "retry_after_seconds": retry_after
                    }

                # Reset counter after lockout or window expiry
                if (
                    locked_until > 0
                    or now - window_started_at >= self.window_seconds
                ):

                    failed_count = 0
                    window_started_at = now
                    locked_until = 0

            # Perform actual password verification
            try:

                user = verify_credentials(
                    employee_id,
                    password
                )

            except Exception:

                conn.rollback()

                return {
                    "ok": False,
                    "reason": "verification_unavailable",
                    "user": None
                }

            # Successful authentication
            if (
                valid_identity
                and isinstance(user, dict)
                and user.get("employee_id") == employee_id
            ):

                conn.execute("""
                    DELETE FROM login_attempts
                    WHERE identity_key = ?
                """, (identity_key,))

                conn.commit()

                return {
                    "ok": True,
                    "reason": "authenticated",
                    "user": user,
                    "retry_after_seconds": 0
                }

            # Record unsuccessful authentication
            failed_count += 1

            retry_after = 0

            if failed_count >= self.max_failures:

                locked_until = (
                    time.time() + self.lockout_seconds
                )

                retry_after = self.lockout_seconds

            conn.execute("""
                INSERT OR REPLACE INTO login_attempts (
                    identity_key,
                    failed_count,
                    window_started_at,
                    locked_until
                )
                VALUES (?, ?, ?, ?)
            """, (
                identity_key,
                failed_count,
                window_started_at,
                locked_until
            ))

            conn.commit()

            return {
                "ok": False,
                "reason": "invalid_credentials",
                "user": None,
                "retry_after_seconds": retry_after
            }

        except sqlite3.Error:

            if conn is not None:
                conn.rollback()

            return {
                "ok": False,
                "reason": "throttle_unavailable",
                "user": None
            }

        finally:

            if conn is not None:
                conn.close()


login_throttle = LoginThrottle()