"""Tests for the configurable scoring thresholds (docs/enhancements.md #5).

The first test here is the load-bearing one: it pins the exact per-metric
scores and overall score the engine produced before thresholds became
configurable, against hand-computed expectations from the table in
docs/scoring_methodology.md. If making thresholds overridable had changed
any default behavior, that test would fail.
"""

import pytest

from marketsignal.cli import main
from marketsignal.models import RawFinancials
from marketsignal.scoring import score_financials
from marketsignal.scoring_config import (
    DEFAULT_THRESHOLDS,
    ScoringOverrideError,
    load_threshold_table,
    override_path,
)

# One ticker whose values land in a different band for almost every metric,
# so a shifted threshold anywhere shows up as a changed score.
MIXED_FINANCIALS = RawFinancials(
    ticker="MIX",
    company_name="Mixed Signals Inc",
    sector="Technology",
    industry="Software",
    as_of="2026-01-01",
    current_price=100,
    fifty_two_week_low=80,
    fifty_two_week_high=130,
    trailing_pe=18,
    price_to_book=2.0,
    price_to_sales=7.0,
    peg_ratio=1.2,
    revenue_growth=0.12,
    earnings_growth=0.03,
    gross_margin=0.40,
    operating_margin=0.06,
    return_on_equity=0.09,
    debt_to_equity=120,
    current_ratio=1.1,
    price_change_12mo=0.05,
    price_change_3mo=-0.08,
)

# Hand-computed from the threshold tables in docs/scoring_methodology.md.
EXPECTED_DEFAULT_METRIC_SCORES = {
    "trailing_pe": 2,  # 18 -- not < 15, but < 25
    "price_to_book": 3,  # 2.0 -- not < 1, but < 3
    "price_to_sales": 1,  # 7.0 -- not < 6, but < 10
    "peg_ratio": 3,  # 1.2 -- not < 1, but < 1.5
    "revenue_growth": 3,  # 0.12 -- not >= 0.20, but >= 0.10
    "earnings_growth": 1,  # 0.03 -- not >= 0.05, but >= 0
    "gross_margin": 3,  # 0.40 -- not >= 0.50, but >= 0.35
    "operating_margin": 2,  # 0.06 -- not >= 0.15, but >= 0.05
    "return_on_equity": 2,  # 0.09 -- not >= 0.15, but >= 0.08
    "debt_to_equity": 2,  # 120 -- not < 100, but < 150
    "current_ratio": 2,  # 1.1 -- not >= 1.5, but >= 1
    "price_change_12mo": 2,  # 0.05 -- not >= 0.15, but >= 0
    "price_change_3mo": 1,  # -0.08 -- not >= -0.05, but >= -0.15
    "pct_of_52wk_range": 2,  # (100-80)/(130-80) = 0.40 -- not >= 0.60, but >= 0.40
}

EXPECTED_DEFAULT_CATEGORY_SCORES = {
    "valuation": 2.25,  # (2+3+1+3)/4
    "growth": 2.0,  # (3+1)/2
    "profitability": 7 / 3,  # (3+2+2)/3
    "financial_health": 2.0,  # (2+2)/2
    "momentum": 5 / 3,  # (2+1+2)/3
}


def _metric_scores(result) -> dict[str, int | None]:
    return {
        metric.key: metric.score
        for category in result.category_scores
        for metric in category.metric_scores
    }


def _write_overrides(tmp_path, monkeypatch, body: str):
    path = tmp_path / "scoring_overrides.yaml"
    path.write_text(body, encoding="utf-8")
    monkeypatch.setenv("MARKETSIGNAL_SCORING_OVERRIDES", str(path))
    return path


# --- no override file: unchanged behavior ---------------------------------


def test_no_override_file_scores_exactly_as_before():
    """Regression guard: these are the scores the hardcoded engine produced."""
    result = score_financials(MIXED_FINANCIALS)

    assert _metric_scores(result) == EXPECTED_DEFAULT_METRIC_SCORES
    for category in result.category_scores:
        assert category.score == pytest.approx(EXPECTED_DEFAULT_CATEGORY_SCORES[category.id])
    assert result.overall_score == pytest.approx(2.05)
    assert result.tier == "Average"
    assert result.threshold_overrides == ()


