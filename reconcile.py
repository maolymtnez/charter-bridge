"""
Charter Bridge - tuition reconciliation (student project, fictional data only).

Compares, for one billing month:
  1. EXPECTED tuition  = students enrolled that month x their district's monthly rate
  2. INVOICED amounts  = what the charter school billed each district
  3. PAID amounts      = what each district paid

and flags every difference for staff review. Nothing is corrected automatically.

Billing rule used (an assumption - confirm against your school's policy):
  * No proration. A student is billed a FULL month if enrolled at least one day
    in that month, otherwise nothing.
  * Special education students (special_ed = Y) use the district's special
    education rate; all others use the regular rate.

Usage:
    python reconcile.py --month 2026-11
    python reconcile.py --month 2026-11 --data data --out output/reconciliation_2026-11.xlsx
"""

import argparse
import calendar
from datetime import date
from pathlib import Path

import pandas as pd

MONEY_TOLERANCE = 0.005  # differences smaller than half a cent count as equal


# ---------------------------------------------------------------- loading
def load_data(data_dir):
    """Read the four CSV files from the data folder."""
    data_dir = Path(data_dir)
    enrollment = pd.read_csv(data_dir / "enrollment.csv", dtype=str).fillna("")
    rates = pd.read_csv(data_dir / "rates.csv")
    invoices = pd.read_csv(data_dir / "invoices.csv", dtype={"student_id": str, "month": str})
    payments = pd.read_csv(data_dir / "payments.csv", dtype={"student_id": str, "month": str})
    return enrollment, rates, invoices, payments


# ---------------------------------------------------------------- rules
def month_bounds(month):
    """'2026-11' -> (date(2026, 11, 1), date(2026, 11, 30))."""
    year, mon = (int(x) for x in month.split("-"))
    return date(year, mon, 1), date(year, mon, calendar.monthrange(year, mon)[1])


def is_billable(entry_date, withdrawal_date, month):
    """True if the student was enrolled at least one day during the month."""
    first, last = month_bounds(month)
    entry = date.fromisoformat(entry_date)
    if entry > last:
        return False
    if withdrawal_date:
        withdrawn = date.fromisoformat(withdrawal_date)
        if withdrawn < first:
            return False
    return True


def monthly_rate(rates, district, special_ed):
    """Look up the district's regular or special education monthly rate."""
    row = rates.loc[rates["district"] == district]
    if row.empty:
        raise ValueError(f"No tuition rate found for district: {district}")
    column = "special_ed_monthly_rate" if special_ed.upper() == "Y" else "regular_monthly_rate"
    return float(row.iloc[0][column])


# ---------------------------------------------------------------- reconciliation
def classify(enrolled, expected, invoiced, paid):
    """Return (status, explanation) for one student-month."""
    issues = []
    if not enrolled and invoiced > MONEY_TOLERANCE:
        issues.append(("Billed but not enrolled", "Invoiced for a month the student was not enrolled."))
    elif enrolled and invoiced <= MONEY_TOLERANCE:
        issues.append(("Not invoiced", "Student was enrolled but no invoice was found."))
    elif invoiced - expected > MONEY_TOLERANCE:
        issues.append(("Overbilled", "Invoice is higher than the expected tuition."))
    elif expected - invoiced > MONEY_TOLERANCE:
        issues.append(("Underbilled", "Invoice is lower than the expected tuition (check the rate used)."))

    if invoiced > MONEY_TOLERANCE:
        if paid <= MONEY_TOLERANCE:
            issues.append(("Unpaid", "Invoice has no payment recorded."))
        elif invoiced - paid > MONEY_TOLERANCE:
            issues.append(("Short payment", "District paid less than the invoice."))
        elif paid - invoiced > MONEY_TOLERANCE:
            issues.append(("Overpayment", "District paid more than the invoice."))
    elif paid > MONEY_TOLERANCE:
        issues.append(("Payment without invoice", "Payment received with no matching invoice."))

    if not issues:
        return "Matched", ""
    return "; ".join(i[0] for i in issues), " ".join(i[1] for i in issues)


