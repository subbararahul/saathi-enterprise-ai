import sqlite3
from pathlib import Path
from uuid import uuid4
from datetime import date, timedelta

from leave_actions import prepare_leave_request

DB_PATH = Path(__file__).resolve().parent / "company.db"


def submit_leave_request(
    user_id,
    preview,
    request_id,
    confirmed=False
):

    # Never submit without confirmation
    if confirmed is not True:

        return {
            "ok": False,
            "message": "Application cancelled."
        }

    if preview.get("employee_id") != user_id:

        return {
            "ok": False,
            "message": "Access denied."
        }

    # Revalidate the application
    current = prepare_leave_request(
        user_id,
        preview["leave_type"],
        preview["start_date"],
        preview["end_date"]
    )

    if current != preview:

        return {
            "ok": False,
            "message": "Request details changed. Review again."
        }

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")

    try:

        # Prevent simultaneous conflicting writes
        conn.execute("BEGIN IMMEDIATE")

        # Prevent duplicate request IDs
        existing = conn.execute("""
            SELECT request_id
            FROM leave_requests
            WHERE request_id = ?
        """, (request_id,)).fetchone()

        if existing:

            return {
                "ok": False,
                "message": "Request has already been recorded."
            }

        # Check overlapping applications
        overlap = conn.execute("""
            SELECT request_id
            FROM leave_requests
            WHERE employee_id = ?
            AND status IN ('pending', 'approved')
            AND start_date <= ?
            AND end_date >= ?
        """, (
            user_id,
            preview["end_date"],
            preview["start_date"]
        )).fetchone()

        if overlap:

            return {
                "ok": False,
                "message": "Overlapping leave request exists."
            }

        # Recheck current balance inside the transaction
        balance = conn.execute("""
            SELECT annual_leave, sick_leave
            FROM leave_balances
            WHERE employee_id = ?
        """, (user_id,)).fetchone()

        if balance is None:

            return {
                "ok": False,
                "message": "Leave balance unavailable."
            }

        available = (
            balance[0]
            if preview["leave_type"] == "annual"
            else balance[1]
        )

        # Account for existing pending requests
        pending = conn.execute("""
            SELECT COALESCE(SUM(days), 0)
            FROM leave_requests
            WHERE employee_id = ?
            AND leave_type = ?
            AND status = 'pending'
        """, (
            user_id,
            preview["leave_type"]
        )).fetchone()[0]

        if (
            available != preview["available_balance"]
            or preview["requested_days"] > available - pending
        ):

            return {
                "ok": False,
                "message": "Leave availability changed."
            }

        # Submit the confirmed application
        conn.execute("""
            INSERT INTO leave_requests (
                request_id,
                employee_id,
                leave_type,
                start_date,
                end_date,
                days,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?, 'pending')
        """, (
            request_id,
            user_id,
            preview["leave_type"],
            preview["start_date"],
            preview["end_date"],
            preview["requested_days"]
        ))

        conn.commit()

        return {
            "ok": True,
            "request_id": request_id,
            "status": "pending",
            "message": "Leave submitted for manager approval."
        }

    finally:
        conn.close()


if __name__ == "__main__":

    user_id = "EMP001"

    today = date.today()

    start = today + timedelta(
        days=7 - today.weekday()
    )

    end = start + timedelta(days=1)

    preview = prepare_leave_request(
        user_id,
        "annual",
        start.isoformat(),
        end.isoformat()
    )

    if not preview["ok"]:

        print(preview["error"])

    else:

        print("\nLeave Application Preview")

        for key, value in preview.items():

            print(f"{key}: {value}")

        request_id = str(uuid4())

        confirmation = input(
            "\nConfirm leave application? (yes/no): "
        )

        result = submit_leave_request(
            user_id,
            preview,
            request_id,
            confirmed=confirmation.strip().lower() == "yes"
        )

        print("\nResult:", result)