def test_default_table_matches_documented_cutoffs():
    """A transcription check on the numbers moved out of scoring.py. These are
    also the numbers in docs/scoring_methodology.md -- change them in both
    places or neither."""
    assert {key: spec.cutoffs for key, spec in DEFAULT_THRESHOLDS.items()} == {
        "trailing_pe": (10, 15, 25, 40),
        "price_to_book": (1, 3, 5, 8),
        "price_to_sales": (1, 3, 6, 10),
        "peg_ratio": (1, 1.5, 2, 3),
        "revenue_growth": (0.20, 0.10, 0.05, 0),
        "earnings_growth": (0.20, 0.10, 0.05, 0),
        "gross_margin": (0.50, 0.35, 0.20, 0.05),
        "operating_margin": (0.25, 0.15, 0.05, 0),
        "return_on_equity": (0.25, 0.15, 0.08, 0),
        "debt_to_equity": (50, 100, 150, 250),
        "current_ratio": (2, 1.5, 1, 0.75),
        "price_change_12mo": (0.30, 0.15, 0, -0.15),
        "price_change_3mo": (0.15, 0.05, -0.05, -0.15),
        "pct_of_52wk_range": (0.80, 0.60, 0.40, 0.20),
    }


def test_table_covers_every_metric_the_engine_reports():
    """Catches a metric or category added to scoring.py without a threshold
    entry, which would otherwise KeyError only at runtime."""
    result = score_financials(MIXED_FINANCIALS)

    reported = {
        metric.key: (category.id, metric.label)
        for category in result.category_scores
        for metric in category.metric_scores
    }
    assert set(reported) == set(DEFAULT_THRESHOLDS)
    for key, (category_id, label) in reported.items():
        assert DEFAULT_THRESHOLDS[key].category == category_id
        assert DEFAULT_THRESHOLDS[key].label == label


def test_absent_override_file_is_not_created(tmp_path, monkeypatch):
    path = tmp_path / "scoring_overrides.yaml"
    monkeypatch.setenv("MARKETSIGNAL_SCORING_OVERRIDES", str(path))

    table = load_threshold_table()

    assert table.overridden_keys == ()
    assert table.source_path is None
    assert not path.exists()
    assert override_path() == path


def test_empty_override_file_falls_back_to_defaults(tmp_path, monkeypatch):
    _write_overrides(tmp_path, monkeypatch, "# nothing set yet\n")

    result = score_financials(MIXED_FINANCIALS)

    assert result.threshold_overrides == ()
    assert _metric_scores(result) == EXPECTED_DEFAULT_METRIC_SCORES


# --- a valid override file -------------------------------------------------


def test_valid_override_changes_only_the_overridden_metric(tmp_path, monkeypatch):
    # 18 now clears the top band (<= 20), so trailing_pe goes 2 -> 4
    _write_overrides(
        tmp_path,
        monkeypatch,
        "thresholds:\n  trailing_pe: [20, 25, 30, 45]\n",
    )

    result = score_financials(MIXED_FINANCIALS)
    scores = _metric_scores(result)

    assert scores["trailing_pe"] == 4
    assert {k: v for k, v in scores.items() if k != "trailing_pe"} == {
        k: v for k, v in EXPECTED_DEFAULT_METRIC_SCORES.items() if k != "trailing_pe"
    }

    categories = {c.id: c.score for c in result.category_scores}
    assert categories["valuation"] == pytest.approx(2.75)  # (4+3+1+3)/4
    for category_id, expected in EXPECTED_DEFAULT_CATEGORY_SCORES.items():
        if category_id != "valuation":
            assert categories[category_id] == pytest.approx(expected)
    assert result.overall_score == pytest.approx(2.15)
    assert result.threshold_overrides == ("trailing_pe",)


