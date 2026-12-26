import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "company.db"


def get_leave_balance(user_id, target_id=None):

    # Default to the requesting user's own record
    if target_id is None:
        target_id = user_id

    # Open database in read-only mode
    conn = sqlite3.connect(
        DB_PATH.as_uri() + "?mode=ro",
        uri=True
    )

    conn.row_factory = sqlite3.Row

    try:

        cursor = conn.cursor()

        # Verify the requesting user
        cursor.execute("""
            SELECT employee_id, role
            FROM employees
            WHERE employee_id = ?
        """, (user_id,))

        user = cursor.fetchone()

        if user is None:
            return {
                "ok": False,
                "error": "Invalid user."
            }

        # Retrieve the requested employee
        cursor.execute("""
            SELECT employee_id, name, manager_id
            FROM employees
            WHERE employee_id = ?
        """, (target_id,))

        target = cursor.fetchone()

        if target is None:
            return {
                "ok": False,
                "error": "Record unavailable or access denied."
            }

        # Role-based authorization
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

        # Retrieve the authorized leave balance
        cursor.execute("""
            SELECT annual_leave, sick_leave
            FROM leave_balances
            WHERE employee_id = ?
        """, (target_id,))

        leave = cursor.fetchone()

        if leave is None:
            return {
                "ok": False,
                "error": "Leave record unavailable."
            }

        return {
            "ok": True,
            "employee_id": target_id,
            "name": target["name"],
            "annual_leave": leave["annual_leave"],
            "sick_leave": leave["sick_leave"]
        }

    finally:
        conn.close()


if __name__ == "__main__":

    print("Test 1: Employee checks own leave")
    print(get_leave_balance("EMP001"))

    print("\nTest 2: Employee checks another employee")
    print(get_leave_balance("EMP001", "EMP002"))

    print("\nTest 3: Manager checks team member")
    print(get_leave_balance("EMP003", "EMP002"))

    print("\nTest 4: HR checks employee")
    print(get_leave_balance("EMP004", "EMP005"))