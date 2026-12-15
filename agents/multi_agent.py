"""
Charter Bridge multi-agent research system (student project).

Four agents, run in order by an orchestrator:

  1. Market Research Agent      - live public school data (FREE API: Urban Institute
                                  Education Data Portal, NCES Common Core of Data)
                                  + live web search through the Claude API (PAID API)
  2. Competitor Research Agent  - live web search for existing billing / reconciliation options
  3. Financial Analysis Agent   - recalculates the three-year model and TAM/SAM/SOM in Python,
                                  then asks Claude to review the assumptions
  4. Reviewer Agent             - combines the findings, checks that claims have sources and
                                  lists unsupported assumptions for the founder to verify

Every API call is written to logs/agent_run_<timestamp>.jsonl.
The combined report is written to outputs/agent_report_<timestamp>.md and the
sources to outputs/sources_<timestamp>.csv.

Usage:
    python agents/multi_agent.py            # full run (needs ANTHROPIC_API_KEY)
    python agents/multi_agent.py --offline  # no paid API: free data + Python checks only

The API key is read from the ANTHROPIC_API_KEY environment variable (a GitHub
Secret or a local .env file). It is never written in the code or the logs.
"""

import argparse
import csv
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
ASSUMPTIONS_FILE = Path(__file__).resolve().parent / "assumptions.json"
MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
WEB_SEARCH_TOOL = os.environ.get("WEB_SEARCH_TOOL", "web_search_20250305")
EDU_API = "https://educationdata.urban.org/api/v1"
PA_FIPS = 42
YEARS_TO_TRY = [2023, 2022, 2021]


# ===================================================================== logging
class RunLog:
    """Append-only JSON-lines log of every step and API call."""

    def __init__(self, folder):
        self.stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"agent_run_{self.stamp}.jsonl"

    def write(self, agent, event, **data):
        record = {"time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "agent": agent, "event": event, **data}
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, default=str) + "\n")
        print(f"[{record['time_utc']}] {agent}: {event}")


# ===================================================================== FREE API
def fetch_all(url, params, log, agent):
    """Download every page of an Education Data Portal endpoint."""
    rows, page_url, first = [], url, True
    while page_url:
        started = time.time()
        resp = requests.get(page_url, params=params if first else None, timeout=60)
        log.write(agent, "free_api_call", url=resp.url, status=resp.status_code,
                  seconds=round(time.time() - started, 2))
        resp.raise_for_status()
        body = resp.json()
        rows.extend(body.get("results", []))
        page_url, first = body.get("next"), False
    return rows


def pa_school_counts(log, agent="Market Research Agent"):
    """Count Pennsylvania charter schools and regular school districts from NCES CCD."""
    for year in YEARS_TO_TRY:
        try:
            charters = fetch_all(f"{EDU_API}/schools/ccd/directory/{year}/",
                                 {"fips": PA_FIPS, "charter": 1}, log, agent)
            districts = fetch_all(f"{EDU_API}/school-districts/ccd/directory/{year}/",
                                  {"fips": PA_FIPS}, log, agent)
        except requests.RequestException as err:
            log.write(agent, "free_api_error", year=year, error=str(err))
            continue
        if not charters:
            log.write(agent, "free_api_empty", year=year)
            continue
        regular_districts = [d for d in districts if str(d.get("agency_type")) == "1"]
        result = {
            "data_year": year,
            "charter_schools_total": len(charters),
            "regular_school_districts": len(regular_districts),
            "source": f"Urban Institute Education Data Portal, NCES Common Core of Data directory {year} "
                      f"({EDU_API}/schools/ccd/directory/{year}/?fips={PA_FIPS}&charter=1 and "
                      f"{EDU_API}/school-districts/ccd/directory/{year}/?fips={PA_FIPS})",
        }
        log.write(agent, "free_api_result", **result)
        return result
    return {"error": "Education Data Portal returned no Pennsylvania charter data for the years tried."}


# ===================================================================== PAID API (Claude)
def make_client():
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        sys.exit("ANTHROPIC_API_KEY is not set. Add it as a GitHub Secret or in a local .env file, "
                 "or run with --offline.")
    import anthropic  # imported here so --offline works without the package
    return anthropic.Anthropic(api_key=key)


def extract(response):
    """Return (text, sources) from a Claude response.

    Each source is marked "cited" (Claude quoted it in the answer) or
    "searched" (it appeared in search results but was not quoted)."""
    texts, sources, cited = [], {}, set()
    for block in getattr(response, "content", []):
        btype = getattr(block, "type", "")
        if btype == "text":
            texts.append(block.text)
            for c in getattr(block, "citations", None) or []:
                url = getattr(c, "url", None)
                if url:
                    sources[url] = getattr(c, "title", "") or sources.get(url, "")
                    cited.add(url)
        elif btype == "web_search_tool_result":
            content = getattr(block, "content", [])
            if isinstance(content, list):
                for r in content:
                    url = getattr(r, "url", None)
                    if url and url not in sources:
                        sources[url] = getattr(r, "title", "")
    return "".join(texts).strip(), [{"url": u, "title": t, "use": "cited" if u in cited else "searched"}
                                     for u, t in sources.items()]


