"""Loan business logic. Every function takes customer_id so a customer
can only ever see or pay their own loans. No FastAPI code here.

Functions return Pydantic models from schemas/ - SQLite rows are turned
into models with Model(**dict(row)).
"""

from datetime import date

from database import get_connection
from schemas.customer import Customer
from schemas.loan import EmiInstallment, LoanSummary, OverdueEmi, PaymentResult


class NotFoundError(Exception):
    pass


class PaymentError(Exception):
    pass


def refresh_overdue_status(conn):
    """Any EMI still DUE whose due date has passed becomes OVERDUE."""
    conn.execute(
        "UPDATE emi_schedule SET status = 'OVERDUE' WHERE status = 'DUE' AND due_date < ?",
        (date.today().isoformat(),),
    )
    conn.commit()


def get_customer(customer_id) -> Customer:
    conn = get_connection()
    row = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    conn.close()
    if not row:
        raise NotFoundError("Customer not found")
    return Customer(**dict(row))


def _get_loan_row(conn, customer_id, loan_number):
    row = conn.execute(
        "SELECT * FROM loans WHERE loan_number = ? AND customer_id = ?",
        (loan_number, customer_id),
    ).fetchone()
    if not row:
        raise NotFoundError(f"Loan {loan_number} not found")
    return row


def _loan_summary(conn, loan) -> LoanSummary:
    """Loan details plus paid / outstanding / overdue figures."""
    stats = conn.execute(
        """SELECT
             COALESCE(SUM(status = 'PAID'), 0)                       AS emis_paid,
             COALESCE(SUM(status = 'OVERDUE'), 0)                    AS emis_overdue,
             COALESCE(SUM(status = 'DUE'), 0)                        AS emis_remaining,
             ROUND(COALESCE(SUM(CASE WHEN status = 'OVERDUE' THEN emi_amount END), 0), 2)
                                                                     AS overdue_amount,
             ROUND(COALESCE(SUM(CASE WHEN status != 'PAID' THEN principal_part END), 0), 2)
                                                                     AS outstanding_principal,
             MIN(CASE WHEN status != 'PAID' THEN due_date END)       AS next_due_date
           FROM emi_schedule WHERE loan_id = ?""",
        (loan["id"],),
    ).fetchone()
    # Combine the loan row and the stats row; Pydantic ignores the extra "id" column
    return LoanSummary(**dict(loan), **dict(stats))


def list_loans(customer_id) -> list[LoanSummary]:
    conn = get_connection()
    refresh_overdue_status(conn)
    loans = conn.execute(
        "SELECT * FROM loans WHERE customer_id = ? ORDER BY disbursed_on", (customer_id,)
    ).fetchall()
    result = [_loan_summary(conn, loan) for loan in loans]
    conn.close()
    return result


def get_loan(customer_id, loan_number) -> LoanSummary:
    conn = get_connection()
    refresh_overdue_status(conn)
    try:
        return _loan_summary(conn, _get_loan_row(conn, customer_id, loan_number))
    finally:
        conn.close()


def get_schedule(customer_id, loan_number, status=None) -> list[EmiInstallment]:
    """Full EMI schedule, optionally filtered by status (PAID / DUE / OVERDUE)."""
    conn = get_connection()
    refresh_overdue_status(conn)
    try:
        loan = _get_loan_row(conn, customer_id, loan_number)
        sql = """SELECT installment_no, due_date, emi_amount, principal_part,
                        interest_part, balance_after, status, paid_on
                 FROM emi_schedule WHERE loan_id = ?"""
        params = [loan["id"]]
        if status:
            sql += " AND status = ?"
            params.append(status.upper())
        rows = conn.execute(sql + " ORDER BY installment_no", params).fetchall()
        return [EmiInstallment(**dict(r)) for r in rows]
    finally:
        conn.close()


def get_overdues(customer_id) -> list[OverdueEmi]:
    """All overdue EMIs across the customer's loans."""
    conn = get_connection()
    refresh_overdue_status(conn)
    rows = conn.execute(
        """SELECT l.loan_number, e.installment_no, e.due_date, e.emi_amount,
                  CAST(julianday('now') - julianday(e.due_date) AS INTEGER) AS days_past_due
           FROM emi_schedule e JOIN loans l ON l.id = e.loan_id
           WHERE l.customer_id = ? AND e.status = 'OVERDUE'
           ORDER BY e.due_date""",
        (customer_id,),
    ).fetchall()
    conn.close()
    return [OverdueEmi(**dict(r)) for r in rows]


def pay_next_emi(customer_id, loan_number, amount) -> PaymentResult:
    """Pay the oldest unpaid EMI. The amount must match that EMI exactly."""
    conn = get_connection()
    refresh_overdue_status(conn)
    try:
        loan = _get_loan_row(conn, customer_id, loan_number)
        if loan["status"] == "CLOSED":
            raise PaymentError("This loan is already closed")

        emi = conn.execute(
            """SELECT * FROM emi_schedule WHERE loan_id = ? AND status != 'PAID'
               ORDER BY installment_no LIMIT 1""",
            (loan["id"],),
        ).fetchone()
        if round(amount, 2) != round(emi["emi_amount"], 2):
            raise PaymentError(f"Amount must be exactly {emi['emi_amount']} for EMI #{emi['installment_no']}")

        today = date.today()
        conn.execute(
            "UPDATE emi_schedule SET status = 'PAID', paid_on = ? WHERE id = ?",
            (today.isoformat(), emi["id"]),
        )

        remaining = conn.execute(
            "SELECT COUNT(*) FROM emi_schedule WHERE loan_id = ? AND status != 'PAID'", (loan["id"],)
        ).fetchone()[0]
        if remaining == 0:
            conn.execute("UPDATE loans SET status = 'CLOSED' WHERE id = ?", (loan["id"],))
        conn.commit()

        return PaymentResult(
            message=f"EMI #{emi['installment_no']} of {emi['emi_amount']} paid successfully",
            paid_on=today,
            loan=_loan_summary(conn, _get_loan_row(conn, customer_id, loan_number)),
        )
    finally:
        conn.close()
