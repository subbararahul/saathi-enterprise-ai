from datetime import date
from uuid import UUID

from review_mcp_client import (
    get_leave_requests_via_mcp
)

from web_services import (
    run_web_request,
    failure
)


VALID_STATUSES = {
    "pending",
    "approved",
    "rejected"
}


# 1. Validate request identifier
def valid_request_id(request_id):

    if not isinstance(request_id, str):

        return False

    try:

        return str(UUID(request_id)) == request_id

    except ValueError:

        return False


# 2. Validate date
def valid_date(value):

    if not isinstance(value, str):

        return False

    try:

        return date.fromisoformat(value).isoformat() == value

    except ValueError:

        return False


# 3. Validate individual leave record
def validate_leave_record(record):

    if not isinstance(record, dict):

        return False

    if not valid_request_id(
        record.get("request_id")
    ):

        return False

    if record.get("leave_type") not in (
        "annual",
        "sick"
    ):

        return False

    if not valid_date(
        record.get("start_date")
    ):

        return False

    if not valid_date(
        record.get("end_date")
    ):

        return False

    if record["end_date"] < record["start_date"]:

        return False

    days = record.get("days")

    if type(days) is not int or days <= 0:

        return False

    status = record.get("status")

    if not isinstance(status, str):

        return False

    if status not in VALID_STATUSES:

        return False

    return True


# 4. Shared response validation
def format_leave_requests(
    result,
    expected_id,
    employee_name=None
):

    if not isinstance(result, dict):

        return failure(
            "Invalid leave request response."
        )

    if result.get("ok") is not True:

        return failure(
            "Unable to retrieve leave requests."
        )

    # Verify expected employee identity
    if result.get("employee_id") != expected_id:

        return failure(
            "Leave request identity mismatch."
        )

    # For manager retrieval, use authorized MCP name
    if employee_name is None:

        employee_name = result.get(
            "employee_name"
        )

    if (
        not isinstance(employee_name, str)
        or not employee_name.strip()
        or len(employee_name) > 150
    ):

        return failure(
            "Invalid employee information."
        )

    requests = result.get("requests")

    total = result.get("total_requests")

    if not isinstance(requests, list):

        return failure(
            "Invalid leave request records."
        )

    if type(total) is not int:

        return failure(
            "Invalid leave request count."
        )

    if total != len(requests):

        return failure(
            "Leave request count mismatch."
        )

    safe_requests = []

    counts = {
        "pending": 0,
        "approved": 0,
        "rejected": 0
    }

    seen_ids = set()

    for record in requests:

        if not validate_leave_record(record):

            return failure(
                "Invalid leave request record."
            )

        if record["request_id"] in seen_ids:

            return failure(
                "Duplicate leave request record."
            )

        seen_ids.add(
            record["request_id"]
        )

        safe_record = {
            "request_id": record["request_id"],
            "leave_type": record["leave_type"],
            "start_date": record["start_date"],
            "end_date": record["end_date"],
            "days": record["days"],
            "status": record["status"]
        }

        counts[record["status"]] += 1

        safe_requests.append(safe_record)

    return {
        "ok": True,
        "employee_id": expected_id,
        "employee_name": employee_name,
        "total_requests": total,
        "requests": safe_requests,
        "counts": counts
    }


# 5. Retrieve authenticated employee's own requests
def load_leave_requests():

    def execute(user):

        user_id = user["employee_id"]

        result = get_leave_requests_via_mcp(
            user_id=user_id,
            target_id=user_id
        )

        return format_leave_requests(
            result=result,
            expected_id=user_id,
            employee_name=user["name"]
        )

    return run_web_request(
        "View my leave requests",
        execute
    )