def ask_claude(client, log, agent, system, prompt, web_searches=0, max_tokens=8000):
    """One agent turn. Uses Claude's web search tool when web_searches > 0."""
    tools = [{"type": WEB_SEARCH_TOOL, "name": "web_search", "max_uses": web_searches}] if web_searches else []
    messages = [{"role": "user", "content": prompt}]
    log.write(agent, "paid_api_request", model=MODEL, web_search_max_uses=web_searches, prompt=prompt)
    all_text, all_sources = [], []
    for _ in range(4):  # continue if the API pauses a long search turn
        started = time.time()
        kwargs = dict(model=MODEL, max_tokens=max_tokens, system=system, messages=messages)
        if tools:
            kwargs["tools"] = tools
        response = client.messages.create(**kwargs)
        text, sources = extract(response)
        all_text.append(text)
        all_sources.extend(s for s in sources if s not in all_sources)
        usage = getattr(response, "usage", None)
        server_use = getattr(usage, "server_tool_use", None)
        log.write(agent, "paid_api_response", model=getattr(response, "model", MODEL),
                  stop_reason=getattr(response, "stop_reason", None),
                  input_tokens=getattr(usage, "input_tokens", None),
                  output_tokens=getattr(usage, "output_tokens", None),
                  web_search_requests=getattr(server_use, "web_search_requests", None),
                  seconds=round(time.time() - started, 2), text=text, sources=sources)
        if getattr(response, "stop_reason", None) == "max_tokens":
            log.write(agent, "warning_answer_cut_off", max_tokens=max_tokens)
        if getattr(response, "stop_reason", None) != "pause_turn":
            break
        messages = messages + [{"role": "assistant", "content": response.content}]
    return "\n".join(t for t in all_text if t), all_sources


