import sqlite3

from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone

from session_context import get_active_user

from audit_logger import (
    AUDIT_DB,
    audit_logger,
    ALLOWED_EVENTS,
    ALLOWED_OUTCOMES,
    ALLOWED_ROLES,
    ALLOWED_REASONS,
    valid_employee_id,
    valid_uuid
)

from audit_context import (
    get_current_trace_id,
    request_trace
)


# Maximum number of records displayed
RECENT_LIMIT = 30
TRACE_LIMIT = 100


# Demonstration audit authorization
AUDITOR_IDS = {
    "EMP004"
}


# 1. Verify audit access permission
def can_view_audit(user):

    return (
        isinstance(user, dict)
        and user.get("role") == "hr"
        and user.get("employee_id") in AUDITOR_IDS
    )


# 2. Parse supported audit commands
def parse_audit_command(command):

    if not isinstance(command, str):

        raise ValueError("Invalid command.")

    parts = command.strip().split()

    if not parts or parts[0].lower() != "/audit":

        raise ValueError("Invalid audit command.")

    if len(parts) == 1:

        return {
            "mode": "summary",
            "value": None
        }

    mode = parts[1].lower()

    if len(parts) == 2:

        if mode in (
            "summary",
            "recent",
            "incidents"
        ):

            return {
                "mode": mode,
                "value": None
            }

        raise ValueError("Invalid audit command.")

    if len(parts) != 3:

        raise ValueError("Invalid audit command.")

    value = parts[2]

    if mode == "event":

        value = value.upper()

        if value not in ALLOWED_EVENTS:

            raise ValueError("Invalid event type.")

    elif mode == "outcome":

        value = value.lower()

        if value not in ALLOWED_OUTCOMES:

            raise ValueError("Invalid outcome.")

    elif mode in ("actor", "subject"):

        value = value.upper()

        if not valid_employee_id(value):

            raise ValueError("Invalid employee ID.")

    elif mode == "trace":

        value = value.lower()

        if not valid_uuid(value):

            raise ValueError("Invalid trace ID.")

    else:

        raise ValueError("Unknown audit command.")

    return {
        "mode": mode,
        "value": value
    }


# 3. Audit access to the audit viewer
def record_audit_access(
    user,
    outcome,
    reason=None,
    filters=None
):

    actor_id = None
    actor_role = None

    if isinstance(user, dict):

        actor_id = user.get("employee_id")
        actor_role = user.get("role")

    subject_id = None
    resource_id = None

    if filters:

        if filters["mode"] in (
            "actor",
            "subject"
        ):

            subject_id = filters["value"]

        elif filters["mode"] == "trace":

            resource_id = filters["value"]

    return audit_logger.record(
        event_type="AUDIT_VIEW",
        outcome=outcome,
        actor_id=actor_id,
        actor_role=actor_role,
        subject_id=subject_id,
        resource_id=resource_id,
        reason=reason,
        trace_id=get_current_trace_id()
    )


# 4. Validate records before displaying them
def validate_audit_row(row):

    event = dict(row)

    if event["event_type"] not in ALLOWED_EVENTS:

        raise ValueError("Invalid audit event.")

    if event["outcome"] not in ALLOWED_OUTCOMES:

        raise ValueError("Invalid audit outcome.")

    if not valid_uuid(event["trace_id"]):

        raise ValueError("Invalid audit trace.")

    actor_id = event["actor_id"]
    actor_role = event["actor_role"]

    if actor_id is not None:

        if not valid_employee_id(actor_id):

            raise ValueError("Invalid actor.")

        if actor_role not in ALLOWED_ROLES:

            raise ValueError("Invalid actor role.")

    elif actor_role is not None:

        raise ValueError("Invalid actor identity.")

    if event["subject_id"] is not None:

        if not valid_employee_id(
            event["subject_id"]
        ):

            raise ValueError("Invalid subject.")

    if event["resource_id"] is not None:

        if not valid_uuid(
            event["resource_id"]
        ):

            raise ValueError("Invalid resource.")

    if event["reason"] is not None:

        if event["reason"] not in ALLOWED_REASONS:

            raise ValueError("Invalid audit reason.")

    timestamp = datetime.fromisoformat(
        event["timestamp"]
    )

    if timestamp.tzinfo is None:

        raise ValueError("Invalid timestamp.")

    event["timestamp"] = timestamp.astimezone(
        timezone.utc
    ).isoformat(timespec="milliseconds")

    return event


