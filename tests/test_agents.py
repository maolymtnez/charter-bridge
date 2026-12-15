"""Offline tests for the multi-agent system (no internet, no API key, no cost)."""
import json
from types import SimpleNamespace as NS

import pytest

from agents import multi_agent as ma

ASSUMPTIONS = json.loads(ma.ASSUMPTIONS_FILE.read_text())


def test_financial_recalculation_matches_workbook():
    c = ma.financial_checks(ASSUMPTIONS)
    s = c["statements"]
    assert s["year_1"]["net_income"] == -11700
    assert s["year_2"]["net_income"] == -2465
    assert s["year_3"]["net_income"] == pytest.approx(9387.5)
    assert s["year_3"]["ending_cash"] == pytest.approx(15222.5)
    assert [s[y]["break_even_schools"] for y in ("year_1", "year_2", "year_3")] == [3, 6, 10]


def test_market_sizing_matches_deck():
    c = ma.financial_checks(ASSUMPTIONS)
    assert c["tam"] == 2_074_000
    assert c["sam"] == 656_000
    assert c["som_year_3"] == 48_000
    assert c["som_equals_year_3_revenue"] is True


def test_live_counts_are_compared_with_deck():
    live = {"data_year": 2022, "charter_schools_total": 170, "regular_school_districts": 499}
    c = ma.financial_checks(ASSUMPTIONS, live)
    assert c["live_vs_deck"]["deck_charters_plus_cyber"] == 178
    assert c["live_vs_deck"]["live_charter_schools_total"] == 170


def test_extract_collects_text_and_citations():
    response = NS(content=[
        NS(type="server_tool_use"),
        NS(type="web_search_tool_result", content=[NS(url="https://example.org/a", title="A")]),
        NS(type="text", text="Fact one. ", citations=[NS(url="https://example.org/b", title="B")]),
        NS(type="text", text="Fact two.", citations=None),
    ])
    text, sources = ma.extract(response)
    assert text == "Fact one. Fact two."
    assert {s["url"]: s["use"] for s in sources} == {"https://example.org/a": "searched",
                                                     "https://example.org/b": "cited"}


def test_free_api_counts_with_fake_data(monkeypatch, tmp_path):
    def fake_fetch(url, params, log, agent):
        if "school-districts" in url:
            return [{"agency_type": 1}, {"agency_type": 1}, {"agency_type": 7}]
        return [{"ncessch": "1"}, {"ncessch": "2"}]
    monkeypatch.setattr(ma, "fetch_all", fake_fetch)
    result = ma.pa_school_counts(ma.RunLog(tmp_path))
    assert result["charter_schools_total"] == 2
    assert result["regular_school_districts"] == 2


def test_missing_api_key_stops_with_clear_message(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit) as err:
        ma.make_client()
    assert "ANTHROPIC_API_KEY" in str(err.value)


def test_agent_turn_logs_and_returns_sources(tmp_path):
    fake_response = NS(content=[NS(type="text", text="Answer", citations=[NS(url="https://x.org", title="X")])],
                       stop_reason="end_turn", model="test-model",
                       usage=NS(input_tokens=10, output_tokens=5, server_tool_use=NS(web_search_requests=1)))
    client = NS(messages=NS(create=lambda **kw: fake_response))
    log = ma.RunLog(tmp_path)
    text, sources = ma.ask_claude(client, log, "Test Agent", "system", "prompt", web_searches=1)
    assert text == "Answer" and sources == [{"url": "https://x.org", "title": "X", "use": "cited"}]
    events = [json.loads(line)["event"] for line in log.path.read_text().splitlines()]
    assert events == ["paid_api_request", "paid_api_response"]


def test_cut_off_answer_is_logged(tmp_path):
    fake_response = NS(content=[NS(type="text", text="Partial", citations=None)],
                       stop_reason="max_tokens", model="test-model",
                       usage=NS(input_tokens=10, output_tokens=8000, server_tool_use=None))
    client = NS(messages=NS(create=lambda **kw: fake_response))
    log = ma.RunLog(tmp_path)
    ma.ask_claude(client, log, "Test Agent", "system", "prompt")
    events = [json.loads(line)["event"] for line in log.path.read_text().splitlines()]
    assert "warning_answer_cut_off" in events
