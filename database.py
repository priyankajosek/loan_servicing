"""
Database setup for Pankh Finance Ltd (a made-up NBFC).

Run this file once to create loans.db with sample data:
    python database.py
"""

import sqlite3
from datetime import date
from pathlib import Path

# Absolute path so the same database is used whatever folder you run from
DB_PATH = Path(__file__).resolve().parent / "loans.db"
TODAY = date.today()


def get_connection():
    """Open a connection where rows behave like dicts (row["name"])."""
    conn = sqlite3.connect(DB_PATH)
    # Without this, rows come back as plain tuples and you'd write row[1] instead of row["name"].
    # It also lets us do dict(row), which is how rows are turned into Pydantic models.
    conn.row_factory = sqlite3.Row
    # SQLite ignores REFERENCES (foreign keys) unless this is switched on for each connection
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# ---------------------------------------------------------------- tables
#
#   customers 1 ──< loans 1 ──< emi_schedule
#   (one customer has many loans, one loan has many EMI rows)
#
# Dates are stored as TEXT in YYYY-MM-DD format - SQLite has no DATE type, and this
# format sorts and compares correctly as text (e.g. due_date < '2026-12-08').

def create_tables(conn):
    # IF NOT EXISTS makes this safe to run every time the app starts
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS customers (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL,
        phone       TEXT NOT NULL UNIQUE,
        email       TEXT,
        pan         TEXT NOT NULL UNIQUE,
        city        TEXT
    );

    CREATE TABLE IF NOT EXISTS loans (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        loan_number     TEXT NOT NULL UNIQUE,
        customer_id     INTEGER NOT NULL REFERENCES customers(id),
        loan_type       TEXT NOT NULL,      -- Personal, Two-Wheeler, Business ...
        principal       REAL NOT NULL,      -- amount disbursed
        interest_rate   REAL NOT NULL,      -- annual %, reducing balance
        tenure_months   INTEGER NOT NULL,
        emi_amount      REAL NOT NULL,
        disbursed_on    TEXT NOT NULL,      -- YYYY-MM-DD
        status          TEXT NOT NULL       -- ACTIVE / CLOSED
    );

    CREATE TABLE IF NOT EXISTS emi_schedule (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        loan_id         INTEGER NOT NULL REFERENCES loans(id),
        installment_no  INTEGER NOT NULL,
        due_date        TEXT NOT NULL,
        emi_amount      REAL NOT NULL,
        principal_part  REAL NOT NULL,
        interest_part   REAL NOT NULL,
        balance_after   REAL NOT NULL,      -- outstanding principal after this EMI
        status          TEXT NOT NULL,      -- PAID / DUE / OVERDUE
        paid_on         TEXT                -- NULL if not paid
    );
    """)


# ---------------------------------------------------------------- loan maths

def calculate_emi(principal, annual_rate, months):
    """Standard reducing-balance EMI formula: P*r*(1+r)^n / ((1+r)^n - 1)."""
    r = annual_rate / 12 / 100   # monthly interest rate as a fraction, e.g. 12% p.a. -> 0.01
    emi = principal * r * (1 + r) ** months / ((1 + r) ** months - 1)
    return round(emi, 2)


def add_months(d, months):
    """Same day-of-month, `months` later (capped at 28 to stay valid)."""
    # Work in 0-based months so // and % roll over into the next year correctly,
    # e.g. November (10) + 3 months = 13 -> year + 1, month 1 (February)
    month = d.month - 1 + months
    year = d.year + month // 12
    month = month % 12 + 1
    # Day 28 exists in every month, so a loan disbursed on the 31st won't crash in February
    return date(year, month, min(d.day, 28))


def build_schedule(principal, annual_rate, months, first_due):
    """Return a list of dicts, one per EMI, splitting interest and principal."""
    r = annual_rate / 12 / 100
    emi = calculate_emi(principal, annual_rate, months)
    balance = principal
    rows = []
    for n in range(1, months + 1):
        # "Reducing balance": interest is charged only on the principal still unpaid,
        # so early EMIs are mostly interest and later EMIs are mostly principal
        interest = round(balance * r, 2)
        principal_part = round(emi - interest, 2)
        if n == months:                       # last EMI clears any rounding left
            principal_part = round(balance, 2)
        balance = round(balance - principal_part, 2)
        rows.append({
            "installment_no": n,
            "due_date": add_months(first_due, n - 1),
            "emi_amount": round(principal_part + interest, 2),
            "principal_part": principal_part,
            "interest_part": interest,
            "balance_after": max(balance, 0),
        })
    return rows


# ---------------------------------------------------------------- sample data

CUSTOMERS = [
    # name,            phone,        email,                 PAN,          city
    ("Ravi Kumar",     "9876543210", "ravi.k@example.com",  "ABCPK1234F", "Bengaluru"),
    ("Anita Sharma",   "9123456780", "anita.s@example.com", "BCDPS5678G", "Pune"),
    ("Mohammed Irfan", "9988776655", "irfan.m@example.com", "CDEPI9012H", "Hyderabad"),
]

# `customer` is the customer's id - the position in CUSTOMERS above (1 = Ravi, 2 = Anita, 3 = Mohammed).
# `missed_emis` = how many of the most recent past-due EMIs to leave unpaid (OVERDUE) for testing.
LOANS = [
    # loan_no,       customer, type,          principal, rate, months, disbursed,         missed_emis
    ("PFL-PL-1001", 1, "Personal",       300000, 14.5, 36, date(2025, 3, 5),  0),
    ("PFL-TW-1002", 1, "Two-Wheeler",     90000, 11.0, 12, date(2025, 1, 10), 0),  # fully repaid
    ("PFL-BL-1003", 2, "Business",       800000, 16.0, 48, date(2025, 8, 15), 2),  # 2 EMIs overdue
    ("PFL-PL-1004", 3, "Personal",       150000, 15.0, 24, date(2026, 6, 20), 0),
]


def seed_data(conn):
    """Insert the sample customers, loans and EMI schedules (only into an empty database)."""
    # Don't insert the sample data twice. To start fresh, delete loans.db and run again.
    if conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] > 0:
        print("Data already present - skipping seed.")
        return

    conn.executemany(
        "INSERT INTO customers (name, phone, email, pan, city) VALUES (?, ?, ?, ?, ?)",
        CUSTOMERS,
    )

    for loan_no, cust_id, loan_type, principal, rate, months, disbursed, missed in LOANS:
        # First EMI is due one month after disbursal
        schedule = build_schedule(principal, rate, months, add_months(disbursed, 1))

        # EMIs due on or before today are PAID, except the last `missed` ones (OVERDUE)
        past_due = [row for row in schedule if row["due_date"] <= TODAY]
        overdue_from = len(past_due) - missed
        for i, row in enumerate(schedule):
            if row["due_date"] > TODAY:
                row["status"], row["paid_on"] = "DUE", None
            elif i >= overdue_from:
                row["status"], row["paid_on"] = "OVERDUE", None
            else:
                row["status"], row["paid_on"] = "PAID", row["due_date"].isoformat()

        status = "CLOSED" if all(r["status"] == "PAID" for r in schedule) else "ACTIVE"

        # The "?" placeholders let sqlite3 insert the values safely (no SQL injection).
        # Never build SQL with f-strings from user input.
        cur = conn.execute(
            """INSERT INTO loans (loan_number, customer_id, loan_type, principal,
               interest_rate, tenure_months, emi_amount, disbursed_on, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (loan_no, cust_id, loan_type, principal, rate, months,
             calculate_emi(principal, rate, months), disbursed.isoformat(), status),
        )
        loan_id = cur.lastrowid   # the id SQLite just gave the new loan row

        # executemany = run the same INSERT once for each EMI row in the list
        conn.executemany(
            """INSERT INTO emi_schedule (loan_id, installment_no, due_date, emi_amount,
               principal_part, interest_part, balance_after, status, paid_on)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [(loan_id, r["installment_no"], r["due_date"].isoformat(), r["emi_amount"],
              r["principal_part"], r["interest_part"], r["balance_after"],
              r["status"], r["paid_on"]) for r in schedule],
        )

    conn.commit()   # nothing is saved to the file until commit()
    print("Sample data inserted.")


def init_db():
    conn = get_connection()
    create_tables(conn)
    seed_data(conn)
    conn.close()


if __name__ == "__main__":
    init_db()
