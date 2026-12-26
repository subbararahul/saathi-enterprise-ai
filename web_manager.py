from audit_logger import valid_employee_id

from audit_context import record_request_event

from review_mcp_client import (
    get_leave_requests_via_mcp
)

from web_requests import (
    format_leave_requests
)

from web_services import (
    run_web_request,
    failure,
    AUDIT_ERROR
)


# 1. Manager role validation
def is_manager(user):

    return (
        isinstance(user, dict)
        and user.get("role") == "manager"
    )


# 2. Record denied manager operation
def deny_manager_operation(
    user,
    event_type,
    message
):

    event_id = record_request_event(
        user,
        event_type,
        "denied",
        "access_denied"
    )

    if not event_id:

        return failure(AUDIT_ERROR)

    return failure(message)


# 3. Retrieve authorized team member requests
def load_team_requests(target_id):

    def execute(user):

        # Only managers may access this service
        if not is_manager(user):

            return deny_manager_operation(
                user,
                "LEAVE_TRACK",
                "Access denied. Manager role required."
            )

        # Validate submitted employee identifier
        if not isinstance(target_id, str):

            return deny_manager_operation(
                user,
                "LEAVE_TRACK",
                "Invalid employee ID."
            )

        employee_id = target_id.strip().upper()

        if not valid_employee_id(employee_id):

            return deny_manager_operation(
                user,
                "LEAVE_TRACK",
                "Invalid employee ID."
            )

        # Manager workspace is for team member requests
        if employee_id == user["employee_id"]:

            return deny_manager_operation(
                user,
                "LEAVE_TRACK",
                "Use My Leave Requests for your own applications."
            )

        # MCP server performs actual team authorization
        result = get_leave_requests_via_mcp(
            user_id=user["employee_id"],
            target_id=employee_id
        )

        # Independently validate the authorized response
        return format_leave_requests(
            result=result,
            expected_id=employee_id
        )

    return run_web_request(
        "View team leave requests",
        execute
    )