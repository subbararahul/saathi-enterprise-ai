from datetime import date, timedelta

from hr_tools import get_leave_balance


def prepare_leave_request(
    user_id,
    leave_type,
    start_date,
    end_date
):

    leave_type = leave_type.lower().strip()

    if leave_type not in ["annual", "sick"]:
        return {
            "ok": False,
            "error": "Invalid leave type."
        }

    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)

    except ValueError:
        return {
            "ok": False,
            "error": "Use YYYY-MM-DD date format."
        }

    if start < date.today() or end < start:
        return {
            "ok": False,
            "error": "Invalid leave dates."
        }

    if (end - start).days > 365:
        return {
            "ok": False,
            "error": "Leave duration is too long."
        }

    # Count working days, excluding weekends
    days = 0
    current = start

    while current <= end:

        if current.weekday() < 5:
            days += 1

        current += timedelta(days=1)

    if days == 0:
        return {
            "ok": False,
            "error": "Select at least one working day."
        }

    # Retrieve employee's own leave balance
    balance = get_leave_balance(user_id)

    if not balance["ok"]:
        return balance

    available = balance[f"{leave_type}_leave"]

    if days > available:
        return {
            "ok": False,
            "error": "Insufficient leave balance."
        }

    # Prepare preview only
    return {
        "ok": True,
        "employee_id": user_id,
        "employee_name": balance["name"],
        "leave_type": leave_type,
        "start_date": start_date,
        "end_date": end_date,
        "requested_days": days,
        "available_balance": available,
        "balance_after_approval": available - days,
        "status": "awaiting_confirmation"
    }


if __name__ == "__main__":

    today = date.today()

    start = today + timedelta(
        days=7 - today.weekday()
    )

    end = start + timedelta(days=1)

    result = prepare_leave_request(
        user_id="EMP001",
        leave_type="annual",
        start_date=start.isoformat(),
        end_date=end.isoformat()
    )

    for key, value in result.items():
        print(f"{key}: {value}")