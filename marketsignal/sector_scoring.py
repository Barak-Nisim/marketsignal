"""Sector-relative signal: the same ticker re-scored against cutoffs adjusted
for its own sector, shown beside the absolute signal and never in place of it.

scoring.py's cutoffs are market-wide: a 25% gross margin scores the same
for a software company (where it's poor) and a grocer (where it's strong).
This module builds a sector-adjusted copy of the effective threshold table
-- defaults plus any scoring_overrides.yaml -- and runs the unchanged
`score_financials()` against it. There is no second scoring implementation;
the only difference between the two scores is where the cutoffs sit.

How each metric's four cutoffs move, given the sector median S and the
market-wide median M in sector_benchmarks.py:

* Multiples, margins, returns and balance-sheet ratios scale by S / M. A
  sector whose typical P/E is 1.4x the market's gets P/E cutoffs 1.4x as
  lenient; a sector with margins 1.5x the market's has to clear margin
  cutoffs 1.5x as high. The factor is clamped to [0.5, 2.0] so one extreme
  median can't stretch a band past usefulness.
* Growth rates shift by S - M instead. Their cutoffs include 0, which no
  scale factor can move, and "two points faster than peers" is the honest
  comparison for a rate anyway.
* Momentum is never adjusted. It measures a stock against its own price
  history, which is already relative.

A metric whose sector median is missing keeps its market-wide cutoffs --
the tables leave a median out on purpose where the metric doesn't mean the
same thing for that sector (a bank's gross margin, debt and current ratio).
A ticker with no sector, or one these tables don't know (typical for ETFs),
gets no sector-relative score at all rather than one against a guess.

Display-only by design: nothing here is written to history, the thesis
history, the accuracy track record or the portfolio aggregates, and the AI
thesis never sees it. Those all trend the absolute score over time, and
mixing a second scale into them would break that comparability.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from marketsignal.models import RawFinancials, ScoreResult
from marketsignal.scoring import score_financials
from marketsignal.scoring_config import ThresholdTable, load_threshold_table
from marketsignal.sector_benchmarks import (
    MARKET_BASELINE,
    SECTOR_FUNDAMENTAL_BENCHMARKS,
    SECTOR_VALUATION_BENCHMARKS,
)

MIN_SCALE = 0.5
MAX_SCALE = 2.0

# rates: shift the cutoffs rather than scale them (see module docstring)
SHIFTED_METRICS = frozenset({"revenue_growth", "earnings_growth"})


@dataclass(frozen=True)
class SectorRelativeScore:
    sector: str
    result: ScoreResult
    adjusted_metrics: tuple[str, ...]  # metric keys whose cutoffs actually moved


def sector_medians(sector: str | None) -> dict[str, float] | None:
    """Every known median for a sector, valuation and fundamentals together,
    or None when the sector is missing or unrecognized."""
    if not sector or sector not in SECTOR_VALUATION_BENCHMARKS:
        return None
    return {**SECTOR_VALUATION_BENCHMARKS[sector], **SECTOR_FUNDAMENTAL_BENCHMARKS.get(sector, {})}


def _clamped_scale(sector_median: float, market_median: float) -> float:
    return max(MIN_SCALE, min(MAX_SCALE, sector_median / market_median))


def sector_threshold_table(
    base: ThresholdTable, sector: str | None
) -> tuple[ThresholdTable, tuple[str, ...]] | None:
    """`base` with each benchmarked metric's cutoffs moved toward the
    sector's norms, plus the keys that moved; None for an unknown sector.
    Scaling and shifting are both monotonic, so every adjusted metric keeps
    its cutoffs correctly ordered for its direction."""
    medians = sector_medians(sector)
    if medians is None:
        return None

    metrics = dict(base.metrics)
    adjusted = []
    for key, spec in base.metrics.items():
        sector_median = medians.get(key)
        market_median = MARKET_BASELINE.get(key)
        if sector_median is None or market_median is None:
            continue
        if key in SHIFTED_METRICS:
            shift = sector_median - market_median
            cutoffs = tuple(c + shift for c in spec.cutoffs)
        else:
            if market_median <= 0 or sector_median <= 0:
                continue
            scale = _clamped_scale(sector_median, market_median)
            cutoffs = tuple(c * scale for c in spec.cutoffs)
        if cutoffs != spec.cutoffs:
            metrics[key] = replace(spec, cutoffs=cutoffs)  # type: ignore[arg-type]
            adjusted.append(key)

    return replace(base, metrics=metrics), tuple(adjusted)


def score_sector_relative(
    financials: RawFinancials, base: ThresholdTable | None = None
) -> SectorRelativeScore | None:
    """Re-scores `financials` against its sector's adjusted cutoffs. `base`
    defaults to the user's effective table, the same default
    score_financials() uses, so an override applies to both scores alike."""
    table = sector_threshold_table(
        base if base is not None else load_threshold_table(), financials.sector
    )
    if table is None:
        return None
    adjusted_table, adjusted_keys = table
    return SectorRelativeScore(
        sector=financials.sector or "",
        result=score_financials(financials, adjusted_table),
        adjusted_metrics=adjusted_keys,
    )
