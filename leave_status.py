
import sqlite3
import json
from pathlib import Path
from contextlib import closing


DB_PATH = Path(__file__).resolve().parent / "company.db"


def list_leave_requests(user_id, target_id=None):

    # Default to the current employee
    if target_id is None:
        target_id = user_id

    # Open database in read-only mode
    with closing(sqlite3.connect(
        DB_PATH.as_uri() + "?mode=ro",
        uri=True
    )) as conn:

        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        # Step 1: Identify the requesting user
        cursor.execute(
            """
            SELECT employee_id, role
            FROM employees
            WHERE employee_id = ?
            """,
            (user_id,)
        )

        user = cursor.fetchone()

        if user is None:
            return {
                "ok": False,
                "error": "Invalid user."
            }

        # Step 2: Identify the target employee
        cursor.execute(
            """
            SELECT employee_id, name, manager_id
            FROM employees
            WHERE employee_id = ?
            """,
            (target_id,)
        )

        target = cursor.fetchone()

        if target is None:
            return {
                "ok": False,
                "error": "Access denied."
            }

        # Step 3: Verify permissions
        allowed = (
            user_id == target_id

            or user["role"] == "hr"

            or (
                user["role"] == "manager"
                and target["manager_id"] == user_id
            )
        )

        if not allowed:
            return {
                "ok": False,
                "error": "Access denied."
            }

        # Step 4: Retrieve leave requests
        cursor.execute(
            """
            SELECT request_id,
                   leave_type,
                   start_date,
                   end_date,
                   days,
                   status,
                   created_at
            FROM leave_requests
            WHERE employee_id = ?
            ORDER BY created_at DESC, request_id
            """,
            (target_id,)
        )

        requests = [
            dict(row) for row in cursor.fetchall()
        ]

        # Step 5: Return structured results
        return {
            "ok": True,
            "employee_id": target_id,
            "employee_name": target["name"],
            "total_requests": len(requests),
            "requests": requests
        }


# Independent testing
if __name__ == "__main__":

    print("\nTest 1: Employee checks own requests")

    print(json.dumps(
        list_leave_requests("EMP001"),
        indent=4
    ))

    print("\nTest 2: Employee checks another employee")

    print(list_leave_requests("EMP001", "EMP002"))

    print("\nTest 3: Manager checks team member")

    print(json.dumps(
        list_leave_requests("EMP003", "EMP001"),
        indent=4
    ))

    print("\nTest 4: HR checks employee")

    print(json.dumps(
        list_leave_requests("EMP004", "EMP001"),
        indent=4
    ))

    print("\nTest 5: Manager checks outside their team")

    print(list_leave_requests("EMP003", "EMP004"))