# ===================================================================== financial checks (Python)
def financial_checks(a, live_counts=None):
    """Recalculate the model and market sizing exactly as the workbook does."""
    years = ["year_1", "year_2", "year_3"]
    statements = {}
    cash = a["founder_equity"]
    for y in years:
        revenue = a["paying_schools"][y] * a["price_per_charter_per_year"]
        payroll_tax = round(a["founder_wages"][y] * a["employer_payroll_tax_rate"], 2)
        expenses = a["nonpayroll_costs_per_year"] + a["founder_wages"][y] + payroll_tax
        net = round(revenue - expenses, 2)
        cash = round(cash + net, 2)
        statements[y] = {"paying_schools": a["paying_schools"][y], "revenue": revenue,
                         "total_expenses": expenses, "net_income": net, "ending_cash": cash,
                         "break_even_schools": -(-expenses // a["price_per_charter_per_year"])}
    m, p = a["market_counts_used_in_deck"], a["tam_prices"]
    tam = (m["brick_and_mortar_and_regional_charters"] * p["charter"]
           + m["cyber_charters"] * p["cyber_charter"] + m["school_districts"] * p["district"])
    sam = m["brick_and_mortar_and_regional_charters"] * p["charter"]
    som = a["paying_schools"]["year_3"] * a["price_per_charter_per_year"]
    checks = {
        "statements": statements,
        "tam": tam, "sam": sam, "som_year_3": som,
        "som_equals_year_3_revenue": som == statements["year_3"]["revenue"],
        "som_share_of_sam": round(som / sam, 4),
    }
    if live_counts and "charter_schools_total" in live_counts:
        checks["live_vs_deck"] = {
            "live_data_year": live_counts["data_year"],
            "live_charter_schools_total": live_counts["charter_schools_total"],
            "deck_charters_plus_cyber": m["brick_and_mortar_and_regional_charters"] + m["cyber_charters"],
            "live_regular_school_districts": live_counts["regular_school_districts"],
            "deck_school_districts": m["school_districts"],
        }
    return checks


# ===================================================================== agents
SYSTEM = ("You are part of a research team for Charter Bridge, a STUDENT PROJECT and conceptual "
          "prototype: software that helps Pennsylvania charter schools reconcile tuition billed to "
          "resident school districts (enrollment, district rates, invoices, payments). "
          "Rules: cite a source for every factual claim; say 'not found' instead of guessing; "
          "never invent statistics, customers or quotes; keep the answer under 350 words.")


def market_agent(client, log, live):
    agent = "Market Research Agent"
    prompt = (f"Live data from the free NCES/Urban Institute API: {json.dumps(live)}.\n"
              "Using web search, find current, citable facts about: (1) how many charter schools "
              "operate in Pennsylvania and how many are cyber charters; (2) how Pennsylvania charter "
              "schools are paid by students' resident school districts (tuition rates set per district, "
              "special education rates, reconciliation disputes). Compare the live counts with what you "
              "find. Finish with 3 bullet points a charter-school business manager would care about.")
    text, sources = ask_claude(client, log, agent, SYSTEM, prompt, web_searches=3)
    return {"agent": agent, "text": text, "sources": sources}


def competitor_agent(client, log):
    agent = "Competitor Research Agent"
    prompt = ("Using web search, identify at least three existing options a Pennsylvania charter school "
              "could use today to bill school districts and reconcile tuition payments (for example "
              "student information system billing modules, accounting firms or outsourced business "
              "services, spreadsheets). Return a markdown table: Option | What it does for tuition "
              "billing | Source. Then one sentence on where Charter Bridge would differ. Mark anything "
              "you could not confirm as 'unverified'.")
    text, sources = ask_claude(client, log, agent, SYSTEM, prompt, web_searches=4)
    return {"agent": agent, "text": text, "sources": sources}


def financial_agent(client, log, assumptions, checks):
    agent = "Financial Analysis Agent"
    log.write(agent, "python_recalculation", checks=checks)
    prompt = ("Here are the founder's assumptions and a Python recalculation of her three-year model "
              f"and market sizing.\nAssumptions: {json.dumps(assumptions)}\nRecalculation: "
              f"{json.dumps(checks)}\nUse web search at most twice to look for a public benchmark that "
              "helps judge the $4,000 annual price or the cost of billing staff time. Then list: "
              "(a) which numbers are internally consistent, (b) the three weakest assumptions and why, "
              "(c) what evidence would validate each. Do not change her numbers.")
    text, sources = ask_claude(client, log, agent, SYSTEM, prompt, web_searches=2)
    return {"agent": agent, "text": text, "sources": sources}


def reviewer_agent(client, log, results, checks):
    agent = "Reviewer Agent (orchestrator)"
    unsourced = [r["agent"] for r in results if not any(s["use"] == "cited" for s in r["sources"])]
    log.write(agent, "source_check", agents_without_sources=unsourced)
    bundle = "\n\n".join(f"## {r['agent']}\n{r['text']}\nCited sources: "
                         f"{json.dumps([s for s in r['sources'] if s['use'] == 'cited'])}" for r in results)
    prompt = ("You are the reviewer. Below are three agents' findings and their sources.\n"
              f"{bundle}\n\nPython consistency checks: {json.dumps(checks)}\n"
              "Write: 1) Key findings that ARE supported by a listed source (name the source). "
              "2) Claims that are NOT supported or that conflict with each other. 3) A checklist of "
              "items the founder must verify herself before presenting. Do not add new facts.")
    text, _ = ask_claude(client, log, agent, SYSTEM, prompt, web_searches=0, max_tokens=8000)
    return {"agent": agent, "text": text, "sources": [], "agents_without_sources": unsourced}


# ===================================================================== orchestrator
def write_report(stamp, live, checks, results, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = out_dir / f"agent_report_{stamp}.md"
    lines = [f"# Charter Bridge multi-agent research report ({stamp} UTC)",
             "", "_Student project. Agent output is unverified until the founder checks it._", "",
             "## Free API: live Pennsylvania school counts", "```json", json.dumps(live, indent=2), "```",
             "", "## Python financial and market recalculation", "```json", json.dumps(checks, indent=2), "```"]
    for r in results:
        lines += ["", f"## {r['agent']}", r["text"] or "_(no output)_"]
        cited = [s for s in r["sources"] if s["use"] == "cited"]
        searched = [s for s in r["sources"] if s["use"] == "searched"]
        if cited:
            lines += ["", "**Sources cited in the answer:**"] + [f"- [{s['title'] or s['url']}]({s['url']})" for s in cited]
        if searched:
            lines += ["", f"<details><summary>Other search results consulted ({len(searched)})</summary>", ""] + \
                     [f"- [{s['title'] or s['url']}]({s['url']})" for s in searched] + ["", "</details>"]
    report.write_text("\n".join(lines), encoding="utf-8")
    src = out_dir / f"sources_{stamp}.csv"
    with open(src, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["agent", "use", "title", "url"])
        if "source" in live:
            w.writerow(["Market Research Agent (free API)", "data", "NCES CCD via Urban Institute Education Data Portal", live["source"]])
        for r in results:
            for s in r["sources"]:
                w.writerow([r["agent"], s["use"], s["title"], s["url"]])
    return report, src


def main():
    parser = argparse.ArgumentParser(description="Charter Bridge multi-agent research")
    parser.add_argument("--offline", action="store_true", help="Skip the paid Claude API calls")
    args = parser.parse_args()

    log = RunLog(ROOT / "logs")
    log.write("Orchestrator", "start", model=MODEL, offline=args.offline)
    assumptions = json.loads(ASSUMPTIONS_FILE.read_text(encoding="utf-8"))

    live = pa_school_counts(log)
    checks = financial_checks(assumptions, live)
    log.write("Orchestrator", "python_checks_done", som_equals_year_3_revenue=checks["som_equals_year_3_revenue"])

    results = []
    if not args.offline:
        client = make_client()
        results.append(market_agent(client, log, live))
        results.append(competitor_agent(client, log))
        results.append(financial_agent(client, log, assumptions, checks))
        results.append(reviewer_agent(client, log, results, checks))

    report, src = write_report(log.stamp, live, checks, results, ROOT / "outputs")
    log.write("Orchestrator", "finished", report=str(report.relative_to(ROOT)),
              sources=str(src.relative_to(ROOT)), log=str(log.path.relative_to(ROOT)))


if __name__ == "__main__":
    main()
