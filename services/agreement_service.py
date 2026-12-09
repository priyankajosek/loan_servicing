"""
Creates loan agreement PDFs for Pankh Finance Ltd and saves them in agreements/.

Generate PDFs for every loan:
    python -m services.agreement_service
"""
from datetime import date
from pathlib import Path

from fpdf import FPDF, XPos, YPos

from database import build_schedule, add_months, get_connection

# Absolute path (project root / agreements) so it works from any working directory
AGREEMENTS_DIR = Path(__file__).resolve().parent.parent / "agreements"

COMPANY = {
    "name": "Pankh Finance Ltd",
    "address": "4th Floor, Garuda Towers, MG Road, Bengaluru 560001, Karnataka",
    "cin": "U65999KA2019PLC000123",
    "rbi_reg": "N-02.00999 (NBFC - Investment and Credit Company)",
    "phone": "1800-200-7265",
    "email": "care@pankhfinance.example",
    "gro_name": "Ms. Kavita Rao",
    "gro_email": "grievance@pankhfinance.example",
    "pno_email": "nodalofficer@pankhfinance.example",
}

GST_RATE = 18  # % on fees and charges

# Terms that differ by loan type
LOAN_TERMS = {
    "Personal": {
        "purpose": "personal use (non-business purposes)",
        "security": "Unsecured. No collateral or guarantee is required.",
        "processing_fee_pct": 2.0,
        "foreclosure_lock_in": 6,
        "foreclosure_pct": 4.0,
    },
    "Two-Wheeler": {
        "purpose": "purchase of a new two-wheeler vehicle",
        "security": "Hypothecation of the two-wheeler purchased with the Loan in favour "
                    "of the Lender. The hypothecation will be noted on the Registration "
                    "Certificate (RC) and removed after full repayment.",
        "processing_fee_pct": 1.5,
        "foreclosure_lock_in": 6,
        "foreclosure_pct": 3.0,
    },
    "Business": {
        "purpose": "working capital and business expansion of the Borrower's business",
        "security": "Unsecured. No collateral is required.",
        "processing_fee_pct": 2.5,
        "foreclosure_lock_in": 12,
        "foreclosure_pct": 5.0,
    },
}


# RBI requires vehicle loan agreements to have a repossession clause covering notice,
# procedure, a final chance to repay, and sale (RBC Directions 2025, paras 26-27)
VEHICLE_REPOSSESSION_CLAUSE = (
    "Repossession: If the Borrower fails to pay 3 or more consecutive EMIs, the Lender may "
    "repossess the vehicle after giving 15 days' written notice. The notice period may be "
    "waived only if there is a real risk of the vehicle being sold, hidden or damaged. "
    "Repossession will be done only by authorised staff or agents carrying an authorisation "
    "letter and ID card; the local police station will be informed and an inventory of the "
    "vehicle will be given to the Borrower. After repossession, the Borrower will get a final "
    "chance of 7 days to pay the overdue amount and repossession costs, after which the vehicle "
    "will be returned. If not paid, the vehicle will be sold by public auction at a fair "
    "valuation, and any amount left over after clearing the loan will be refunded to the Borrower."
)


# ---------------------------------------------------------------- helpers

def rs(amount):
    """Format money Indian style: 1234567.5 -> 'Rs. 12,34,567.50'.
    ("Rs." because the built-in PDF fonts can't draw the rupee sign.)"""
    whole, paise = f"{amount:.2f}".split(".")
    # Indian grouping: the last 3 digits together, then groups of 2 (lakh, crore...)
    last3, rest = whole[-3:], whole[:-3]
    groups = []
    while rest:
        groups.insert(0, rest[-2:])
        rest = rest[:-2]
    return "Rs. " + ",".join(groups + [last3]) + "." + paise


def fmt_date(iso_or_date):
    d = date.fromisoformat(iso_or_date) if isinstance(iso_or_date, str) else iso_or_date
    return d.strftime("%d %b %Y")


