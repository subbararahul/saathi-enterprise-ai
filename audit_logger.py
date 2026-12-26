import re
import sqlite3

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


BASE_DIR = Path(__file__).resolve().parent

AUDIT_DB = BASE_DIR / "audit.db"


ALLOWED_EVENTS = (
    "LOGIN",
    "LOGOUT",
    "SESSION_EXPIRED",
    "SESSION_STARTED",
    "RATE_LIMIT",
    "INPUT_GUARDRAIL",
    "OUTPUT_GUARDRAIL",
    "RAG_QUERY",
    "HR_BALANCE",
    "LEAVE_PREVIEW",
    "LEAVE_CONFIRMATION",
    "LEAVE_SUBMIT",
    "LEAVE_TRACK",
    "LEAVE_REVIEW",
    "LEAVE_REVIEW_PREVIEW",
    "LEAVE_REVIEW_CONFIRMATION",
    "MCP_TOOL",
    "REQUEST_RECEIVED",
    "REQUEST_COMPLETED",
    "REQUEST_ERROR",
    "AUDIT_VIEW"

)


ALLOWED_OUTCOMES = (
    "started",
    "success",
    "denied",
    "blocked",
    "failed",
    "cancelled",
    "completed"
)


ALLOWED_ROLES = (
    "employee",
    "manager",
    "hr"
)


ALLOWED_REASONS = (
    "invalid_credentials",
    "temporarily_throttled",
    "session_invalid",
    "rate_limit_exceeded",
    "input_blocked",
    "output_rejected",
    "access_denied",
    "no_safe_context",
    "user_cancelled",
    "operation_failed",
    "security_service_unavailable",
    "review_approved",
    "review_rejected",
    "no_answer"
)


def new_trace_id():

    return str(uuid4())


def valid_employee_id(value):

    return (
        isinstance(value, str)
        and re.fullmatch(
            r"EMP[0-9]{1,8}",
            value
        ) is not None
    )


def valid_uuid(value):

    return (
        isinstance(value, str)
        and re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-"
            r"[0-9a-f]{4}-[0-9a-f]{4}-"
            r"[0-9a-f]{12}",
            value
        ) is not None
    )


class AuditLogger:

    def __init__(self, db_path=AUDIT_DB):

        self.db_path = db_path

    def record(
        self,
        event_type,
        outcome,
        *,
        actor_id=None,
        actor_role=None,
        subject_id=None,
        resource_id=None,
        reason=None,
        trace_id=None
    ):

        # Validate event category
        if event_type not in ALLOWED_EVENTS:
            return None

        if outcome not in ALLOWED_OUTCOMES:
            return None

        # Validate authenticated identity
        if actor_id is not None:

            if not valid_employee_id(actor_id):
                return None

            if actor_role not in ALLOWED_ROLES:
                return None

        elif actor_role is not None:

            return None

        # Validate affected employee
        if subject_id is not None:

            if not valid_employee_id(subject_id):
                return None

        # Validate affected resource identifier
        if resource_id is not None:

            if not valid_uuid(resource_id):
                return None

        # Reject arbitrary reason text
        if reason is not None:

            if reason not in ALLOWED_REASONS:
                return None

        # Create or validate request correlation ID
        if trace_id is None:

            trace_id = new_trace_id()

        elif not valid_uuid(trace_id):

            return None

        event_id = str(uuid4())

        timestamp = datetime.now(
            timezone.utc
        ).isoformat(timespec="milliseconds")

        conn = None

        try:

            conn = sqlite3.connect(
                str(self.db_path),
                timeout=5
            )

            conn.execute("""
                CREATE TABLE IF NOT EXISTS audit_events (
                    event_id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    trace_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    actor_id TEXT,
                    actor_role TEXT,
                    subject_id TEXT,
                    resource_id TEXT,
                    reason TEXT
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_audit_timestamp
                ON audit_events(timestamp)
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_audit_trace
                ON audit_events(trace_id)
            """)

            conn.execute("""
                INSERT INTO audit_events (
                    event_id,
                    timestamp,
                    trace_id,
                    event_type,
                    outcome,
                    actor_id,
                    actor_role,
                    subject_id,
                    resource_id,
                    reason
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                event_id,
                timestamp,
                trace_id,
                event_type,
                outcome,
                actor_id,
                actor_role,
                subject_id,
                resource_id,
                reason
            ))

            conn.commit()

            return event_id

        except sqlite3.Error:

            if conn is not None:
                conn.rollback()

            return None

        finally:

            if conn is not None:
                conn.close()


# Shared audit logger
audit_logger = AuditLogger()