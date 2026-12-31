"""Sector-relative signal: the same financials re-scored against cutoffs moved
toward the ticker's sector norms, shown beside the absolute signal."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from marketsignal.models import RawFinancials
from marketsignal.report.export import render_json
from marketsignal.report.markdown import render
from marketsignal.scoring import score_financials
from marketsignal.scoring_config import DEFAULT_THRESHOLDS, ThresholdTable
from marketsignal.sector_benchmarks import (
    MARKET_BASELINE,
    SECTOR_FUNDAMENTAL_BENCHMARKS,
    SECTOR_VALUATION_BENCHMARKS,
)
from marketsignal.sector_scoring import (
    MAX_SCALE,
    score_sector_relative,
    sector_threshold_table,
)

DEFAULTS = ThresholdTable()


def _financials(sector="Technology", **overrides):
    base = dict(
        ticker="SOFT",
        company_name="Software Co",
        sector=sector,
        industry="Software",
        as_of="2026-12-01",
        current_price=100.0,
        fifty_two_week_low=80.0,
        fifty_two_week_high=120.0,
        price_change_3mo=0.04,
        price_change_12mo=0.12,
        trailing_pe=30.0,
        price_to_book=7.0,
        price_to_sales=6.0,
        peg_ratio=2.0,
        revenue_growth=0.09,
        earnings_growth=0.10,
        gross_margin=0.45,
        operating_margin=0.18,
        return_on_equity=0.20,
        debt_to_equity=60.0,
        current_ratio=1.8,
    )
    base.update(overrides)
    return RawFinancials(**base)


def _cutoffs(sector, key, base=DEFAULTS):
    table, _ = sector_threshold_table(base, sector)
    return table[key].cutoffs


# ---------- the benchmark tables themselves ----------


def test_every_benchmarked_metric_is_a_real_scoring_metric_with_a_baseline():
    for sector, medians in {**SECTOR_VALUATION_BENCHMARKS, **SECTOR_FUNDAMENTAL_BENCHMARKS}.items():
        for key in medians:
            assert key in DEFAULT_THRESHOLDS, (sector, key)
    assert set(MARKET_BASELINE) <= set(DEFAULT_THRESHOLDS)
    for medians in SECTOR_FUNDAMENTAL_BENCHMARKS.values():
        assert set(medians) <= set(MARKET_BASELINE)


def test_every_valuation_sector_also_has_fundamental_benchmarks():
    assert set(SECTOR_FUNDAMENTAL_BENCHMARKS) == set(SECTOR_VALUATION_BENCHMARKS)


# ---------- how cutoffs move ----------


def test_multiples_scale_by_sector_over_market():
    # Technology P/E median 28 vs market 20 -> 1.4x as lenient
    assert _cutoffs("Technology", "trailing_pe") == pytest.approx((14, 21, 35, 56))


def test_scale_factor_is_clamped():
    # Technology P/B median 8.0 vs market 3.5 would be 2.29x; clamped to 2.0
    defaults = DEFAULT_THRESHOLDS["price_to_book"].cutoffs
    assert _cutoffs("Technology", "price_to_book") == pytest.approx(
        tuple(c * MAX_SCALE for c in defaults)
    )


def test_growth_cutoffs_shift_rather_than_scale():
    # Technology revenue growth 10% vs market 6% -> every cutoff +4 points
    defaults = DEFAULT_THRESHOLDS["revenue_growth"].cutoffs
    assert _cutoffs("Technology", "revenue_growth") == pytest.approx(
        tuple(c + 0.04 for c in defaults)
    )


def test_momentum_is_never_adjusted():
    for sector in SECTOR_VALUATION_BENCHMARKS:
        for key in ("price_change_12mo", "price_change_3mo", "pct_of_52wk_range"):
            assert _cutoffs(sector, key) == DEFAULT_THRESHOLDS[key].cutoffs


def test_metrics_a_sector_leaves_out_keep_market_cutoffs():
    for key in ("gross_margin", "debt_to_equity", "current_ratio"):
        assert _cutoffs("Financial Services", key) == DEFAULT_THRESHOLDS[key].cutoffs


@pytest.mark.parametrize("sector", sorted(SECTOR_VALUATION_BENCHMARKS))
def test_adjusted_cutoffs_stay_ordered_for_their_direction(sector):
    table, _ = sector_threshold_table(DEFAULTS, sector)
    for key, spec in table.metrics.items():
        c = spec.cutoffs
        if spec.higher_is_better:
            assert list(c) == sorted(c, reverse=True), (sector, key, c)
        else:
            assert list(c) == sorted(c), (sector, key, c)


def test_user_overrides_carry_into_the_sector_table():
    spec = DEFAULT_THRESHOLDS["trailing_pe"]
    base = ThresholdTable(
        metrics={**DEFAULT_THRESHOLDS, "trailing_pe": replace(spec, cutoffs=(20, 30, 40, 50))},
        overridden_keys=("trailing_pe",),
    )

    assert _cutoffs("Technology", "trailing_pe", base) == pytest.approx((28, 42, 56, 70))


# ---------- the score ----------


def test_unknown_or_missing_sector_has_no_sector_relative_score():
    assert score_sector_relative(_financials(sector=None), DEFAULTS) is None
    assert score_sector_relative(_financials(sector="Crypto Miners"), DEFAULTS) is None


def test_the_absolute_score_is_untouched():
    f = _financials()
    before = score_financials(f, DEFAULTS)

    score_sector_relative(f, DEFAULTS)

    assert score_financials(f, DEFAULTS) == before


def test_a_normal_tech_valuation_scores_better_against_tech_peers():
    f = _financials()  # P/E 30, P/S 6: pricey for the market, ordinary for software

    absolute = {c.id: c.score for c in score_financials(f, DEFAULTS).category_scores}
    sector = {
        c.id: c.score for c in score_sector_relative(f, DEFAULTS).result.category_scores
    }

    assert sector["valuation"] > absolute["valuation"]
    assert sector["momentum"] == absolute["momentum"]


def test_a_tech_margin_that_is_fine_for_the_market_scores_worse_against_tech_peers():
    f = _financials()  # 45% gross margin: above the market's 40%, below software's 60%

    absolute = {c.id: c.score for c in score_financials(f, DEFAULTS).category_scores}
    sector = {
        c.id: c.score for c in score_sector_relative(f, DEFAULTS).result.category_scores
    }

    assert sector["profitability"] < absolute["profitability"]


def test_adjusted_metrics_lists_what_moved():
    sr = score_sector_relative(_financials(sector="Financial Services"), DEFAULTS)

    assert "trailing_pe" in sr.adjusted_metrics
    assert "gross_margin" not in sr.adjusted_metrics
    assert "price_change_12mo" not in sr.adjusted_metrics


# ---------- surfaces ----------


def test_json_export_carries_the_sector_relative_score():
    f = _financials()
    result = score_financials(f, DEFAULTS)

    payload = json.loads(render_json(result, (), score_sector_relative(f, DEFAULTS)))

    assert payload["sector_relative"]["sector"] == "Technology"
    assert set(payload["sector_relative"]["category_scores"]) == {
        c.id for c in result.category_scores
    }
    assert json.loads(render_json(result))["sector_relative"] is None


def test_markdown_report_shows_the_sector_relative_line(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETSIGNAL_SCORING_OVERRIDES", str(tmp_path / "none.yaml"))

    text = render(score_financials(_financials()))

    assert "**Sector-relative signal:**" in text
    assert "vs. Technology norms" in text
    assert "**Overall Signal:**" in text.split("**Sector-relative signal:**")[0]
    assert text.split("**Sector-relative signal:**")[0].endswith("  \n")


# ---------- the methodology doc can't drift from the code ----------

_DOC_COLUMNS = (
    "revenue_growth",
    "earnings_growth",
    "gross_margin",
    "operating_margin",
    "return_on_equity",
    "debt_to_equity",
    "current_ratio",
)


def _parse_doc_cell(raw):
    raw = raw.strip()
    if raw == "--":
        return None
    if raw.endswith("%"):
        return round(float(raw[:-1]) / 100, 6)
    return float(raw)


def test_methodology_doc_sector_table_matches_the_code():
    text = Path("docs/scoring_methodology.md").read_text(encoding="utf-8")
    section = text.split("## Sector-relative signal", 1)[1].split("\n## ", 1)[0]
    rows = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in section.splitlines()
        if line.startswith("| ") and not line.startswith("| Sector")
    ]
    documented = {row[0]: dict(zip(_DOC_COLUMNS, map(_parse_doc_cell, row[1:]))) for row in rows}

    baseline = documented.pop("*Market baseline*")
    assert baseline == {k: pytest.approx(MARKET_BASELINE[k]) for k in _DOC_COLUMNS}
    assert set(documented) == set(SECTOR_FUNDAMENTAL_BENCHMARKS)
    for sector, values in documented.items():
        code = SECTOR_FUNDAMENTAL_BENCHMARKS[sector]
        assert {k: v for k, v in values.items() if v is not None} == {
            k: pytest.approx(v) for k, v in code.items()
        }, sector
