"""Automated tests for the Charter Bridge reconciliation (fictional data)."""
from pathlib import Path

import pandas as pd
import pytest

from reconcile import export_excel, is_billable, load_data, monthly_rate, reconcile

DATA = Path(__file__).resolve().parent.parent / "data"
MONTH = "2026-11"


@pytest.fixture(scope="module")
def result():
    return reconcile(*load_data(DATA), MONTH)


def status_of(detail, student_id):
    return detail.loc[detail["Student ID"] == student_id, "Status"].iloc[0]


# --- billing rule: full month if enrolled at least one day, no proration
def test_enrolled_all_month_is_billable():
    assert is_billable("2026-08-25", "", MONTH)


def test_withdrawn_before_month_is_not_billable():
    assert not is_billable("2026-08-25", "2026-10-14", MONTH)


def test_entered_mid_month_is_billed_full_month():
    assert is_billable("2026-11-03", "", MONTH)


def test_withdrawn_late_in_month_is_still_billed():
    assert is_billable("2026-08-25", "2026-11-24", MONTH)


def test_entered_after_month_is_not_billable():
    assert not is_billable("2026-12-01", "", MONTH)


# --- rates
def test_special_education_rate_is_used():
    rates = pd.read_csv(DATA / "rates.csv")
    assert monthly_rate(rates, "Maple Valley SD", "Y") == 3742.00
    assert monthly_rate(rates, "Maple Valley SD", "N") == 1312.00


def test_unknown_district_raises_error():
    rates = pd.read_csv(DATA / "rates.csv")
    with pytest.raises(ValueError):
        monthly_rate(rates, "Nowhere SD", "N")


# --- discrepancies in the fictional November data
def test_withdrawn_student_billed_is_flagged(result):
    detail, _ = result
    assert status_of(detail, "S1002") == "Billed but not enrolled"


def test_special_ed_billed_at_regular_rate_is_underbilled(result):
    detail, _ = result
    assert status_of(detail, "S1003") == "Underbilled"


def test_short_payment_is_flagged(result):
    detail, _ = result
    assert status_of(detail, "S1004") == "Short payment"


def test_new_student_without_invoice_is_flagged(result):
    detail, _ = result
    assert status_of(detail, "S1006") == "Not invoiced"


def test_unpaid_invoice_is_flagged(result):
    detail, _ = result
    assert status_of(detail, "S1010") == "Unpaid"


def test_clean_students_match(result):
    detail, _ = result
    for sid in ["S1001", "S1005", "S1007", "S1008", "S1009"]:
        assert status_of(detail, sid) == "Matched"


# --- totals (worked out by hand from the CSV files)
def test_totals(result):
    detail, _ = result
    assert detail["Expected"].sum() == pytest.approx(16890.00)
    assert detail["Invoiced"].sum() == pytest.approx(14367.00)
    assert detail["Paid"].sum() == pytest.approx(12787.00)


def test_summary_by_district(result):
    _, summary = result
    maple = summary.loc[summary["District"] == "Maple Valley SD"].iloc[0]
    assert maple["Expected"] == pytest.approx(6366.00)
    assert maple["Invoiced"] == pytest.approx(5248.00)
    assert maple["Flagged"] == 3


# --- Excel export
def test_excel_workpaper_is_created(result, tmp_path):
    detail, summary = result
    out = export_excel(detail, summary, MONTH, tmp_path / "report.xlsx")
    sheets = pd.ExcelFile(out).sheet_names
    assert sheets == ["Summary", "Flagged for review", "All students", "Notes"]
    flagged = pd.read_excel(out, sheet_name="Flagged for review")
    assert len(flagged) == 5
