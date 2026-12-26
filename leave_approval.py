
import sqlite3
import json
from pathlib import Path
from contextlib import closing


DB_PATH = Path(__file__).resolve().parent / "company.db"


def build_review(conn, user_id, request_id, decision):

    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    # Validate the requested action
    if decision not in ("approve", "reject"):
        return {
            "ok": False,
            "message": "Invalid decision."
        }

    # Identify the requesting manager
    cursor.execute(
        """
        SELECT employee_id, role
        FROM employees
        WHERE employee_id = ?
        """,
        (user_id,)
    )

    user = cursor.fetchone()

    if user is None or user["role"] != "manager":
        return {
            "ok": False,
            "message": "Access denied."
        }

    # Retrieve application and employee information
    cursor.execute(
        """
        SELECT r.request_id,
               r.employee_id,
               r.leave_type,
               r.start_date,
               r.end_date,
               r.days,
               r.status,
               e.name,
               e.manager_id,
               b.annual_leave,
               b.sick_leave

        FROM leave_requests r

        JOIN employees e
        ON r.employee_id = e.employee_id

        JOIN leave_balances b
        ON r.employee_id = b.employee_id

        WHERE r.request_id = ?
        """,
        (request_id,)
    )

    request = cursor.fetchone()

    # Verify manager permissions
    if (
        request is None
        or request["manager_id"] != user_id
        or request["employee_id"] == user_id
    ):
        return {
            "ok": False,
            "message": "Access denied or request not found."
        }

    # Prevent duplicate decisions
    if request["status"] != "pending":
        return {
            "ok": False,
            "message": "Application has already been processed."
        }

    # Identify the appropriate leave balance
    if request["leave_type"] == "annual":
        balance = request["annual_leave"]

    elif request["leave_type"] == "sick":
        balance = request["sick_leave"]

    else:
        return {
            "ok": False,
            "message": "Invalid leave type."
        }

    # Ensure sufficient balance for approval
    if decision == "approve" and request["days"] > balance:
        return {
            "ok": False,
            "message": "Insufficient leave balance."
        }

    # Calculate proposed balance
    if decision == "approve":
        balance_after = balance - request["days"]
    else:
        balance_after = balance

    # Generate review preview
    return {
        "ok": True,
        "reviewer_id": user_id,
        "request_id": request_id,
        "employee_id": request["employee_id"],
        "employee_name": request["name"],
        "leave_type": request["leave_type"],
        "start_date": request["start_date"],
        "end_date": request["end_date"],
        "requested_days": request["days"],
        "current_status": request["status"],
        "decision": decision,
        "balance_before": balance,
        "balance_after": balance_after
    }


# READ OPERATION
def prepare_leave_review(user_id, request_id, decision):

    with closing(sqlite3.connect(
        DB_PATH.as_uri() + "?mode=ro",
        uri=True
    )) as conn:

        return build_review(
            conn,
            user_id,
            request_id,
            decision
        )


# WRITE OPERATION
def submit_leave_review(user_id, preview, confirmed=False):

    if confirmed is not True:
        return {
            "ok": False,
            "message": "Review cancelled."
        }

    if (
        not isinstance(preview, dict)
        or preview.get("ok") is not True
        or preview.get("reviewer_id") != user_id
    ):
        return {
            "ok": False,
            "message": "Invalid review preview."
        }

    try:

        with closing(sqlite3.connect(DB_PATH)) as conn:

            with conn:

                # Start database transaction
                conn.execute("BEGIN IMMEDIATE")

                # Revalidate before writing
                current = build_review(
                    conn,
                    user_id,
                    preview["request_id"],
                    preview["decision"]
                )

                if not current["ok"]:
                    return current

                if current != preview:
                    return {
                        "ok": False,
                        "message": "Review details changed. Generate a new preview."
                    }

                cursor = conn.cursor()

                if current["decision"] == "approve":

                    # Select a fixed, allowed database column
                    column = {
                        "annual": "annual_leave",
                        "sick": "sick_leave"
                    }[current["leave_type"]]

                    # Deduct leave balance
                    cursor.execute(
                        f"""
                        UPDATE leave_balances
                        SET {column} = {column} - ?
                        WHERE employee_id = ?
                        AND {column} >= ?
                        """,
                        (
                            current["requested_days"],
                            current["employee_id"],
                            current["requested_days"]
                        )
                    )

                    if cursor.rowcount != 1:
                        raise RuntimeError(
                            "Balance update failed."
                        )

                    new_status = "approved"

                else:
                    new_status = "rejected"

                # Update application status
                cursor.execute(
                    """
                    UPDATE leave_requests
                    SET status = ?
                    WHERE request_id = ?
                    AND status = 'pending'
                    """,
                    (
                        new_status,
                        current["request_id"]
                    )
                )

                if cursor.rowcount != 1:
                    raise RuntimeError(
                        "Status update failed."
                    )

                result = {
                    "ok": True,
                    "request_id": current["request_id"],
                    "employee_name": current["employee_name"],
                    "status": new_status,
                    "remaining_balance": current["balance_after"],
                    "message": f"Leave application {new_status}."
                }

            # Transaction committed successfully
            return result

    except (sqlite3.Error, RuntimeError):

        # Transaction rolls back on failure
        return {
            "ok": False,
            "message": "Review could not be completed. Check request status before retrying."
        }


# Independent testing
if __name__ == "__main__":

    print("\nSaathi Manager Review System")

    user_id = input("Reviewer ID: ").strip()

    request_id = input("Request ID: ").strip()

    decision = input(
        "Decision (approve/reject): "
    ).strip().lower()

    preview = prepare_leave_review(
        user_id,
        request_id,
        decision
    )

    print("\nReview Preview")

    print(json.dumps(preview, indent=4))

    if preview["ok"]:

        confirmation = input(
            "\nConfirm decision? (yes/no): "
        ).strip().lower()

        result = submit_leave_review(
            user_id,
            preview,
            confirmed=(confirmation == "yes")
        )

        print("\nFinal result:")

        print(json.dumps(result, indent=4))