def calculate_apr(net_amount, emi, months):
    """Annual Percentage Rate: the yearly rate at which the EMIs repay the amount
    actually received (loan minus fees). Found by trial (bisection)."""
    # Today's value of all future EMIs at monthly rate r. A higher r gives a lower value.
    def present_value(r):
        return emi * (1 - (1 + r) ** -months) / r

    # There's no direct formula for r, so we guess: try the middle of [low, high], then
    # keep whichever half contains the answer. After 100 halvings it's very precise.
    low, high = 0.000001, 1.0
    for _ in range(100):
        mid = (low + high) / 2
        if present_value(mid) > net_amount:
            low = mid
        else:
            high = mid
    return round(mid * 12 * 100, 2)


def get_loan_with_customer(loan_number):
    conn = get_connection()
    row = conn.execute(
        """SELECT l.*, c.name, c.phone, c.email, c.pan, c.city
           FROM loans l JOIN customers c ON c.id = l.customer_id
           WHERE l.loan_number = ?""",
        (loan_number,),
    ).fetchone()
    conn.close()
    if not row:
        raise ValueError(f"Loan {loan_number} not found")
    return dict(row)


def _loan_figures(loan, terms):
    """Figures shared by the PDF and the text version of the agreement."""
    disbursed = date.fromisoformat(loan["disbursed_on"])
    fee = round(loan["principal"] * terms["processing_fee_pct"] / 100 * (1 + GST_RATE / 100), 2)
    return {
        "disbursed": disbursed,
        "first_emi_date": add_months(disbursed, 1),
        "fee": fee,
        "apr": calculate_apr(loan["principal"] - fee, loan["emi_amount"], loan["tenure_months"]),
        "total_interest": round(loan["emi_amount"] * loan["tenure_months"] - loan["principal"], 2),
    }


# ---------------------------------------------------------------- clauses

