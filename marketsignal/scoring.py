"""Pure deterministic scoring engine: RawFinancials -> ScoreResult.

No network calls -- this is what makes the scoring fully unit-testable and
explainable independent of the AI narrator layer, exactly like RiskLens's
scoring.py. Given a ThresholdTable the engine is still pure; the only I/O is
reading the optional override file when a caller does not supply one (see
scoring_config.py), and tests pass a table in directly.

Every metric is scored 0-4 ("Weak" to "Strong") against a fixed, documented
threshold table -- there is no machine-learned model and no hidden curve. The
table itself lives in scoring_config.py, where a user can override
individual cutoffs via ~/.marketsignal/scoring_overrides.yaml without
editing this module; with no override file the thresholds and the resulting
scores are identical to what this engine has always produced. A missing
metric (common for ETFs, which lack income-statement data entirely) is
excluded from its category's average rather than scored as 0; see models.py
for why that differs from RiskLens's "missing = worst case" rule. If every
metric in a category is unavailable, that category is excluded from the
overall score the same way.
"""

from __future__ import annotations

from marketsignal.models import (
    SIGNAL_LEVELS,
    CategoryScore,
    MetricScore,
    RawFinancials,
    ScoreResult,
)
from marketsignal.scoring_config import ThresholdTable, load_threshold_table

TIER_BOUNDARIES = (
    (0.8, "Weak"),
    (1.6, "Below Average"),
    (2.4, "Average"),
    (3.2, "Above Average"),
    (float("inf"), "Strong"),
)


def tier_for_score(score: float) -> str:
    for boundary, tier in TIER_BOUNDARIES:
        if score < boundary:
            return tier
    return "Strong"


def signal_bucket(score: float) -> str:
    """Collapses the five-tier system to three CSS color buckets (strong /
    average / weak) for compact bar-chart displays, e.g. the portfolio
    review's category-average bars."""
    tier = tier_for_score(score)
    if tier in ("Strong", "Above Average"):
        return "strong"
    if tier == "Average":
        return "average"
    return "weak"


def _band(
    value: float | None, bands: list[tuple[float, int]], *, higher_is_better: bool
) -> int | None:
    """bands is a list of (threshold, score) pairs. For higher_is_better,
    bands are checked as value >= threshold, ordered highest threshold
    first. For lower_is_better, checked as value <= threshold, ordered
    lowest threshold first."""
    if value is None:
        return None
    for threshold, score in bands:
        if higher_is_better and value >= threshold:
            return score
        if not higher_is_better and value <= threshold:
            return score
    return 0


def _positive_or_none(value: float | None) -> float | None:
    """Ratios like P/E and PEG are only meaningful when positive -- a
    negative P/E (from negative earnings) isn't "cheap," it's a different
    situation entirely, so it's excluded rather than misleadingly scored."""
    if value is not None and value > 0:
        return value
    return None


def _pct_of_52wk_range(financials: RawFinancials) -> float | None:
    low, high, price = (
        financials.fifty_two_week_low,
        financials.fifty_two_week_high,
        financials.current_price,
    )
    if low is None or high is None or price is None or high <= low:
        return None
    return (price - low) / (high - low)


def _metric(
    thresholds: ThresholdTable, key: str, value: float | None, to_score: float | None
) -> MetricScore:
    """`value` is what gets reported to the reader; `to_score` is what runs
    through the threshold bands. They are the same for most metrics and
    differ only where a value is deliberately excluded from scoring while
    still being shown -- a negative P/E, say."""
    spec = thresholds[key]
    return MetricScore(
        key=key,
        label=spec.label,
        value=value,
        score=_band(to_score, spec.bands, higher_is_better=spec.higher_is_better),
    )


def _category_score(metric_scores: tuple[MetricScore, ...]) -> float | None:
    available = [m.score for m in metric_scores if m.score is not None]
    if not available:
        return None
    return sum(available) / len(available)


def score_financials(
    financials: RawFinancials, thresholds: ThresholdTable | None = None
) -> ScoreResult:
    """Scores one ticker. `thresholds` defaults to the user's effective
    threshold table (defaults, plus any overrides from
    ~/.marketsignal/scoring_overrides.yaml); pass one explicitly to score
    against a known table regardless of what is on disk."""
    t = thresholds if thresholds is not None else load_threshold_table()

    valuation_metrics = (
        _metric(
            t, "trailing_pe", financials.trailing_pe, _positive_or_none(financials.trailing_pe)
        ),
        _metric(t, "price_to_book", financials.price_to_book, financials.price_to_book),
        _metric(t, "price_to_sales", financials.price_to_sales, financials.price_to_sales),
        _metric(t, "peg_ratio", financials.peg_ratio, _positive_or_none(financials.peg_ratio)),
    )

    growth_metrics = (
        _metric(t, "revenue_growth", financials.revenue_growth, financials.revenue_growth),
        _metric(t, "earnings_growth", financials.earnings_growth, financials.earnings_growth),
    )

    profitability_metrics = (
        _metric(t, "gross_margin", financials.gross_margin, financials.gross_margin),
        _metric(t, "operating_margin", financials.operating_margin, financials.operating_margin),
        _metric(t, "return_on_equity", financials.return_on_equity, financials.return_on_equity),
    )

    financial_health_metrics = (
        _metric(t, "debt_to_equity", financials.debt_to_equity, financials.debt_to_equity),
        _metric(t, "current_ratio", financials.current_ratio, financials.current_ratio),
    )

    pct_range = _pct_of_52wk_range(financials)
    momentum_metrics = (
        _metric(t, "price_change_12mo", financials.price_change_12mo, financials.price_change_12mo),
        _metric(t, "price_change_3mo", financials.price_change_3mo, financials.price_change_3mo),
        _metric(t, "pct_of_52wk_range", pct_range, pct_range),
    )

    categories = (
        CategoryScore(
            "valuation", "Valuation", _category_score(valuation_metrics), valuation_metrics
        ),
        CategoryScore("growth", "Growth", _category_score(growth_metrics), growth_metrics),
        CategoryScore(
            "profitability",
            "Profitability",
            _category_score(profitability_metrics),
            profitability_metrics,
        ),
        CategoryScore(
            "financial_health",
            "Financial Health",
            _category_score(financial_health_metrics),
            financial_health_metrics,
        ),
        CategoryScore("momentum", "Momentum", _category_score(momentum_metrics), momentum_metrics),
    )

    available_category_scores = [c.score for c in categories if c.score is not None]
    overall_score = (
        sum(available_category_scores) / len(available_category_scores)
        if available_category_scores
        else None
    )
    tier = tier_for_score(overall_score) if overall_score is not None else "Unknown"

    return ScoreResult(
        financials=financials,
        overall_score=overall_score,
        tier=tier,
        category_scores=categories,
        threshold_overrides=t.overridden_keys,
    )


__all__ = ["score_financials", "tier_for_score", "SIGNAL_LEVELS"]