def test_multiple_overrides_are_reported_in_scoring_order(tmp_path, monkeypatch):
    _write_overrides(
        tmp_path,
        monkeypatch,
        "thresholds:\n  revenue_growth: [0.30, 0.15, 0.08, 0.0]\n  price_to_book: [2, 4, 6, 9]\n",
    )

    result = score_financials(MIXED_FINANCIALS)

    # file order was growth-then-valuation; output follows the scoring order
    assert result.threshold_overrides == ("price_to_book", "revenue_growth")
    scores = _metric_scores(result)
    assert scores["price_to_book"] == 4  # 2.0 <= 2
    assert scores["revenue_growth"] == 2  # 0.12 -- not >= 0.15, but >= 0.08


def test_explicit_table_argument_ignores_whatever_is_on_disk(tmp_path, monkeypatch):
    _write_overrides(tmp_path, monkeypatch, "thresholds:\n  trailing_pe: [20, 25, 30, 45]\n")
    from marketsignal.scoring_config import ThresholdTable

    result = score_financials(MIXED_FINANCIALS, thresholds=ThresholdTable())

    assert _metric_scores(result) == EXPECTED_DEFAULT_METRIC_SCORES
    assert result.threshold_overrides == ()


# --- malformed override files are hard errors ------------------------------


def test_unknown_metric_key_raises_instead_of_scoring_silently(tmp_path, monkeypatch):
    _write_overrides(tmp_path, monkeypatch, "thresholds:\n  trailing_pee: [20, 25, 30, 45]\n")

    with pytest.raises(ScoringOverrideError) as exc:
        score_financials(MIXED_FINANCIALS)

    assert "trailing_pee" in str(exc.value)
    assert "trailing_pe" in str(exc.value)  # the valid-key list is included


def test_unknown_top_level_key_raises(tmp_path, monkeypatch):
    _write_overrides(tmp_path, monkeypatch, "threshold:\n  trailing_pe: [20, 25, 30, 45]\n")

    with pytest.raises(ScoringOverrideError, match="unsupported top-level key"):
        load_threshold_table()


def test_wrong_number_of_cutoffs_raises(tmp_path, monkeypatch):
    _write_overrides(tmp_path, monkeypatch, "thresholds:\n  trailing_pe: [20, 25, 30]\n")

    with pytest.raises(ScoringOverrideError, match="exactly 4 cutoffs"):
        load_threshold_table()


def test_non_numeric_cutoff_raises(tmp_path, monkeypatch):
    _write_overrides(tmp_path, monkeypatch, "thresholds:\n  trailing_pe: [20, cheap, 30, 45]\n")

    with pytest.raises(ScoringOverrideError, match="must all be numbers"):
        load_threshold_table()


def test_cutoffs_not_a_list_raises(tmp_path, monkeypatch):
    _write_overrides(tmp_path, monkeypatch, "thresholds:\n  trailing_pe: 20\n")

    with pytest.raises(ScoringOverrideError, match="must be a list of 4 numbers"):
        load_threshold_table()


def test_misordered_cutoffs_raise_rather_than_leaving_a_dead_band(tmp_path, monkeypatch):
    # lower-is-better cutoffs must ascend; descending ones make bands unreachable
    _write_overrides(tmp_path, monkeypatch, "thresholds:\n  trailing_pe: [40, 25, 15, 10]\n")

    with pytest.raises(ScoringOverrideError, match="strictly ascending"):
        load_threshold_table()


def test_misordered_higher_is_better_cutoffs_raise(tmp_path, monkeypatch):
    _write_overrides(
        tmp_path, monkeypatch, "thresholds:\n  gross_margin: [0.05, 0.20, 0.35, 0.5]\n"
    )

    with pytest.raises(ScoringOverrideError, match="strictly descending"):
        load_threshold_table()


def test_thresholds_not_a_mapping_raises(tmp_path, monkeypatch):
    _write_overrides(tmp_path, monkeypatch, "thresholds:\n  - trailing_pe\n")

    with pytest.raises(ScoringOverrideError, match="must be a mapping"):
        load_threshold_table()


