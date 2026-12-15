# Charter Bridge – Tuition Reconciliation (student project)

> **Student project and conceptual prototype.** All students, districts, rates, invoices and payments in this repository are **fictional**. No real student information is used.

Charter Bridge is a proposed tool for Pennsylvania charter schools. This repository contains its first working feature: a small Python program that reconciles one month of charter-school tuition.

## What it does

For one billing month, it compares:

1. **Expected tuition**, meaning every enrolled student × their resident district's monthly rate.
2. **Invoiced amounts**, meaning what the charter school billed each district.
3. **Payments**, meaning what each district paid.

Every difference is **flagged for staff review**. Nothing is corrected automatically. The results are saved as an Excel workpaper.

### Billing rules used (assumptions, so confirm them against your school's policy)
- No proration. A student is billed a **full month** if enrolled at least one day that month.
- Students with `special_ed = Y` use the district's **special education** rate.

### Flags it can raise
Billed but not enrolled · Not invoiced · Overbilled · Underbilled · Unpaid · Short payment · Overpayment · Payment without invoice · Not on roster

## Files

| File | Purpose |
|---|---|
| `reconcile.py` | The reconciliation program |
| `data/enrollment.csv` | Fictional students (district, special ed, entry and withdrawal dates) |
| `data/rates.csv` | Fictional monthly district rates (regular and special education) |
| `data/invoices.csv` | Fictional November 2026 invoices |
| `data/payments.csv` | Fictional November 2026 payments |
| `tests/test_reconcile.py` | 16 tests of the reconciliation |
| `tests/test_agents.py` | 7 offline tests of the agent system (no internet or API key needed) |
| `agents/` | Multi-agent research system |
| `.github/workflows/tests.yml` | Runs all tests on GitHub on every push and pull request |
| `.github/workflows/agents.yml` | Runs the agents on GitHub when you click Run workflow |
| `evidence/` | Logs from runs before upload |

## Installation and use

Requires Python 3.10 or newer.

```bash
pip install -r requirements.txt
python reconcile.py --month 2026-11
```

The Excel workpaper is saved to `output/reconciliation_2026-11.xlsx`, with four sheets: Summary, Flagged for review, All students and Notes.

Run the tests:

```bash
pytest -v
```

## Results with the included fictional data (November 2026)

- 10 students reviewed: 5 matched and 5 flagged.
- Expected $16,890.00, invoiced $14,367.00 and paid $12,787.00.
- The five flags:
  - **Jordan Ellis:** billed but not enrolled. He withdrew 10/14 and was invoiced for November.
  - **Priya Shah:** underbilled. She is a special education student who was billed at the regular rate.
  - **Marcus Reed:** short payment. The district paid $1,000 of a $1,312 invoice.
  - **Noah Park:** not invoiced. He entered 11/03 and has no invoice.
  - **Zoe Patel:** unpaid.

## Multi-agent research system (`agents/`)

There are four agents, coordinated by an orchestrator in `agents/multi_agent.py`:

| Agent | Job | Data it uses |
|---|---|---|
| Market Research Agent | Pennsylvania charter-school market and customer need | **Free API:** NCES Common Core of Data through the Urban Institute Education Data Portal (no key needed) + Claude web search |
| Competitor Research Agent | Existing tuition billing and reconciliation options | Claude web search (**paid API**) |
| Financial Analysis Agent | Recalculates the 3-year model and TAM/SAM/SOM in Python, then reviews the assumptions | `agents/assumptions.json` (copied from the financial model) + Claude |
| Reviewer Agent (orchestrator) | Checks that claims have sources and lists what the founder must verify | The other agents' output |

The outputs feed deliverables 3 (competitors and risks), 4 (TAM/SAM/SOM) and 7 (financials).

**Every run saves:**
- `logs/agent_run_<time>.jsonl`, with every API call, its tokens, its timing and the sources it returned,
- `outputs/agent_report_<time>.md`, the combined report,
- `outputs/sources_<time>.csv`, every cited source.

**How to run it:**
- **On GitHub:** go to Actions → *Multi-agent research run* → *Run workflow*. Download the results from the run's **Artifacts**.
- **Locally:** `export ANTHROPIC_API_KEY=...` then run `python agents/multi_agent.py`.
- **Without the paid API:** `python agents/multi_agent.py --offline` runs only the free data and the Python checks.

Agent output is **unverified until checked**. Corrections are recorded in `evidence/ai_verification_log.md`.

## Security

There are no passwords or API keys in this code. The Claude API key is read from the `ANTHROPIC_API_KEY` environment variable. On GitHub it is stored as a repository **Secret**; locally it goes in a `.env` file, which is listed in `.gitignore`.

## How this was built

The code, tests and test data were written with Claude (Anthropic) under the direction of Maoly Martinez, who supplied the billing rules from charter-school finance experience. The tests were run before upload, and they run again automatically on GitHub.

## Status

| Item | Status |
|---|---|
| Monthly reconciliation with Excel export | ✅ Working with fictional data |
| Automated tests on every push | ✅ GitHub Actions |
| Multi-agent research run with live data | ⏳ Code and offline tests done; first live run pending |
| Real student data, multi-month or year-end reconciliation, web interface | ❌ Not built (proposed future features) |
