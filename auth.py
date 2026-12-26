import argparse
import hashlib
import hmac
import secrets
import sqlite3

from getpass import getpass
from pathlib import Path

from login_throttle import login_throttle
from audit_logger import audit_logger, valid_employee_id


# Database configuration
BASE_DIR = Path(__file__).resolve().parent

COMPANY_DB = BASE_DIR / "company.db"
AUTH_DB = BASE_DIR / "auth.db"


# Password security configuration
MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 128

SCRYPT_N = 2 ** 17
SCRYPT_R = 8
SCRYPT_P = 1

SALT_LENGTH = 16
HASH_LENGTH = 32
SCRYPT_MAXMEM = 256 * 1024 * 1024

MAX_LOGIN_ATTEMPTS = 3


def init_auth_db():

    conn = sqlite3.connect(str(AUTH_DB))

    try:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS credentials (
                employee_id TEXT PRIMARY KEY,
                salt BLOB NOT NULL,
                password_hash BLOB NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.commit()

    finally:

        conn.close()


# Compatibility alias for database initialization
initialize_auth_db = init_auth_db


def get_employee(employee_id):

    if not isinstance(employee_id, str):
        return None

    employee_id = employee_id.strip().upper()

    if not employee_id:
        return None

    conn = sqlite3.connect(
        COMPANY_DB.as_uri() + "?mode=ro",
        uri=True
    )

    conn.row_factory = sqlite3.Row

    try:

        employee = conn.execute("""
            SELECT
                employee_id,
                name,
                role
            FROM employees
            WHERE employee_id = ?
        """, (employee_id,)).fetchone()

        if employee is None:
            return None

        return dict(employee)

    finally:

        conn.close()


def hash_password(password, salt):

    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=SCRYPT_MAXMEM,
        dklen=HASH_LENGTH
    )


def setup_account(employee_id):

    init_auth_db()

    employee_id = employee_id.strip().upper()

    employee = get_employee(employee_id)

    if employee is None:

        print("Employee not found.")
        return

    conn = sqlite3.connect(str(AUTH_DB))

    try:

        existing = conn.execute("""
            SELECT employee_id
            FROM credentials
            WHERE employee_id = ?
        """, (employee_id,)).fetchone()

        if existing:

            print("Account already exists.")
            return

        print(f"\nCreating account for {employee['name']}")

        print(f"Employee ID: {employee_id}")

        password = getpass("Create password: ")

        confirm_password = getpass("Confirm password: ")

        if password != confirm_password:

            print("Passwords do not match.")
            return

        if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:

            print(
                f"Password must contain between "
                f"{MIN_PASSWORD_LENGTH} and "
                f"{MAX_PASSWORD_LENGTH} characters."
            )

            return

        # Generate cryptographically secure random salt
        salt = secrets.token_bytes(SALT_LENGTH)

        # Generate password hash
        password_hash = hash_password(
            password,
            salt
        )

        try:

            conn.execute("""
                INSERT INTO credentials (
                    employee_id,
                    salt,
                    password_hash,
                    created_at
                )
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            """, (
                employee_id,
                salt,
                password_hash
            ))

            conn.commit()

            print("Account created successfully.")

        except sqlite3.IntegrityError:

            conn.rollback()

            print("Account already exists.")

    finally:

        conn.close()


def _verify_credentials(employee_id, password):

    init_auth_db()

    employee_id = employee_id.strip().upper()

    valid_password_input = (
        isinstance(password, str)
        and 1 <= len(password) <= MAX_PASSWORD_LENGTH
    )

    candidate_password = (
        password
        if valid_password_input
        else ""
    )

    # Retrieve employee account information
    employee = get_employee(employee_id)

    conn = sqlite3.connect(str(AUTH_DB))

    conn.row_factory = sqlite3.Row

    try:

        credentials = conn.execute("""
            SELECT
                salt,
                password_hash
            FROM credentials
            WHERE employee_id = ?
        """, (employee_id,)).fetchone()

    finally:

        conn.close()

    # Dummy values for missing accounts
    salt = b"\x00" * SALT_LENGTH
    stored_hash = b"\x00" * HASH_LENGTH

    valid_credentials = False

    if credentials is not None:

        actual_salt = credentials["salt"]
        actual_hash = credentials["password_hash"]

        if (
            isinstance(actual_salt, bytes)
            and isinstance(actual_hash, bytes)
            and len(actual_salt) == SALT_LENGTH
            and len(actual_hash) == HASH_LENGTH
        ):

            salt = actual_salt
            stored_hash = actual_hash

            valid_credentials = True

    # Perform password hashing
    calculated_hash = hash_password(
        candidate_password,
        salt
    )

    # Timing-resistant hash comparison
    password_matches = hmac.compare_digest(
        calculated_hash,
        stored_hash
    )

    if (
        employee is not None
        and valid_credentials
        and valid_password_input
        and password_matches
    ):

        return employee

    return None


# NEW: Persistent login-throttling wrapper
def verify_login(employee_id, password):

    # Perform throttled password verification
    result = login_throttle.authenticate(
        employee_id,
        password,
        _verify_credentials
    )

    # Successful credential verification
    if result["ok"]:

        user = result["user"]

        event_id = audit_logger.record(
            event_type="LOGIN",
            outcome="success",
            actor_id=user["employee_id"],
            actor_role=user["role"]
        )

        # Do not allow unaudited successful authentication
        if event_id is None:
            return None

        return user

    # Failed or blocked authentication
    subject_id = None

    if isinstance(employee_id, str):

        normalized_id = employee_id.strip().upper()

        if valid_employee_id(normalized_id):
            subject_id = normalized_id

    reason = result["reason"]

    if reason == "temporarily_throttled":

        outcome = "blocked"
        audit_reason = "temporarily_throttled"

    elif reason == "invalid_credentials":

        outcome = "denied"
        audit_reason = "invalid_credentials"

    else:

        outcome = "failed"
        audit_reason = "security_service_unavailable"

    audit_logger.record(
        event_type="LOGIN",
        outcome=outcome,
        subject_id=subject_id,
        reason=audit_reason
    )

    return None


def login():

    print("\nSaathi Enterprise Login")

    for attempt in range(MAX_LOGIN_ATTEMPTS):

        employee_id = input("Employee ID: ").strip().upper()

        password = getpass("Password: ")

        user = verify_login(
            employee_id,
            password
        )

        if user is not None:

            print("\nLogin successful!")

            print(f"Employee: {user['name']}")
            print(f"Role: {user['role']}")

            return user

        # Generic failure message
        print("Invalid employee ID or password.")

        remaining = MAX_LOGIN_ATTEMPTS - attempt - 1

        if remaining > 0:

            print(f"Attempts remaining: {remaining}")

    print("\nLogin failed.")

    return None


if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Saathi Enterprise Authentication"
    )

    parser.add_argument(
        "--setup",
        metavar="EMPLOYEE_ID",
        help="Create an account for an existing employee"
    )

    args = parser.parse_args()

    if args.setup:

        setup_account(args.setup)

    else:

        login()