def build_clauses(loan, terms, fee, first_emi_date):
    """The 16 terms and conditions as (title, text) pairs, with this loan's numbers
    filled in. Used by BOTH the PDF and get_agreement_text(), so they always match.
    The wording follows the RBI rules in rbi_docs/ (paragraph numbers in the summary)."""
    gst = GST_RATE
    return [
        ("1. Definitions",
         "In this Agreement, 'Lender' means Pankh Finance Ltd; 'Borrower' means the person named "
         "in the Loan Details; 'Loan' means the amount sanctioned under this Agreement; 'EMI' means "
         "the Equated Monthly Instalment of principal and interest; 'Due Date' means the date each "
         "EMI is payable; 'KFS' means the Key Facts Statement given to the Borrower before signing."),

        ("2. Loan and Disbursal",
         f"The Lender agrees to lend {rs(loan['principal'])} to the Borrower for {terms['purpose']}. "
         f"The Loan is disbursed on {fmt_date(loan['disbursed_on'])} to the Borrower's bank account "
         f"after deducting the processing fee of {rs(fee)} (including GST). The Borrower shall use "
         "the Loan only for the stated purpose."),

        ("3. Interest",
         f"Interest is charged at a fixed rate of {loan['interest_rate']}% per annum on a reducing "
         "balance basis, calculated monthly on the outstanding principal. The rate stays the same for "
         "the full tenure. Interest is charged only from the date of actual disbursal. The Annual "
         "Percentage Rate (APR), which includes the processing fee, is shown in the Loan Details."),

        ("4. Repayment",
         f"The Borrower shall repay the Loan in {loan['tenure_months']} EMIs of "
         f"{rs(loan['emi_amount'])} each. The first EMI is due on {fmt_date(first_emi_date)} and "
         "later EMIs fall due on the same day of each following month, as per the Repayment Schedule "
         "in Annexure A. EMIs are collected by NACH auto-debit from the Borrower's bank account. Each "
         "payment is applied first to overdue charges, then to overdue interest, then to overdue "
         "principal, and then to the current EMI."),

        ("5. Penal Charges and Other Charges",
         "If an EMI is not paid on its Due Date, a penal charge of 2% per month on the overdue EMI "
         "amount is levied for the period of delay. As required by the RBI (NBFC - Responsible "
         "Business Conduct) Directions, 2025, penal charges are not added to the rate of interest, "
         "no interest is charged on them, and they are not compounded. Interest on an unpaid EMI "
         "continues only at the contracted rate of interest. An EMI or NACH "
         f"bounce charge of Rs. 500 plus GST at {gst}% applies for each dishonoured payment. "
         "No other charges may be levied unless they are listed in the KFS."),

        ("6. Prepayment and Foreclosure",
         f"The Borrower may close the Loan early (foreclosure) after paying at least "
         f"{terms['foreclosure_lock_in']} EMIs. A foreclosure charge of "
         f"{terms['foreclosure_pct']}% of the amount prepaid (the outstanding principal) plus GST "
         f"at {gst}% applies, "
         "since this is a fixed-rate loan. Part-prepayment of up to 25% of the outstanding principal "
         "is allowed once per financial year without any charge; the Borrower may choose to reduce "
         "either the EMI or the remaining tenure. As per RBI rules, no foreclosure or prepayment "
         "charges apply to floating-rate term loans taken by individuals for non-business purposes."),

        ("7. Cooling-off Period",
         "The Borrower may cancel this Loan within 3 days of disbursal by repaying the principal and "
         "the interest for the days the Loan was used. No foreclosure or other penalty is charged "
         "during this cooling-off period. The processing fee is refundable during this period."),

        ("8. Security",
         terms["security"]
         + (" " + VEHICLE_REPOSSESSION_CLAUSE if loan["loan_type"] == "Two-Wheeler" else "")),

        ("9. Events of Default",
         "Each of the following is an Event of Default: (a) non-payment of any EMI or other amount on "
         "its Due Date; (b) any information given by the Borrower being false or misleading; "
         "(c) use of the Loan for a purpose other than the stated purpose; (d) insolvency of the "
         "Borrower; (e) breach of any other term of this Agreement."),

        ("10. Overdue Classification and Credit Reporting",
         "As per RBI norms, an overdue account is classified as SMA-0 (1-30 days overdue), SMA-1 "
         "(31-60 days) or SMA-2 (61-90 days). An account overdue for more than 90 days is classified "
         "as a Non-Performing Asset (NPA). Classification is done on a daily basis as part of the "
         "end-of-day process. The account is upgraded to 'standard' only after all overdue interest "
         "and principal is fully paid. The Lender reports repayment history to credit bureaus "
         "(CIBIL, Experian, Equifax, CRIF High Mark); delays will affect the Borrower's credit score."),

        ("11. Consequences of Default and Recovery",
         "On an Event of Default, the Lender may, after giving written notice, recall the entire "
         "outstanding amount. Recovery shall follow RBI's Fair Practices Code: the Borrower will be "
         "contacted only between 8:00 AM and 7:00 PM; recovery agents will carry an authorisation "
         "letter and ID card; the Lender and its agents will not use intimidation, harassment, "
         "abusive language, or contact the Borrower's family or friends to shame them. Details of "
         "the recovery agent will be shared with the Borrower before contact."),

        ("12. Key Facts Statement",
         "The Borrower has received and understood the Key Facts Statement, which lists the APR, all "
         "fees and charges, the repayment schedule, the cooling-off period and the grievance "
         "redressal details. Any fee or charge not mentioned in the KFS will not be charged."),

        ("13. Changes to Terms",
         "Any change to charges or terms will be communicated to the Borrower in writing at least "
         "30 days in advance and will apply only prospectively. Since the interest rate is fixed, "
         "it will not be changed during the tenure."),

        ("14. Release of Documents on Closure",
         "Within 30 days of full repayment, the Lender will issue a No Dues Certificate and release "
         "all original documents, and remove any charge or hypothecation registered. If the Lender "
         "delays beyond 30 days for reasons attributable to it, the Lender will pay the Borrower "
         "compensation of Rs. 5,000 per day of delay, as required by RBI."),

        ("15. Grievance Redressal",
         f"Complaints may be raised at {COMPANY['phone']} (toll free) or {COMPANY['email']}. If not "
         f"resolved within 7 days, the Borrower may escalate to the Grievance Redressal Officer, "
         f"{COMPANY['gro_name']} ({COMPANY['gro_email']}), or the Principal Nodal Officer "
         f"({COMPANY['pno_email']}). If the complaint is not resolved within 30 days, or the Borrower "
         "is not satisfied with the reply, the Borrower may complain to the RBI Ombudsman under the "
         "Reserve Bank - Integrated Ombudsman Scheme, at https://cms.rbi.org.in."),

        ("16. Governing Law",
         "This Agreement is governed by the laws of India. Courts at Bengaluru shall have "
         "jurisdiction, subject to the Borrower's right to approach the RBI Ombudsman."),
    ]