def reconcile(enrollment, rates, invoices, payments, month):
    """Build one row per student for the month, with expected, invoiced, paid and status."""
    inv = invoices[invoices["month"] == month].groupby("student_id")["amount"].sum()
    pay = payments[payments["month"] == month].groupby("student_id")["amount"].sum()

    rows = []
    for _, s in enrollment.iterrows():
        enrolled = is_billable(s["entry_date"], s["withdrawal_date"], month)
        rate = monthly_rate(rates, s["district"], s["special_ed"])
        expected = rate if enrolled else 0.0
        invoiced = float(inv.get(s["student_id"], 0.0))
        paid = float(pay.get(s["student_id"], 0.0))
        status, note = classify(enrolled, expected, invoiced, paid)
        rows.append({
            "Month": month,
            "District": s["district"],
            "Student ID": s["student_id"],
            "Student": f'{s["first_name"]} {s["last_name"]}',
            "Special ed": s["special_ed"],
            "Entry date": s["entry_date"],
            "Withdrawal date": s["withdrawal_date"],
            "Enrolled this month": "Yes" if enrolled else "No",
            "Expected": round(expected, 2),
            "Invoiced": round(invoiced, 2),
            "Paid": round(paid, 2),
            "Billing difference (invoiced - expected)": round(invoiced - expected, 2),
            "Payment difference (paid - invoiced)": round(paid - invoiced, 2),
            "Status": status,
            "What to review": note,
        })

    # Invoices or payments for students who are not on the roster at all
    known = set(enrollment["student_id"])
    for sid in sorted((set(inv.index) | set(pay.index)) - known):
        invoiced, paid = float(inv.get(sid, 0.0)), float(pay.get(sid, 0.0))
        rows.append({
            "Month": month, "District": "", "Student ID": sid, "Student": "(not on roster)",
            "Special ed": "", "Entry date": "", "Withdrawal date": "", "Enrolled this month": "No",
            "Expected": 0.0, "Invoiced": round(invoiced, 2), "Paid": round(paid, 2),
            "Billing difference (invoiced - expected)": round(invoiced, 2),
            "Payment difference (paid - invoiced)": round(paid - invoiced, 2),
            "Status": "Not on roster", "What to review": "Invoice or payment for a student ID not in the enrollment file.",
        })

    detail = pd.DataFrame(rows).sort_values(["District", "Student ID"]).reset_index(drop=True)
    summary = (
        detail.groupby("District", dropna=False)
        .agg(Students=("Student ID", "count"),
             Expected=("Expected", "sum"),
             Invoiced=("Invoiced", "sum"),
             Paid=("Paid", "sum"),
             Flagged=("Status", lambda s: int((s != "Matched").sum())))
        .reset_index()
    )
    summary["Billing difference"] = (summary["Invoiced"] - summary["Expected"]).round(2)
    summary["Unpaid balance"] = (summary["Invoiced"] - summary["Paid"]).round(2)
    return detail, summary


# ---------------------------------------------------------------- export
def export_excel(detail, summary, month, out_path):
    """Write the reconciliation workpaper: Summary, Flagged items, All students, Notes."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    flagged = detail[detail["Status"] != "Matched"]
    notes = pd.DataFrame({"Notes": [
        f"Charter Bridge reconciliation workpaper for {month}.",
        "FICTIONAL DATA - student project and conceptual prototype.",
        "Billing rule: full month if enrolled at least one day; no proration.",
        "Special education students use the district special education rate.",
        "Every flagged item requires staff review. Nothing was corrected automatically.",
    ]})
    with pd.ExcelWriter(out_path, engine="openpyxl") as xl:
        summary.to_excel(xl, sheet_name="Summary", index=False)
        flagged.to_excel(xl, sheet_name="Flagged for review", index=False)
        detail.to_excel(xl, sheet_name="All students", index=False)
        notes.to_excel(xl, sheet_name="Notes", index=False)
        for ws in xl.book.worksheets:
            for col in ws.columns:
                width = max(len(str(c.value)) if c.value is not None else 0 for c in col)
                ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 10), 60)
            for row in ws.iter_rows(min_row=2):
                for c in row:
                    if isinstance(c.value, float):
                        c.number_format = '#,##0.00;(#,##0.00)'
    return out_path


# ---------------------------------------------------------------- command line
def main():
    parser = argparse.ArgumentParser(description="Charter Bridge tuition reconciliation (fictional data).")
    parser.add_argument("--month", required=True, help="Billing month, for example 2026-11")
    parser.add_argument("--data", default="data", help="Folder with the four CSV files")
    parser.add_argument("--out", default=None, help="Excel file to create")
    args = parser.parse_args()

    out = args.out or f"output/reconciliation_{args.month}.xlsx"
    detail, summary = reconcile(*load_data(args.data), args.month)
    export_excel(detail, summary, args.month, out)

    flagged = detail[detail["Status"] != "Matched"]
    print(f"Charter Bridge reconciliation for {args.month} (fictional data)")
    print(f"Students reviewed: {len(detail)} | Matched: {len(detail) - len(flagged)} | Flagged: {len(flagged)}")
    print(f"Expected ${detail['Expected'].sum():,.2f} | Invoiced ${detail['Invoiced'].sum():,.2f} | Paid ${detail['Paid'].sum():,.2f}")
    for _, r in flagged.iterrows():
        print(f"  FLAG  {r['Student ID']}  {r['Student']:<14} {r['District']:<18} {r['Status']}")
    print(f"Excel workpaper saved to: {out}")


if __name__ == "__main__":
    main()