# 5. Retrieve structured audit information
def _read_audit_report(filters):

    mode = filters["mode"]
    value = filters["value"]

    # Open database in read-only mode
    database_uri = (
        Path(AUDIT_DB).resolve().as_uri()
        + "?mode=ro"
    )

    summary = None

    with closing(
        sqlite3.connect(
            database_uri,
            uri=True,
            timeout=5
        )
    ) as conn:

        conn.row_factory = sqlite3.Row

        conn.execute("PRAGMA query_only = ON")

        # Keep summary and records in one read snapshot
        conn.execute("BEGIN")

        if mode == "summary":

            summary = {
                outcome: 0
                for outcome in ALLOWED_OUTCOMES
            }

            counts = conn.execute(
                """
                SELECT outcome, COUNT(*) AS total
                FROM audit_events
                GROUP BY outcome
                """
            ).fetchall()

            for row in counts:

                if row["outcome"] not in summary:

                    raise ValueError(
                        "Invalid stored audit outcome."
                    )

                summary[row["outcome"]] = (
                    row["total"]
                )

        sql = """
            SELECT timestamp,
                   trace_id,
                   event_type,
                   outcome,
                   actor_id,
                   actor_role,
                   subject_id,
                   resource_id,
                   reason
            FROM audit_events
        """

        parameters = []

        if mode == "incidents":

            sql += """
                WHERE outcome IN (?, ?, ?)
            """

            parameters.extend([
                "denied",
                "blocked",
                "failed"
            ])

        elif mode in (
            "event",
            "outcome",
            "actor",
            "subject",
            "trace"
        ):

            # Only fixed, approved column names
            columns = {
                "event": "event_type",
                "outcome": "outcome",
                "actor": "actor_id",
                "subject": "subject_id",
                "trace": "trace_id"
            }

            column = columns[mode]

            sql += f" WHERE {column} = ?"

            parameters.append(value)

        # Trace investigation must be chronological
        if mode == "trace":

            sql += " ORDER BY rowid ASC"

            limit = TRACE_LIMIT

        else:

            sql += " ORDER BY rowid DESC"

            limit = RECENT_LIMIT

        # Fetch one extra record to detect truncation
        sql += " LIMIT ?"

        parameters.append(limit + 1)

        rows = conn.execute(
            sql,
            parameters
        ).fetchall()

        truncated = len(rows) > limit

        events = [
            validate_audit_row(row)
            for row in rows[:limit]
        ]

    return {
        "ok": True,
        "mode": mode,
        "value": value,
        "summary": summary,
        "events": events,
        "truncated": truncated
    }


# 6. Execute an authenticated audit query
def _get_audit_report(command):

    user = get_active_user()

    if user is None:

        record_audit_access(
            user=None,
            outcome="denied",
            reason="session_invalid"
        )

        return {
            "ok": False,
            "message": (
                "Authentication required "
                "or session expired."
            )
        }

    # Enforce audit authorization inside the service
    if not can_view_audit(user):

        record_audit_access(
            user=user,
            outcome="denied",
            reason="access_denied"
        )

        return {
            "ok": False,
            "message": (
                "Access denied. "
                "Audit permission required."
            )
        }

    # Validate supported filters
    try:

        filters = parse_audit_command(command)

    except ValueError:

        record_audit_access(
            user=user,
            outcome="failed",
            reason="operation_failed"
        )

        return {
            "ok": False,
            "message": (
                "Invalid audit command. "
                "Use /audit for a summary."
            )
        }

    # Audit the auditor before reading records
    event_id = record_audit_access(
        user=user,
        outcome="started",
        filters=filters
    )

    if not event_id:

        return {
            "ok": False,
            "message": (
                "Security audit unavailable. "
                "Audit records not disclosed."
            )
        }

    # Read the audit database
    try:

        report = _read_audit_report(filters)

    except (sqlite3.Error, ValueError, TypeError):

        record_audit_access(
            user=user,
            outcome="failed",
            reason="operation_failed",
            filters=filters
        )

        return {
            "ok": False,
            "message": (
                "Unable to retrieve audit records."
            )
        }

    # Recheck authorization before disclosing
    if get_active_user() != user:

        record_audit_access(
            user=user,
            outcome="denied",
            reason="session_invalid",
            filters=filters
        )

        return {
            "ok": False,
            "message": "Session expired or changed."
        }

    final_event = record_audit_access(
        user=user,
        outcome="success",
        filters=filters
    )

    # Fail closed if audit recording fails
    if not final_event:

        return {
            "ok": False,
            "message": (
                "Security audit unavailable. "
                "Audit records not disclosed."
            )
        }

    if get_active_user() != user:

        record_audit_access(
            user=user,
            outcome="denied",
            reason="session_invalid",
            filters=filters
        )

        return {
            "ok": False,
            "message": "Session expired or changed."
        }

    return report


# 7. Maintain request trace context
def get_audit_report(command):

    if get_current_trace_id() is not None:

        return _get_audit_report(command)

    with request_trace():

        return _get_audit_report(command)


# 8. Display audit records
def display_audit_report(command):

    report = get_audit_report(command)

    if not report.get("ok"):

        print("Saathi:", report["message"])

        return

    print("\n" + "=" * 60)

    print("SAATHI SECURITY CENTRE")

    print("NovaTech Solutions")

    print("=" * 60)

    print("Report:", report["mode"])

    if report["value"] is not None:

        print("Filter:", report["value"])

    summary = report["summary"]

    if summary is not None:

        print("\nAUDIT SUMMARY")

        print("-" * 60)

        print(
            "Total audit events:",
            sum(summary.values())
        )

        for outcome, count in summary.items():

            print(
                f"{outcome.capitalize():12}: {count}"
            )

        incident_events = sum(
            summary[outcome]
            for outcome in (
                "denied",
                "blocked",
                "failed"
            )
        )

        print(
            "\nSecurity incident events:",
            incident_events
        )

    print("\nAUDIT RECORDS")

    print(
        "Records displayed:",
        len(report["events"])
    )

    for event in report["events"]:

        print("\n" + "-" * 60)

        print("Time (UTC):", event["timestamp"])

        print("Event:", event["event_type"])

        print("Outcome:", event["outcome"])

        print(
            "Actor:",
            event["actor_id"] or "-"
        )

        print(
            "Role:",
            event["actor_role"] or "-"
        )

        print(
            "Subject:",
            event["subject_id"] or "-"
        )

        print(
            "Resource:",
            event["resource_id"] or "-"
        )

        print(
            "Reason:",
            event["reason"] or "-"
        )

        print("Trace ID:", event["trace_id"])

    if not report["events"]:

        print("\nNo matching audit records found.")

    if report["truncated"]:

        print(
            "\nMore matching records exist. "
            "Use a narrower filter."
        )

    print("\n" + "=" * 60)