# ---------------------------------------------------------------- PDF

# fpdf2 calls header() and footer() automatically on every new page, so the company
# letterhead and page numbers appear on all pages without extra code.
class AgreementPDF(FPDF):
    def header(self):
        self.set_font("Helvetica", "B", 13)
        self.cell(0, 7, COMPANY["name"], align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font("Helvetica", "", 8)
        self.cell(0, 4, COMPANY["address"], align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.cell(0, 4, f"CIN: {COMPANY['cin']}  |  RBI Reg. No: {COMPANY['rbi_reg']}",
                  align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.line(10, self.get_y() + 2, 200, self.get_y() + 2)
        self.ln(5)

    def footer(self):
        self.set_y(-12)   # 12 mm from the bottom of the page
        self.set_font("Helvetica", "I", 8)
        # {nb} is replaced with the total page count when the PDF is saved (see alias_nb_pages)
        self.cell(0, 5, f"Page {self.page_no()}/{{nb}}  -  This is a sample document for a fictional NBFC.",
                  align="C")

    def heading(self, text):
        self.ln(2)
        self.set_font("Helvetica", "B", 10)
        self.cell(0, 6, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def paragraph(self, text, bold=False):
        self.set_font("Helvetica", "B" if bold else "", 9)
        # multi_cell wraps long text over several lines; width 0 = full page width
        self.multi_cell(0, 4.6, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def create_agreement_pdf(loan_number):
    """Build the agreement PDF for one loan and return its file path."""
    loan = get_loan_with_customer(loan_number)
    terms = LOAN_TERMS[loan["loan_type"]]
    f = _loan_figures(loan, terms)
    disbursed, first_emi_date, fee = f["disbursed"], f["first_emi_date"], f["fee"]
    apr, total_interest = f["apr"], f["total_interest"]

    pdf = AgreementPDF()
    pdf.alias_nb_pages()                            # enables {nb} (total pages) in the footer
    pdf.set_auto_page_break(auto=True, margin=15)   # start a new page automatically when full
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, f"{loan['loan_type'].upper()} LOAN AGREEMENT", align="C",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 5, f"Agreement No: {loan_number}    Date: {fmt_date(disbursed)}    "
                   f"Place: Bengaluru", align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)

    pdf.paragraph(
        f"This Loan Agreement is made between {COMPANY['name']}, a Non-Banking Financial Company "
        f"registered with the Reserve Bank of India, having its registered office at "
        f"{COMPANY['address']} (the 'Lender'), and {loan['name']} (the 'Borrower'). "
        "The Borrower and the Lender agree as follows:"
    )

    # Loan details table
    pdf.heading("Loan Details")
    pdf.set_font("Helvetica", "", 9)
    details = [
        ("Borrower name", loan["name"]),
        ("PAN", loan["pan"]),
        ("Mobile / Email", f"{loan['phone']} / {loan['email']}"),
        ("City", loan["city"]),
        ("Loan type", loan["loan_type"]),
        ("Loan amount sanctioned", rs(loan["principal"])),
        ("Processing fee (incl. GST)",
         f"{rs(fee)} ({terms['processing_fee_pct']}% + {GST_RATE}% GST)"),
        ("Net amount disbursed", rs(loan["principal"] - fee)),
        ("Rate of interest", f"{loan['interest_rate']}% p.a. fixed, reducing balance"),
        ("Annual Percentage Rate (APR)", f"{apr}% p.a."),
        ("Tenure", f"{loan['tenure_months']} months"),
        ("EMI amount", rs(loan["emi_amount"])),
        ("Total interest payable", rs(total_interest)),
        ("Disbursal date", fmt_date(disbursed)),
        ("First EMI date", fmt_date(first_emi_date)),
        ("Repayment mode", "NACH auto-debit"),
    ]
    with pdf.table(col_widths=(60, 130), text_align=("LEFT", "LEFT"),
                   first_row_as_headings=False, line_height=5.5) as table:
        for label, value in details:
            row = table.row()
            row.cell(label)
            row.cell(str(value))

    # Terms and conditions
    pdf.heading("Terms and Conditions")
    for title, text in build_clauses(loan, terms, fee, first_emi_date):
        pdf.heading(title)
        # RBI requires penalties for late repayment to be shown in bold (FPC, para 13)
        pdf.paragraph(text, bold=title.startswith("5. Penal Charges"))

    # Signatures
    pdf.ln(8)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(95, 5, "For Pankh Finance Ltd")
    pdf.cell(95, 5, "Borrower", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(10)
    pdf.cell(95, 5, "Authorised Signatory")
    pdf.cell(95, 5, loan["name"], new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(95, 5, f"Date: {fmt_date(disbursed)}")
    pdf.cell(95, 5, f"Date: {fmt_date(disbursed)}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # Annexure A: the ORIGINAL repayment schedule, as agreed at disbursal. Built fresh
    # (not read from the database) so it never shows payment status.
    pdf.add_page()
    pdf.heading("Annexure A - Repayment Schedule")
    pdf.set_font("Helvetica", "", 8)
    schedule = build_schedule(loan["principal"], loan["interest_rate"],
                              loan["tenure_months"], first_emi_date)
    with pdf.table(col_widths=(12, 30, 30, 30, 30, 38), line_height=4.6,
                   text_align=("CENTER", "CENTER", "RIGHT", "RIGHT", "RIGHT", "RIGHT")) as table:
        table.row(["No.", "Due date", "EMI", "Principal", "Interest", "Balance after EMI"])
        for r in schedule:
            table.row([str(r["installment_no"]), fmt_date(r["due_date"]),
                       f"{r['emi_amount']:,.2f}", f"{r['principal_part']:,.2f}",
                       f"{r['interest_part']:,.2f}", f"{r['balance_after']:,.2f}"])

    AGREEMENTS_DIR.mkdir(exist_ok=True)
    path = AGREEMENTS_DIR / f"{loan_number}.pdf"
    pdf.output(str(path))
    return path


def get_agreement_path(loan_number):
    """Return the PDF path, creating the PDF first if it does not exist yet."""
    # PDFs are made on demand and then reused. After changing clause wording, delete
    # the old PDFs or run `python -m services.agreement_service` to rebuild them.
    path = AGREEMENTS_DIR / f"{loan_number}.pdf"
    if not path.exists():
        path = create_agreement_pdf(loan_number)
    return path


def create_all_agreements():
    conn = get_connection()
    loan_numbers = [r["loan_number"] for r in conn.execute("SELECT loan_number FROM loans")]
    conn.close()
    for loan_number in loan_numbers:
        print("Created", create_agreement_pdf(loan_number))


def get_agreement_text(loan_number):
    """Plain-text agreement for the chatbot: loan details + all clauses.
    Built from the same build_clauses() as the PDF, so it always matches it.
    Leaves out PAN / phone / email and the EMI schedule (use loan_service for that).

    The caller must first check that the loan belongs to the logged-in customer."""
    loan = get_loan_with_customer(loan_number)
    terms = LOAN_TERMS[loan["loan_type"]]
    f = _loan_figures(loan, terms)

    details = [
        f"{loan['loan_type']} Loan Agreement {loan_number} - {COMPANY['name']}",
        f"Loan amount sanctioned: {rs(loan['principal'])}",
        f"Processing fee (incl. GST): {rs(f['fee'])} "
        f"({terms['processing_fee_pct']}% + {GST_RATE}% GST)",
        f"Net amount disbursed: {rs(loan['principal'] - f['fee'])}",
        f"Rate of interest: {loan['interest_rate']}% p.a. fixed, reducing balance",
        f"Annual Percentage Rate (APR): {f['apr']}% p.a.",
        f"Tenure: {loan['tenure_months']} months",
        f"EMI amount: {rs(loan['emi_amount'])}",
        f"Total interest payable: {rs(f['total_interest'])}",
        f"Disbursal date: {fmt_date(f['disbursed'])}",
        f"First EMI date: {fmt_date(f['first_emi_date'])}",
        "Repayment mode: NACH auto-debit",
    ]
    clauses = [f"{title}\n{text}"
               for title, text in build_clauses(loan, terms, f["fee"], f["first_emi_date"])]

    return "\n".join(details) + "\n\nTerms and Conditions\n\n" + "\n\n".join(clauses)


if __name__ == "__main__":
    create_all_agreements()