def test_top_level_not_a_mapping_raises(tmp_path, monkeypatch):
    _write_overrides(tmp_path, monkeypatch, "- trailing_pe\n")

    with pytest.raises(ScoringOverrideError, match="must contain a mapping"):
        load_threshold_table()


def test_unparseable_yaml_raises(tmp_path, monkeypatch):
    _write_overrides(tmp_path, monkeypatch, "thresholds:\n  trailing_pe: [20, 25,\n")

    with pytest.raises(ScoringOverrideError, match="not valid YAML"):
        load_threshold_table()


# --- visibility: the CLI and the report say which thresholds are active ----


def test_thresholds_command_lists_defaults(capsys):
    assert main(["thresholds"]) == 0

    out = capsys.readouterr().out
    assert "not present -- using documented defaults" in out
    assert "Trailing P/E (trailing_pe): score 4 at <= 10" in out
    assert "Position in 52-Week Range (pct_of_52wk_range): score 4 at >= 0.8" in out
    assert "Financial Health" in out
    assert "MARKETSIGNAL_SCORING_OVERRIDES" in out


def test_thresholds_command_marks_overridden_metrics(tmp_path, monkeypatch, capsys):
    path = _write_overrides(tmp_path, monkeypatch, "thresholds:\n  trailing_pe: [20, 25, 30, 45]\n")

    assert main(["thresholds"]) == 0

    out = capsys.readouterr().out
    assert str(path) in out
    assert "Overriding 1 metric(s)" in out
    assert "* Trailing P/E (trailing_pe): score 4 at <= 20" in out
    assert "  Price / Book (price_to_book): score 4 at <= 1" in out


def test_thresholds_command_reports_a_malformed_file_and_exits_nonzero(
    tmp_path, monkeypatch, capsys
):
    _write_overrides(tmp_path, monkeypatch, "thresholds:\n  nope: [1, 2, 3, 4]\n")

    assert main(["thresholds"]) == 1

    err = capsys.readouterr().err
    assert "invalid scoring override file" in err
    assert "nope" in err


def test_markdown_report_notes_active_overrides(tmp_path, monkeypatch):
    from marketsignal.report.markdown import render

    _write_overrides(tmp_path, monkeypatch, "thresholds:\n  trailing_pe: [20, 25, 30, 45]\n")

    report = render(score_financials(MIXED_FINANCIALS))

    assert "**Non-default thresholds:** trailing_pe" in report
    assert "scoring_overrides.yaml" in report


def test_markdown_report_says_nothing_when_no_overrides_are_active():
    from marketsignal.report.markdown import render

    report = render(score_financials(MIXED_FINANCIALS))

    assert "Non-default thresholds" not in report


def _web_report(tmp_path, monkeypatch):
    from unittest.mock import patch

    from fastapi.testclient import TestClient

    from marketsignal.web.app import app

    monkeypatch.setenv("MARKETSIGNAL_HISTORY_DIR", str(tmp_path / "history"))
    monkeypatch.setenv("MARKETSIGNAL_FAVORITES_DIR", str(tmp_path / "favorites"))
    with patch("marketsignal.web.app.fetch_raw_financials", return_value=MIXED_FINANCIALS):
        return TestClient(app).post("/research", data={"ticker": "MIX"})


def test_web_report_shows_active_overrides(tmp_path, monkeypatch):
    _write_overrides(tmp_path, monkeypatch, "thresholds:\n  trailing_pe: [20, 25, 30, 45]\n")

    response = _web_report(tmp_path, monkeypatch)

    assert response.status_code == 200
    assert "Non-default thresholds" in response.text
    assert "trailing_pe" in response.text


def test_web_report_omits_the_row_when_no_overrides_are_active(tmp_path, monkeypatch):
    response = _web_report(tmp_path, monkeypatch)

    assert response.status_code == 200
    assert "Non-default thresholds" not in response.text
