import datetime as dt
import json
from dataclasses import replace
from unittest.mock import patch

from fastapi.testclient import TestClient

from marketsignal.data.yfinance_source import TickerNotFoundError
from marketsignal.models import PricePoint, RawFinancials
from marketsignal.web.app import app

client = TestClient(app)

FAKE_FINANCIALS = RawFinancials(
    ticker="AAPL",
    company_name="Apple Inc.",
    sector="Technology",
    industry="Consumer Electronics",
    as_of="2026-01-01",
    current_price=150,
    fifty_two_week_low=120,
    fifty_two_week_high=160,
    trailing_pe=28,
    revenue_growth=0.08,
)


def test_landing_page_has_a_working_research_form():
    response = client.get("/")

    assert response.status_code == 200
    assert "MarketSignal" in response.text
    assert "What company do you want to research?" in response.text
    assert 'action="/research"' in response.text
    assert 'name="ticker"' in response.text
    assert "AAPL" in response.text and "NVDA" in response.text
    assert 'name="use_ai"' not in response.text  # AI toggle is /app-only, not on the landing page


def test_how_it_works_page_explains_methodology():
    response = client.get("/how-it-works")

    assert response.status_code == 200
    assert "How MarketSignal works" in response.text


def test_app_form_shows_ticker_input(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))

    response = client.get("/app")

    assert response.status_code == 200
    assert "<form" in response.text
    assert 'name="ticker"' in response.text


def test_app_form_shows_no_recent_tickers_when_history_is_empty(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))

    response = client.get("/app")

    assert "Recently researched" not in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_app_form_lists_recently_researched_tickers_after_a_run(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS

    client.post("/research", data={"ticker": "AAPL"})
    response = client.get("/app")

    assert "Recently researched" in response.text
    assert "/app?ticker=AAPL" in response.text


def _datalist_of(response) -> str:
    """The rendered ticker <datalist>, isolated so option-order assertions
    can't be confused by the same ticker appearing elsewhere on the page."""
    return response.text.split('<datalist id="ticker-options">')[1].split("</datalist>")[0]


def test_app_form_ticker_input_is_bound_to_an_autocomplete_datalist(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))

    response = client.get("/app")

    assert response.status_code == 200
    assert 'list="ticker-options"' in response.text
    datalist = _datalist_of(response)
    # curated common tickers are there with no history at all
    assert '<option value="AAPL">Apple Inc.</option>' in datalist
    assert '<option value="SPY">SPDR S&amp;P 500 ETF Trust</option>' in datalist


