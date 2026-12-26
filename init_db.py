import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "company.db"

conn = sqlite3.connect(DB_PATH)
conn.execute("PRAGMA foreign_keys = ON")

cursor = conn.cursor()

# Create employee table
cursor.execute("""
CREATE TABLE IF NOT EXISTS employees (
    employee_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    department TEXT NOT NULL,
    role TEXT NOT NULL,
    manager_id TEXT,
    FOREIGN KEY (manager_id)
        REFERENCES employees(employee_id)
)
""")

# Create leave balance table
cursor.execute("""
CREATE TABLE IF NOT EXISTS leave_balances (
    employee_id TEXT PRIMARY KEY,
    annual_leave INTEGER NOT NULL CHECK (annual_leave >= 0),
    sick_leave INTEGER NOT NULL CHECK (sick_leave >= 0),
    FOREIGN KEY (employee_id)
        REFERENCES employees(employee_id)
)
""")

# Sample employees - fictional data
employees = [
    ("EMP003", "Priya", "IT", "manager", None),
    ("EMP004", "Arjun", "HR", "hr", None),
    ("EMP001", "Alex", "IT", "employee", "EMP003"),
    ("EMP002", "Meera", "IT", "employee", "EMP003"),
    ("EMP005", "David", "IT", "employee", "EMP003")
]

cursor.executemany("""
INSERT OR IGNORE INTO employees
VALUES (?, ?, ?, ?, ?)
""", employees)

# Sample leave balances
leave_balances = [
    ("EMP001", 12, 8),
    ("EMP002", 15, 6),
    ("EMP003", 10, 7),
    ("EMP004", 18, 9),
    ("EMP005", 7, 4)
]

cursor.executemany("""
INSERT OR IGNORE INTO leave_balances
VALUES (?, ?, ?)
""", leave_balances)

conn.commit()
conn.close()

print("Company database created successfully!")
print("5 sample employees and leave records seeded.")