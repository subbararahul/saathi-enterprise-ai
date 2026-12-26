from audit_logger import ALLOWED_OUTCOMES

from audit_viewer import (
    can_view_audit,
    parse_audit_command,
    get_audit_report,
    record_audit_access,
    validate_audit_row,
    RECENT_LIMIT,
    TRACE_LIMIT
)

from web_services import (
    run_web_request,
    failure,
    AUDIT_ERROR
)


SIMPLE_MODES = {
    "summary",
    "recent",
    "incidents"
}

FILTER_MODES = {
    "event",
    "outcome",
    "actor",
    "subject",
    "trace"
}

INCIDENT_OUTCOMES = {
    "denied",
    "blocked",
    "failed"
}


AUDIT_COLUMNS = (
    "timestamp",
    "trace_id",
    "event_type",
    "outcome",
    "actor_id",
    "actor_role",
    "subject_id",
    "resource_id",
    "reason"
)


# 1. Convert validated browser input into audit command
def build_audit_command(mode, value=""):

    if not isinstance(mode, str):

        raise ValueError("Invalid audit mode.")

    if not isinstance(value, str):

        raise ValueError("Invalid filter value.")

    mode = mode.strip().lower()

    value = value.strip()

    # Reject excessively long inputs
    if len(mode) > 16 or len(value) > 64:

        raise ValueError("Invalid audit filter.")

    # Each filter must contain one value only
    if any(character.isspace() for character in value):

        raise ValueError("Invalid filter value.")

    if mode in SIMPLE_MODES:

        if value:

            raise ValueError(
                "This audit mode does not require a filter."
            )

        command = f"/audit {mode}"

    elif mode in FILTER_MODES:

        if not value:

            raise ValueError(
                "A filter value is required."
            )

        command = f"/audit {mode} {value}"

    else:

        raise ValueError("Unsupported audit mode.")

    # Reuse existing audit command validation
    filters = parse_audit_command(command)

    # Construct normalized command
    command = f"/audit {filters['mode']}"

    if filters["value"] is not None:

        command += f" {filters['value']}"

    return command


# 2. Verify that a record matches the requested filter
def matches_filter(event, filters):

    mode = filters["mode"]

    value = filters["value"]

    if mode in ("summary", "recent"):

        return True

    if mode == "incidents":

        return event["outcome"] in INCIDENT_OUTCOMES

    columns = {
        "event": "event_type",
        "outcome": "outcome",
        "actor": "actor_id",
        "subject": "subject_id",
        "trace": "trace_id"
    }

    column = columns.get(mode)

    if column is None:

        return False

    return event[column] == value


# 3. Validate structured audit response
def format_audit_report(report, filters):

    if not isinstance(report, dict):

        return failure(
            "Invalid audit report."
        )

    if report.get("ok") is not True:

        return failure(
            "Unable to retrieve audit records."
        )

    if (
        report.get("mode") != filters["mode"]
        or report.get("value") != filters["value"]
    ):

        return failure(
            "Audit report filter mismatch."
        )

    events = report.get("events")

    if not isinstance(events, list):

        return failure(
            "Invalid audit records."
        )

    limit = (
        TRACE_LIMIT
        if filters["mode"] == "trace"
        else RECENT_LIMIT
    )

    if len(events) > limit:

        return failure(
            "Audit record limit exceeded."
        )

    truncated = report.get("truncated")

    if type(truncated) is not bool:

        return failure(
            "Invalid audit report metadata."
        )

    summary = report.get("summary")

    total_events = None

    incident_events = None

    # Validate summary totals
    if filters["mode"] == "summary":

        if not isinstance(summary, dict):

            return failure(
                "Invalid audit summary."
            )

        if set(summary) != set(ALLOWED_OUTCOMES):

            return failure(
                "Invalid audit outcomes."
            )

        for count in summary.values():

            if type(count) is not int or count < 0:

                return failure(
                    "Invalid audit event count."
                )

        total_events = sum(
            summary.values()
        )

        incident_events = sum(
            summary[outcome]
            for outcome in INCIDENT_OUTCOMES
        )

    elif summary is not None:

        return failure(
            "Unexpected audit summary."
        )

    safe_events = []

    # Validate each record again before web disclosure
    try:

        for event in events:

            if not isinstance(event, dict):

                raise ValueError(
                    "Invalid audit record."
                )

            selected = {
                column: event[column]
                for column in AUDIT_COLUMNS
            }

            safe_event = validate_audit_row(
                selected
            )

            if not matches_filter(
                safe_event,
                filters
            ):

                raise ValueError(
                    "Audit filter mismatch."
                )

            safe_events.append(
                safe_event
            )

    except (ValueError, TypeError, KeyError):

        return failure(
            "Invalid audit report."
        )

    return {
        "ok": True,
        "mode": filters["mode"],
        "value": filters["value"],
        "summary": summary,
        "total_events": total_events,
        "incident_events": incident_events,
        "events": safe_events,
        "truncated": truncated
    }


# 4. Authenticated web audit service
def load_audit_report(
    mode="summary",
    value=""
):

    def execute(user):

        # Explicit auditor authorization
        if not can_view_audit(user):

            record_audit_access(
                user=user,
                outcome="denied",
                reason="access_denied"
            )

            return failure(
                "Access denied. Audit permission required."
            )

        # Validate browser mode and filter
        try:

            command = build_audit_command(
                mode,
                value
            )

            filters = parse_audit_command(
                command
            )

        except ValueError:

            event_id = record_audit_access(
                user=user,
                outcome="failed",
                reason="operation_failed"
            )

            if not event_id:

                return failure(AUDIT_ERROR)

            return failure(
                "Invalid audit filter."
            )

        # Existing secure audit viewer
        report = get_audit_report(
            command
        )

        # Validate the returned report
        return format_audit_report(
            report,
            filters
        )

    return run_web_request(
        "View security audit report",
        execute
    )