@patch("marketsignal.web.app.fetch_raw_financials")
def test_ticker_autocomplete_lists_favorites_and_recents_before_common_tickers(
    mock_fetch, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_MSFT

    client.post("/research", data={"ticker": "MSFT"})
    client.post("/favorites/add", data={"ticker": "TSLA"}, follow_redirects=False)

    datalist = _datalist_of(client.get("/app"))

    assert '<option value="TSLA">Favorite</option>' in datalist
    assert '<option value="MSFT">Recently researched</option>' in datalist
    # personal usage outranks the curated list, and neither is duplicated by it
    assert datalist.index('"TSLA"') < datalist.index('"MSFT"') < datalist.index('"AAPL"')
    assert datalist.count('"TSLA"') == 1
    assert datalist.count('"MSFT"') == 1


@patch("marketsignal.web.app.fetch_raw_financials")
def test_ticker_autocomplete_still_renders_on_the_unknown_ticker_error_page(
    mock_fetch, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.side_effect = TickerNotFoundError("BOGUS")

    response = client.post("/research", data={"ticker": "BOGUS"})

    assert response.status_code == 200
    assert '<option value="AAPL">Apple Inc.</option>' in _datalist_of(response)


@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_renders_report(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS

    response = client.post("/research", data={"ticker": "AAPL"})

    assert response.status_code == 200
    assert "Apple Inc. (AAPL)" in response.text
    assert "Category scores" in response.text
    assert "Thesis" not in response.text  # no AI requested
    assert "Price history" not in response.text  # no price history available (autouse default)


@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_shows_sector_valuation_comparison(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS  # sector="Technology", trailing_pe=28 (== median)

    response = client.post("/research", data={"ticker": "AAPL"})

    assert response.status_code == 200
    assert "vs. Technology sector median" in response.text
    assert "In line with sector" in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_omits_sector_comparison_without_a_sector(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = replace(FAKE_FINANCIALS, sector=None)

    response = client.post("/research", data={"ticker": "AAPL"})

    assert response.status_code == 200
    assert "sector median" not in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_report_links_to_csv_and_json_export(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS

    response = client.post("/research", data={"ticker": "AAPL"})

    assert response.status_code == 200
    assert 'href="/export/AAPL?format=csv"' in response.text
    assert 'href="/export/AAPL?format=json"' in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_export_csv_downloads_a_data_row(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    mock_fetch.return_value = FAKE_FINANCIALS

    response = client.get("/export/AAPL?format=csv")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert 'attachment; filename="AAPL.csv"' in response.headers["content-disposition"]
    assert "AAPL,Apple Inc.,Technology" in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_export_json_downloads_the_full_structured_result(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    mock_fetch.return_value = FAKE_FINANCIALS

    response = client.get("/export/AAPL?format=json")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert 'attachment; filename="AAPL.json"' in response.headers["content-disposition"]
    payload = json.loads(response.text)
    assert payload["ticker"] == "AAPL"
    assert payload["categories"]


@patch("marketsignal.web.app.fetch_raw_financials")
def test_export_unknown_ticker_redirects_to_the_form(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    mock_fetch.side_effect = TickerNotFoundError("BOGUS")

    response = client.get("/export/BOGUS?format=csv", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/app?ticker=BOGUS"


def test_compare_form_page_loads_with_no_result():
    response = client.get("/compare")

    assert response.status_code == 200
    assert 'action="/compare"' in response.text
    assert "By category" not in response.text  # no comparison submitted yet


@patch("marketsignal.web.app.fetch_raw_financials")
def test_compare_shows_a_side_by_side_table(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    mock_fetch.side_effect = [FAKE_FINANCIALS, FAKE_MSFT]

    response = client.post("/compare", data={"ticker_a": "AAPL", "ticker_b": "MSFT"})

    assert response.status_code == 200
    assert "By category" in response.text
    assert "Apple Inc." in response.text
    assert "Microsoft Corporation" in response.text
    assert "Overall leader" in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_compare_shows_an_error_for_an_unknown_ticker_and_never_fetches_the_second(
    mock_fetch, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    mock_fetch.side_effect = TickerNotFoundError("BOGUS")

    response = client.post("/compare", data={"ticker_a": "BOGUS", "ticker_b": "MSFT"})

    assert response.status_code == 200
    assert "Could not find market data for ticker &#39;BOGUS&#39;" in response.text
    assert "By category" not in response.text
    mock_fetch.assert_called_once_with("BOGUS")


@patch("marketsignal.web.app.fetch_raw_financials")
def test_report_has_plain_language_info_tooltips(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS

    response = client.post("/research", data={"ticker": "AAPL"})

    assert response.status_code == 200
    # the tooltip component rendered at all
    assert 'class="info-tip"' in response.text
    # score-scale explanation on the Category scores heading
    assert "scored 0 to 4" in response.text
    # a category explanation (from CATEGORY_GLOSSARY["valuation"])
    assert "How expensive the stock is relative to the business behind it" in response.text
    # a metric explanation (from METRIC_GLOSSARY["trailing_pe"]); substring chosen
    # to avoid apostrophes, which Jinja autoescaping turns into &#39; in the HTML
    assert "very low can also mean the market expects trouble ahead" in response.text
    # tooltips deep-link into the /learn encyclopedia
    assert "Learn more" in response.text
    assert 'href="/learn#learn-scale"' in response.text
    assert 'href="/learn#learn-valuation"' in response.text
    assert 'href="/learn#learn-trailing-pe"' in response.text


@patch("marketsignal.web.app.fetch_price_history")
@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_shows_price_trend_with_range_toggle(
    mock_fetch, mock_price_history, monkeypatch, tmp_path
):
    import datetime as dt

    from marketsignal.models import PricePoint

    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS
    today = dt.date.today()
    mock_price_history.return_value = [
        PricePoint(date=(today - dt.timedelta(days=400 - i)).isoformat(), close=100.0 + i)
        for i in range(400)
    ]

    response = client.post("/research", data={"ticker": "AAPL"})

    assert response.status_code == 200
    assert "Price history" in response.text
    assert 'data-range-btn="5D"' in response.text
    assert 'data-range-btn="1M"' in response.text
    assert 'data-range-btn="1Y"' in response.text
    assert 'data-range-btn="All"' in response.text
    assert "range-panel-hidden" in response.text  # non-default ranges start hidden


@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_with_unknown_ticker_shows_error(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.side_effect = TickerNotFoundError("BOGUS")

    response = client.post("/research", data={"ticker": "BOGUS"})

    assert response.status_code == 200
    assert "Could not find market data" in response.text
    assert "<form" in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_ai_checkbox_ignored_without_api_key(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    mock_fetch.return_value = FAKE_FINANCIALS

    response = client.post("/research", data={"ticker": "AAPL", "use_ai": "1"})

    assert response.status_code == 200
    assert "Thesis" not in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_shows_what_changed_on_second_run(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS

    client.post("/research", data={"ticker": "AAPL"})
    response = client.post("/research", data={"ticker": "AAPL"})

    assert "What changed since 2026-01-01" in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_shows_a_trend_sparkline_on_second_run(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS

    first = client.post("/research", data={"ticker": "AAPL"})
    second = client.post("/research", data={"ticker": "AAPL"})

    assert "<svg" not in first.text or "sparkline" not in first.text  # only 1 point yet
    assert "sparkline" in second.text
    assert "Signal trend" in second.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_favorite_toggle_appears_on_report_and_adds_ticker(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS

    response = client.post("/research", data={"ticker": "AAPL"})
    assert "Add to favorites" in response.text
    assert "Remove from favorites" not in response.text

    client.post("/favorites/add", data={"ticker": "AAPL"}, follow_redirects=False)
    response = client.post("/research", data={"ticker": "AAPL"})

    assert "Remove from favorites" in response.text


def test_favorites_add_and_remove_via_web(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))

    add_response = client.post(
        "/favorites/add", data={"ticker": "aapl"}, follow_redirects=False
    )
    assert add_response.status_code == 303
    assert add_response.headers["location"] == "/app"

    app_response = client.get("/app")
    assert "Favorites" in app_response.text
    assert "AAPL" in app_response.text
    assert "Not researched yet" in app_response.text

    client.post("/favorites/remove", data={"ticker": "AAPL"}, follow_redirects=False)
    app_response = client.get("/app")

    assert "favorites-panel" not in app_response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_favorite_with_history_shows_tier_and_sparkline_on_app_page(
    mock_fetch, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS

    client.post("/research", data={"ticker": "AAPL"})
    client.post("/research", data={"ticker": "AAPL"})
    client.post("/favorites/add", data={"ticker": "AAPL"}, follow_redirects=False)

    response = client.get("/app")

    assert "Not researched yet" not in response.text
    assert "sparkline" in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_shows_outcome_tracking_for_old_signals(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    old_financials = replace(FAKE_FINANCIALS, as_of="2020-01-01", current_price=100)
    mock_fetch.return_value = old_financials
    client.post("/research", data={"ticker": "AAPL"})  # records an old, cheap snapshot

    mock_fetch.return_value = FAKE_FINANCIALS
    response = client.post("/research", data={"ticker": "AAPL"})

    assert response.status_code == 200
    assert "How past signals performed" in response.text
    assert "2020-01-01" in response.text
    assert "+50.0%" in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_omits_outcome_tracking_on_first_run(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    todays_financials = replace(FAKE_FINANCIALS, as_of=dt.date.today().isoformat())
    mock_fetch.return_value = todays_financials

    response = client.post("/research", data={"ticker": "AAPL"})

    assert response.status_code == 200
    assert "How past signals performed" not in response.text


@patch("marketsignal.ai.narrator.generate_narrative")
@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_shows_thesis_delta_on_second_ai_run(
    mock_fetch, mock_narrate, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    monkeypatch.setenv("MARKETSIGNAL_THESIS_HISTORY_DIR", str(tmp_path / "thesis"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key-for-test")
    mock_fetch.return_value = FAKE_FINANCIALS

    def _narrative(catalyst):
        return {
            "bull_case": "Strong growth.",
            "bear_case": "Rich valuation.",
            "confidence": "Medium",
            "key_evidence": ["Valuation"],
            "catalysts": [{"catalyst": catalyst, "claim_type": "Fact", "based_on": "Growth"}],
            "risk_factors": [
                {"factor": "High P/E", "claim_type": "Fact", "based_on": "Valuation"}
            ],
            "what_would_change_my_mind": ["If revenue growth turns negative"],
        }

    mock_narrate.return_value = _narrative("Earnings report")
    client.post("/research", data={"ticker": "AAPL", "use_ai": "1"})

    mock_narrate.return_value = _narrative("Product launch")
    response = client.post("/research", data={"ticker": "AAPL", "use_ai": "1"})

    assert response.status_code == 200
    assert "What changed in the thesis since 2026-01-01" in response.text
    assert "Product launch" in response.text
    assert "Earnings report" in response.text
    assert "thesis-delta-added" in response.text
    assert "thesis-delta-removed" in response.text


@patch("marketsignal.ai.narrator.generate_narrative")
@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_shows_claim_accuracy_and_track_record(
    mock_fetch, mock_narrate, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    monkeypatch.setenv("MARKETSIGNAL_THESIS_HISTORY_DIR", str(tmp_path / "thesis"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key-for-test")
    mock_fetch.return_value = FAKE_FINANCIALS

    first_narrative = {
        "bull_case": "Strong growth.",
        "bear_case": "Rich valuation.",
        "confidence": "Medium",
        "key_evidence": ["Valuation"],
        "catalysts": [],
        "risk_factors": [
            {"factor": "High P/E", "claim_type": "Fact", "based_on": "Valuation"}
        ],
        "what_would_change_my_mind": [],
    }
    second_narrative = {
        **first_narrative,
        "claim_accuracy_check": [
            {"claim": "High P/E", "status": "Held up", "explanation": "P/E is still elevated."}
        ],
    }

    mock_narrate.return_value = first_narrative
    client.post("/research", data={"ticker": "AAPL", "use_ai": "1"})

    mock_narrate.return_value = second_narrative
    response = client.post("/research", data={"ticker": "AAPL", "use_ai": "1"})

    assert response.status_code == 200
    assert "Track record" in response.text
    assert "1 of 1 judged fundamental claims" in response.text
    assert "claim-status-held-up" in response.text
    assert "P/E is still elevated." in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_journal_add_then_shows_on_report(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    monkeypatch.setenv("MARKETSIGNAL_JOURNAL_DIR", str(tmp_path / "journal"))
    mock_fetch.return_value = FAKE_FINANCIALS

    add_response = client.post(
        "/journal/add",
        data={"ticker": "aapl", "note": "Watching for Q2 guidance."},
        follow_redirects=False,
    )
    assert add_response.status_code == 303
    assert add_response.headers["location"] == "/app?ticker=AAPL"

    response = client.post("/research", data={"ticker": "AAPL"})

    assert response.status_code == 200
    assert "Watching for Q2 guidance." in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_journal_ignores_blank_note(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    monkeypatch.setenv("MARKETSIGNAL_JOURNAL_DIR", str(tmp_path / "journal"))
    mock_fetch.return_value = FAKE_FINANCIALS

    client.post("/journal/add", data={"ticker": "AAPL", "note": "   "}, follow_redirects=False)
    response = client.post("/research", data={"ticker": "AAPL"})

    assert "No notes yet" in response.text


FAKE_MSFT = RawFinancials(
    ticker="MSFT",
    company_name="Microsoft Corporation",
    sector="Technology",
    industry="Software",
    as_of="2026-01-01",
    current_price=400,
    trailing_pe=30,
    revenue_growth=0.15,
)


def test_portfolios_list_shows_empty_state(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_PORTFOLIOS_DIR", str(tmp_path))

    response = client.get("/portfolios")

    assert response.status_code == 200
    assert "No portfolios yet" in response.text


def test_portfolios_save_redirects_to_review(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_PORTFOLIOS_DIR", str(tmp_path))

    response = client.post(
        "/portfolios/save",
        data={"name": "Growth Picks", "tickers": "aapl, msft"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/portfolios/growth-picks/review"


def test_portfolios_save_with_blank_tickers_creates_empty_portfolio(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_PORTFOLIOS_DIR", str(tmp_path))

    response = client.post(
        "/portfolios/save", data={"name": "Empty", "tickers": ""}, follow_redirects=False
    )

    assert response.status_code == 303  # not a 422 -- tickers is optional, not required


@patch("marketsignal.web.app.fetch_raw_financials")
def test_portfolio_review_shows_aggregate_and_holdings(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_PORTFOLIOS_DIR", str(tmp_path / "portfolios"))
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    client.post(
        "/portfolios/save",
        data={"name": "Growth Picks", "tickers": "AAPL, MSFT"},
        follow_redirects=False,
    )
    mock_fetch.side_effect = [FAKE_FINANCIALS, FAKE_MSFT]

    response = client.get("/portfolios/growth-picks/review")

    assert response.status_code == 200
    assert "Growth Picks" in response.text
    assert "Apple Inc." in response.text
    assert "Microsoft Corporation" in response.text
    assert "Portfolio Signal" in response.text
    assert "Sector concentration" in response.text
    assert "Technology: 2 (100%)" in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_portfolio_review_handles_one_bad_ticker_without_failing(
    mock_fetch, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_PORTFOLIOS_DIR", str(tmp_path / "portfolios"))
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    client.post(
        "/portfolios/save",
        data={"name": "Mixed", "tickers": "AAPL BOGUS"},
        follow_redirects=False,
    )
    mock_fetch.side_effect = [FAKE_FINANCIALS, TickerNotFoundError("BOGUS")]

    response = client.get("/portfolios/mixed/review")

    assert response.status_code == 200
    assert "Could not fetch data for: BOGUS" in response.text
    assert "Apple Inc." in response.text  # the good ticker still renders


def test_portfolio_review_empty_portfolio_shows_graceful_message(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_PORTFOLIOS_DIR", str(tmp_path))
    client.post(
        "/portfolios/save", data={"name": "Empty", "tickers": ""}, follow_redirects=False
    )

    response = client.get("/portfolios/empty/review")

    assert response.status_code == 200
    assert "No tickers could be scored yet" in response.text


def test_portfolio_review_unknown_slug_redirects_to_list(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_PORTFOLIOS_DIR", str(tmp_path))

    response = client.get("/portfolios/does-not-exist/review", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/portfolios"


def test_learn_page_has_an_entry_with_a_diagram_for_every_concept():
    from marketsignal.education import CONCEPTS, learn_sections

    response = client.get("/learn")

    assert response.status_code == 200
    assert "The 0" in response.text and "scale" in response.text  # intro section
    for concept in CONCEPTS.values():
        assert f'id="{concept.anchor}"' in response.text
        # explanation text is rendered (first clause, apostrophe-free slice)
        assert concept.explanation[:40].split("'")[0] in response.text
    # one SVG diagram per concept, at least
    assert response.text.count("<svg") >= len(learn_sections())
    for section in learn_sections():
        assert f">{section['category'].title}<" in response.text


def test_learn_is_linked_from_the_nav():
    response = client.get("/")

    assert 'href="/learn"' in response.text


def _rising_series(start: float, end: float, days: int = 300) -> list[PricePoint]:
    last = dt.date.today()
    return [
        PricePoint(
            date=(last - dt.timedelta(days=days - 1 - i)).isoformat(),
            close=start + (end - start) * i / (days - 1),
        )
        for i in range(days)
    ]


@patch("marketsignal.web.app.fetch_price_history")
@patch("marketsignal.web.app.fetch_raw_financials")
def test_portfolio_review_shows_performance_section(
    mock_fetch, mock_history, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_PORTFOLIOS_DIR", str(tmp_path / "portfolios"))
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    client.post(
        "/portfolios/save",
        data={"name": "Movers", "tickers": "AAPL, MSFT"},
        follow_redirects=False,
    )
    mock_fetch.side_effect = [FAKE_FINANCIALS, FAKE_MSFT]
    mock_history.side_effect = [
        _rising_series(100.0, 150.0),  # AAPL +50%
        _rising_series(200.0, 180.0),  # MSFT -10%
    ]

    response = client.get("/portfolios/movers/review?period=1Y")

    assert response.status_code == 200
    assert ">Performance<" in response.text
    assert "1 up, 1 down, 0 flat" in response.text
    assert "+50.0%" in response.text
    assert "-10.0%" in response.text
    # the requested period is the active toggle
    assert 'range-btn range-btn-active"' in response.text
    assert "review?period=6M" in response.text  # other periods are linked


@patch("marketsignal.web.app.fetch_price_history")
@patch("marketsignal.web.app.fetch_raw_financials")
def test_portfolio_review_performance_lists_tickers_without_history_as_excluded(
    mock_fetch, mock_history, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_PORTFOLIOS_DIR", str(tmp_path / "portfolios"))
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    client.post(
        "/portfolios/save",
        data={"name": "Partial", "tickers": "AAPL, MSFT"},
        follow_redirects=False,
    )
    mock_fetch.side_effect = [FAKE_FINANCIALS, FAKE_MSFT]
    mock_history.side_effect = [_rising_series(100.0, 120.0), []]

    response = client.get("/portfolios/partial/review")

    assert response.status_code == 200
    assert "Excluded (too little price history" in response.text
    assert "MSFT" in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_report_page_is_marked_for_the_print_stylesheet(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS

    response = client.post("/research", data={"ticker": "AAPL"})

    assert response.status_code == 200
    assert '<body class="page-report">' in response.text
    assert 'class="back-link"' in response.text  # the hook the print rules hide it by


def test_marketing_pages_are_not_marked_for_the_print_stylesheet():
    # the print rules are report-only; the marketing pages must not inherit them
    assert "page-report" not in client.get("/").text
    assert "page-report" not in client.get("/learn").text


def test_print_stylesheet_hides_chrome_and_forces_black_on_white():
    css = client.get("/static/style.css").text

    assert "@media print" in css
    print_block = css.split("@media print")[1]

    # interactive-only chrome is hidden on paper
    for selector in (
        ".site-nav",
        ".back-link",
        ".export-links",
        ".range-toggle",
        ".journal-form",
        ".info-tip-wrap",
    ):
        assert f"body.page-report {selector}" in print_block

    # a dark-themed screen still prints black on white
    assert ':root[data-theme="dark"]' in print_block
    assert "--text: #000000;" in print_block
    assert "--page-bg: #ffffff;" in print_block

    # sparklines are re-stroked, and page breaks are handled
    assert "body.page-report .sparkline polyline" in print_block
    assert "display: table-header-group;" in print_block
    assert "page-break-inside: avoid;" in print_block


@patch("marketsignal.web.app.fetch_raw_financials")
def test_report_tables_carry_the_mobile_reflow_hooks(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS

    response = client.post("/research", data={"ticker": "AAPL"})

    assert response.status_code == 200
    # the card reflow keys off this class and the per-cell labels
    assert 'class="metric-table" role="table"' in response.text
    assert 'data-label="Value"' in response.text
    assert 'data-label="Signal"' in response.text
    # display: block strips native table semantics, so the roles must be explicit
    assert 'role="rowgroup"' in response.text
    assert 'scope="col" role="columnheader"' in response.text
    assert 'role="cell"' in response.text
    # no bare <table> left on the report to reflow inconsistently
    assert "<table>" not in response.text


def test_metric_tables_reflow_to_cards_on_narrow_screens():
    css = client.get("/static/style.css").text

    assert "@media screen and (max-width: 560px)" in css
    mobile_block = css.split("@media screen and (max-width: 560px)")[1]

    # rows become cards, header row is visually hidden rather than dropped
    assert ".metric-table td { display: block" in mobile_block.replace("\n", " ")
    assert "clip-path: inset(50%);" in mobile_block
    assert "content: attr(data-label);" in mobile_block
    # type is not shrunk below the desktop table size to make things fit
    assert "font-size: 0.95rem;" in mobile_block
    # the tooltip marker gets a real touch target and stops overflowing
    assert ".info-tip::after" in mobile_block
    assert "max-width: min(260px, calc(100vw - 2rem));" in mobile_block


def test_portfolios_delete_removes_it_and_redirects(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_PORTFOLIOS_DIR", str(tmp_path))
    client.post(
        "/portfolios/save", data={"name": "Growth Picks", "tickers": "AAPL"},
        follow_redirects=False,
    )

    response = client.post("/portfolios/growth-picks/delete", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/portfolios"
    list_response = client.get("/portfolios")
    assert "No portfolios yet" in list_response.text
    assert 'href="/portfolios/growth-picks/review"' not in list_response.text


# ---------- Thesis depth ----------


def test_app_form_offers_a_thesis_length_picker():
    response = client.get("/app")

    assert 'name="depth"' in response.text
    for label in ("Quick take", "Standard", "Deep dive"):
        assert label in response.text


@patch("marketsignal.ai.narrator.generate_narrative")
@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_passes_the_chosen_depth_to_the_narrator(
    mock_fetch, mock_narrate, monkeypatch, tmp_path
):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    monkeypatch.setenv("MARKETSIGNAL_THESIS_HISTORY_DIR", str(tmp_path / "thesis"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key-for-test")
    mock_fetch.return_value = FAKE_FINANCIALS
    mock_narrate.return_value = {
        "bull_case": "Strong growth.",
        "bear_case": "Rich valuation.",
        "confidence": "Medium",
        "key_evidence": ["Valuation"],
        "catalysts": [],
        "risk_factors": [],
        "what_would_change_my_mind": [],
    }

    client.post("/research", data={"ticker": "AAPL", "use_ai": "1", "depth": "deep"})
    client.post("/research", data={"ticker": "AAPL", "use_ai": "1", "depth": "epic"})

    depths = [call.kwargs["depth"] for call in mock_narrate.call_args_list]
    assert depths == ["deep", "standard"]


# ---------- Sector-relative signal ----------


@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_shows_the_sector_relative_signal(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS

    response = client.post("/research", data={"ticker": "AAPL"})

    assert "<dt>Sector-relative signal</dt>" in response.text
    assert "vs. Technology norms" in response.text
    assert 'data-label="vs. sector"' in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_research_shows_na_for_a_ticker_without_a_sector(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = replace(FAKE_FINANCIALS, ticker="SPY", sector=None)

    response = client.post("/research", data={"ticker": "SPY"})

    assert "typical for ETFs" in response.text
    assert 'data-label="vs. sector"' not in response.text


@patch("marketsignal.web.app.fetch_raw_financials")
def test_export_json_includes_the_sector_relative_signal(mock_fetch, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    mock_fetch.return_value = FAKE_FINANCIALS

    payload = json.loads(client.get("/export/AAPL?format=json").text)

    assert payload["sector_relative"]["sector"] == "Technology"


@patch("marketsignal.web.app.fetch_raw_financials")
def test_history_still_records_the_absolute_score_only(mock_fetch, monkeypatch, tmp_path):
    from marketsignal.history import load_history
    from marketsignal.scoring import score_financials

    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    mock_fetch.return_value = FAKE_FINANCIALS

    client.post("/research", data={"ticker": "AAPL"})

    (snapshot,) = load_history("AAPL")
    assert snapshot.overall_score == score_financials(FAKE_FINANCIALS).overall_score
