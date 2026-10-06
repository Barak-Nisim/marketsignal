"""The numeric threshold table, plus the optional user override file.

Every cutoff that maps a raw financial value to a 0-4 signal score lives in
DEFAULT_THRESHOLDS below. `scoring.py` reads the table from here instead of
inlining numbers, so there is exactly one place the thresholds exist in code
and exactly one document describing them (`docs/scoring_methodology.md`,
which must stay in sync -- it is the single source of truth for what these
numbers should be).

A user can override individual metric cutoffs without editing code by
writing `~/.marketsignal/scoring_overrides.yaml`:

    thresholds:
      trailing_pe: [12, 18, 30, 45]
      revenue_growth: [0.25, 0.12, 0.06, 0.0]

Each value is that metric's four cutoffs for scores 4, 3, 2 and 1, in that
order -- the same left-to-right order as the tables in
`docs/scoring_methodology.md`. Anything past the last cutoff scores 0. Only
the metrics listed are affected; every other metric keeps its default. If
the file does not exist, scoring behaves exactly as it did before this
mechanism was added. The location is overridable via
MARKETSIGNAL_SCORING_OVERRIDES, which the test suite uses so tests never
read a real user's home directory, the same pattern as
MARKETSIGNAL_HISTORY_DIR.

Malformed input is a hard error, never a silent fallback: unparseable YAML,
an unknown metric key, a wrong-length list, a non-numeric cutoff, or cutoffs
ordered the wrong way for that metric's direction all raise
ScoringOverrideError. A typo that quietly scored against the defaults would
be worse than a crash, because the resulting score would look entirely
legitimate.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

OVERRIDE_ENV_VAR = "MARKETSIGNAL_SCORING_OVERRIDES"

#: The scores the four cutoffs in an override entry correspond to, in order.
SCORE_BANDS = (4, 3, 2, 1)


class ScoringOverrideError(ValueError):
    """The override file exists but cannot be trusted, so nothing is scored.

    Raised instead of falling back to the defaults: a silently ignored
    override would produce a plausible-looking but wrong score.
    """


@dataclass(frozen=True)
class MetricThresholds:
    """One metric's scoring rule: its display label, its direction, and the
    four cutoffs for scores 4, 3, 2 and 1."""

    key: str
    label: str
    category: str  # matches the CategoryScore id this metric is reported under
    higher_is_better: bool
    cutoffs: tuple[float, float, float, float]

    @property
    def bands(self) -> list[tuple[float, int]]:
        """The (threshold, score) pairs `scoring._band` consumes."""
        return list(zip(self.cutoffs, SCORE_BANDS))

    def describe(self) -> str:
        comparator = ">=" if self.higher_is_better else "<="
        parts = [
            f"{score} at {comparator} {_format_cutoff(cutoff)}"
            for cutoff, score in zip(self.cutoffs, SCORE_BANDS)
        ]
        return f"score {', '.join(parts)}, else 0"


def _format_cutoff(cutoff: float) -> str:
    return f"{cutoff:g}"


def _spec(
    key: str, label: str, category: str, higher_is_better: bool, *cutoffs: float
) -> MetricThresholds:
    return MetricThresholds(
        key=key,
        label=label,
        category=category,
        higher_is_better=higher_is_better,
        cutoffs=tuple(float(c) for c in cutoffs),  # type: ignore[arg-type]
    )


#: Keyed by metric key, in the order the metrics are reported. These are the
#: thresholds documented in docs/scoring_methodology.md -- change them in
#: both places or neither.
DEFAULT_THRESHOLDS: dict[str, MetricThresholds] = {
    spec.key: spec
    for spec in (
        _spec("trailing_pe", "Trailing P/E", "valuation", False, 10, 15, 25, 40),
        _spec("price_to_book", "Price / Book", "valuation", False, 1, 3, 5, 8),
        _spec("price_to_sales", "Price / Sales", "valuation", False, 1, 3, 6, 10),
        _spec("peg_ratio", "PEG Ratio", "valuation", False, 1, 1.5, 2, 3),
        _spec("revenue_growth", "Revenue Growth (YoY)", "growth", True, 0.20, 0.10, 0.05, 0),
        _spec("earnings_growth", "Earnings Growth (YoY)", "growth", True, 0.20, 0.10, 0.05, 0),
        _spec("gross_margin", "Gross Margin", "profitability", True, 0.50, 0.35, 0.20, 0.05),
        _spec("operating_margin", "Operating Margin", "profitability", True, 0.25, 0.15, 0.05, 0),
        _spec("return_on_equity", "Return on Equity", "profitability", True, 0.25, 0.15, 0.08, 0),
        _spec("debt_to_equity", "Debt / Equity", "financial_health", False, 50, 100, 150, 250),
        _spec("current_ratio", "Current Ratio", "financial_health", True, 2, 1.5, 1, 0.75),
        _spec("price_change_12mo", "12-Month Price Change", "momentum", True, 0.30, 0.15, 0, -0.15),
        _spec(
            "price_change_3mo", "3-Month Price Change", "momentum", True, 0.15, 0.05, -0.05, -0.15
        ),
        _spec(
            "pct_of_52wk_range",
            "Position in 52-Week Range",
            "momentum",
            True,
            0.80,
            0.60,
            0.40,
            0.20,
        ),
    )
}


@dataclass(frozen=True)
class ThresholdTable:
    """The thresholds a scoring run actually used, plus which of them came
    from the user's override file (so the report and CLI can say so rather
    than leaving the user guessing whether the file was picked up)."""

    metrics: dict[str, MetricThresholds] = field(default_factory=lambda: dict(DEFAULT_THRESHOLDS))
    overridden_keys: tuple[str, ...] = ()
    source_path: Path | None = None  # the override file, if one was found

    def __getitem__(self, key: str) -> MetricThresholds:
        return self.metrics[key]

    def is_overridden(self, key: str) -> bool:
        return key in self.overridden_keys


def override_path() -> Path:
    """Where the override file is looked for. Not created if absent -- an
    absent file is the normal case and means "use the defaults"."""
    env_override = os.environ.get(OVERRIDE_ENV_VAR)
    if env_override:
        return Path(env_override)
    return Path.home() / ".marketsignal" / "scoring_overrides.yaml"


def load_threshold_table() -> ThresholdTable:
    """Reads the override file if present and returns the effective table.

    Deliberately uncached: the file is tiny, a research run reads it a
    handful of times, and a cache would mean editing the file had no effect
    until the process restarted -- confusing for exactly the hand-tuning
    workflow this feature exists for.
    """
    path = override_path()
    if not path.exists():
        return ThresholdTable()

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ScoringOverrideError(f"{path} is not valid YAML: {exc}") from exc
    except OSError as exc:
        raise ScoringOverrideError(f"{path} could not be read: {exc}") from exc

    return _apply_overrides(raw, path)


def _apply_overrides(raw: object, path: Path) -> ThresholdTable:
    if raw is None:  # empty file, or comments only
        return ThresholdTable(source_path=path)

    if not isinstance(raw, dict):
        raise ScoringOverrideError(
            f"{path} must contain a mapping with a 'thresholds' key, got {type(raw).__name__}."
        )

    unknown_top_level = sorted(str(key) for key in raw if key != "thresholds")
    if unknown_top_level:
        raise ScoringOverrideError(
            f"{path} has unsupported top-level key(s): {', '.join(unknown_top_level)}. "
            "Only 'thresholds' is supported."
        )

    thresholds = raw.get("thresholds")
    if thresholds is None:
        return ThresholdTable(source_path=path)
    if not isinstance(thresholds, dict):
        raise ScoringOverrideError(
            f"{path}: 'thresholds' must be a mapping of metric key -> four cutoffs, "
            f"got {type(thresholds).__name__}."
        )

    metrics = dict(DEFAULT_THRESHOLDS)
    overridden: set[str] = set()
    for key, cutoffs in thresholds.items():
        if key not in DEFAULT_THRESHOLDS:
            raise ScoringOverrideError(
                f"{path}: unknown metric key '{key}'. Valid keys are: "
                f"{', '.join(DEFAULT_THRESHOLDS)}."
            )
        metrics[key] = _validated(DEFAULT_THRESHOLDS[key], cutoffs, path)
        overridden.add(key)

    return ThresholdTable(
        metrics=metrics,
        # reported in scoring order, not file order, so output is stable
        overridden_keys=tuple(key for key in DEFAULT_THRESHOLDS if key in overridden),
        source_path=path,
    )


def _validated(default: MetricThresholds, cutoffs: object, path: Path) -> MetricThresholds:
    key = default.key

    if not isinstance(cutoffs, (list, tuple)):
        raise ScoringOverrideError(
            f"{path}: '{key}' must be a list of {len(SCORE_BANDS)} numbers "
            f"(the cutoffs for scores {', '.join(str(s) for s in SCORE_BANDS)}), "
            f"got {type(cutoffs).__name__}."
        )
    if len(cutoffs) != len(SCORE_BANDS):
        raise ScoringOverrideError(
            f"{path}: '{key}' needs exactly {len(SCORE_BANDS)} cutoffs "
            f"(for scores {', '.join(str(s) for s in SCORE_BANDS)}), got {len(cutoffs)}."
        )

    numeric: list[float] = []
    for cutoff in cutoffs:
        if isinstance(cutoff, bool) or not isinstance(cutoff, (int, float)):
            raise ScoringOverrideError(
                f"{path}: '{key}' cutoffs must all be numbers, got {cutoff!r}."
            )
        numeric.append(float(cutoff))

    if default.higher_is_better:
        ordered = all(a > b for a, b in zip(numeric, numeric[1:]))
        expected = "strictly descending (higher is a stronger signal for this metric)"
    else:
        ordered = all(a < b for a, b in zip(numeric, numeric[1:]))
        expected = "strictly ascending (lower is a stronger signal for this metric)"
    if not ordered:
        raise ScoringOverrideError(
            f"{path}: '{key}' cutoffs must be {expected}, got "
            f"{[_format_cutoff(c) for c in numeric]}. Out-of-order cutoffs leave a "
            "band unreachable, which would silently misscore."
        )

    return MetricThresholds(
        key=key,
        label=default.label,
        category=default.category,
        higher_is_better=default.higher_is_better,
        cutoffs=(numeric[0], numeric[1], numeric[2], numeric[3]),
    )


__all__ = [
    "DEFAULT_THRESHOLDS",
    "OVERRIDE_ENV_VAR",
    "SCORE_BANDS",
    "MetricThresholds",
    "ScoringOverrideError",
    "ThresholdTable",
    "load_threshold_table",
    "override_path",
]
