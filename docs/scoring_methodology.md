# Scoring Methodology

MarketSignal scores a ticker's signal strength across five categories on a 0-4 scale, then rolls that up into an overall score. This document is the full threshold table. The numbers themselves live in `marketsignal/scoring_config.py` (`DEFAULT_THRESHOLDS`), the engine that applies them is `marketsignal/scoring.py`, and both are unit-tested in `tests/test_scoring.py` and `tests/test_scoring_config.py` -- including a test asserting the code's cutoffs are exactly the ones written below, so the two cannot drift apart silently. Individual cutoffs can be overridden per user without editing code; see "Overriding the thresholds" at the end.

## The signal scale

| Score | Meaning |
|---|---|
| 0 | Weak |
| 1 | Below Average |
| 2 | Average |
| 3 | Above Average |
| 4 | Strong |

**A missing metric is excluded, not penalized.** ETFs in particular usually have no income-statement data at all (margins, growth, ROE), since they aren't operating companies. A missing metric is left out of its category's average; if every metric in a category is unavailable, the category itself is excluded from the overall score. This is a deliberate difference from RiskLens, where an unanswered security question genuinely does mean "no evidence of control." A missing P/E ratio doesn't mean a company is doing poorly, it usually just means the ratio doesn't apply.

## Rolling scores up

Category score = simple average of its available metric scores. Overall score = simple average of the available category scores. No hidden weighting beyond what's listed below; this is deliberately simpler than RiskLens's weighted rollup, since there are fewer metrics per category here and the point is to stay recomputable by hand.

## Thresholds by category

**Valuation** (lower is a stronger signal, except where noted):

| Metric | Strong (4) | Above Avg (3) | Average (2) | Below Avg (1) | Weak (0) |
|---|---|---|---|---|---|
| Trailing P/E* | < 10 | < 15 | < 25 | < 40 | ≥ 40 |
| Price / Book | < 1 | < 3 | < 5 | < 8 | ≥ 8 |
| Price / Sales | < 1 | < 3 | < 6 | < 10 | ≥ 10 |
| PEG Ratio* | < 1 | < 1.5 | < 2 | < 3 | ≥ 3 |

\* Excluded (not scored 0) when negative -- a negative P/E from negative earnings isn't "expensive," it's a different situation entirely.

**Growth** (higher is a stronger signal; fractions, e.g. 0.20 = 20%):

| Metric | Strong (4) | Above Avg (3) | Average (2) | Below Avg (1) | Weak (0) |
|---|---|---|---|---|---|
| Revenue Growth (YoY) | ≥ 0.20 | ≥ 0.10 | ≥ 0.05 | ≥ 0 | < 0 |
| Earnings Growth (YoY) | ≥ 0.20 | ≥ 0.10 | ≥ 0.05 | ≥ 0 | < 0 |

**Profitability** (higher is a stronger signal):

| Metric | Strong (4) | Above Avg (3) | Average (2) | Below Avg (1) | Weak (0) |
|---|---|---|---|---|---|
| Gross Margin | ≥ 0.50 | ≥ 0.35 | ≥ 0.20 | ≥ 0.05 | < 0.05 |
| Operating Margin | ≥ 0.25 | ≥ 0.15 | ≥ 0.05 | ≥ 0 | < 0 |
| Return on Equity | ≥ 0.25 | ≥ 0.15 | ≥ 0.08 | ≥ 0 | < 0 |

**Financial Health**:

| Metric | Strong (4) | Above Avg (3) | Average (2) | Below Avg (1) | Weak (0) |
|---|---|---|---|---|---|
| Debt / Equity* | < 50 | < 100 | < 150 | < 250 | ≥ 250 |
| Current Ratio | ≥ 2 | ≥ 1.5 | ≥ 1 | ≥ 0.75 | < 0.75 |

\* Reported on the same scale Yahoo Finance uses (roughly percentage-like, e.g. 100 ≈ 1.0x debt-to-equity), not a raw fraction.

**Momentum** (higher / closer to the 52-week high is a stronger signal):

| Metric | Strong (4) | Above Avg (3) | Average (2) | Below Avg (1) | Weak (0) |
|---|---|---|---|---|---|
| 12-Month Price Change | ≥ 0.30 | ≥ 0.15 | ≥ 0 | ≥ -0.15 | < -0.15 |
| 3-Month Price Change | ≥ 0.15 | ≥ 0.05 | ≥ -0.05 | ≥ -0.15 | < -0.15 |
| Position in 52-Week Range | ≥ 0.80 | ≥ 0.60 | ≥ 0.40 | ≥ 0.20 | < 0.20 |

"Position in 52-Week Range" is `(current_price - 52wk_low) / (52wk_high - 52wk_low)`, so 1.0 means trading at the 52-week high and 0.0 means trading at the 52-week low.

## Overriding the thresholds

The tables above are the defaults, and they are what every score in this repo's tests and docs refers to. They are not meant to be universal: a P/E of 25 reads very differently for a utility than for a software company, and the honest fix for a disagreement is to change the number rather than to argue with the output. So individual cutoffs can be overridden locally without editing code.

Write `~/.marketsignal/scoring_overrides.yaml`:

```yaml
thresholds:
  trailing_pe: [12, 18, 30, 45]
  revenue_growth: [0.25, 0.12, 0.06, 0.0]
```

- Each key is a metric key (`trailing_pe`, `price_to_book`, `price_to_sales`, `peg_ratio`, `revenue_growth`, `earnings_growth`, `gross_margin`, `operating_margin`, `return_on_equity`, `debt_to_equity`, `current_ratio`, `price_change_12mo`, `price_change_3mo`, `pct_of_52wk_range`).
- Each value is that metric's four cutoffs for scores 4, 3, 2 and 1, in that order, reading left to right exactly like the tables above. Anything past the last cutoff scores 0.
- Only the metrics you list change. Every other metric keeps its default, and a metric's direction (higher-is-better vs lower-is-better) is fixed by the metric itself and cannot be flipped by the override file.
- If the file does not exist, scoring is byte-for-byte the defaults above. The file is never created for you.
- `MARKETSIGNAL_SCORING_OVERRIDES` points the loader at a different path, the same way `MARKETSIGNAL_HISTORY_DIR` relocates the history store. The test suite sets it so tests never read a real user's file.

**A malformed file is a hard error, not a silent fallback.** Unparseable YAML, an unknown metric key, a list that is not exactly four numbers, a non-numeric cutoff, an unsupported top-level key, or cutoffs ordered the wrong way for that metric's direction all raise `ScoringOverrideError` and abort the run with a message naming the file and the problem. Ignoring a typo would be worse than crashing: the run would finish and hand back a score that looked entirely legitimate. Out-of-order cutoffs are rejected for the same reason, since they would leave a band unreachable and quietly misscore rather than fail.

**Where you can see which thresholds are live.** `marketsignal thresholds` prints the whole active table, names the override file (or says it is absent), and marks each overridden metric with a `*`. When a score was produced with any override active, the Markdown report adds a "Non-default thresholds" line under the overall signal and the web report page adds a matching row to the header block, so a score computed against custom thresholds is never mistaken for a default one.

A caveat worth stating plainly: overriding thresholds changes what your own history means. Past snapshots in `~/.marketsignal/history/` were scored against whatever thresholds were in effect at the time, so the sparkline and the "How past signals performed" table will mix the two after a change. For that reason the defaults, not your overrides, stay the documented baseline.

## Sector-relative signal

The overall signal above uses one set of cutoffs for every company. A 25% gross margin scores the same for a software company, where it's poor, and a grocer, where it's strong. The **sector-relative signal** is the same data scored a second time, with each metric's cutoffs moved toward what is typical for the ticker's sector. It's shown next to the overall signal on the report, in the Markdown output and in the JSON export (`sector_relative`). It never replaces the overall signal and is never written to history, the thesis history, the track record or the portfolio aggregates, since all of those trend the overall signal over time. The AI thesis doesn't see it.

**How a metric's cutoffs move,** given its sector median S and the market baseline M below (implemented in `sector_scoring.py`):

- **Valuation multiples, margins, ROE, Debt / Equity and Current ratio** are multiplied by S / M, clamped to between 0.5x and 2x. A sector whose typical P/E is 1.4x the market's gets P/E cutoffs 1.4x as lenient; a sector with typical margins 1.5x the market's has to clear margin cutoffs 1.5x as high.
- **Revenue and earnings growth** are shifted by S - M instead, because their cutoffs include 0 and no multiplier can move it. Growing two points faster than sector peers is the honest comparison for a rate anyway.
- **Momentum** is never adjusted. It measures a stock against its own price history, which is already relative.
- A metric with no sector median (shown as -- below) keeps its market-wide cutoffs. The gaps are deliberate: a bank's gross margin, leverage and liquidity ratios don't read the way they do for an operating company.
- A ticker with no sector, or a sector not listed here (typical for ETFs), gets no sector-relative signal at all ("n/a"), not a guessed one.

Any `scoring_overrides.yaml` cutoffs are adjusted the same way, so an override applies to both signals.

Valuation medians are the table in `sector_benchmarks.py` that also drives the "vs. sector median" note under the valuation metrics; the market baseline for those is a P/E of 20, P/B of 3.5, P/S of 2.5 and PEG of 1.8. The other medians:

| Sector | Revenue growth | Earnings growth | Gross margin | Operating margin | ROE | Debt / Equity | Current ratio |
|---|---|---|---|---|---|---|---|
| *Market baseline* | 6% | 8% | 40% | 15% | 15% | 80 | 1.5 |
| Technology | 10% | 12% | 60% | 25% | 25% | 50 | 2 |
| Healthcare | 7% | 8% | 55% | 15% | 15% | 60 | 2 |
| Financial Services | 5% | 7% | -- | 30% | 11% | -- | -- |
| Consumer Cyclical | 6% | 8% | 38% | 10% | 18% | 90 | 1.4 |
| Consumer Defensive | 4% | 6% | 33% | 10% | 20% | 90 | 1 |
| Industrials | 5% | 8% | 32% | 12% | 18% | 90 | 1.4 |
| Energy | 2% | 3% | 35% | 15% | 15% | 50 | 1.3 |
| Utilities | 3% | 5% | 40% | 20% | 10% | 150 | 0.8 |
| Real Estate | 5% | 4% | 60% | 30% | 7% | 120 | 1.2 |
| Basic Materials | 3% | 4% | 28% | 13% | 13% | 55 | 1.8 |
| Communication Services | 7% | 10% | 55% | 20% | 15% | 80 | 1.3 |

Like the threshold bands, these are approximate, hand-curated reference points, not a live feed, and they will drift from the real market and need periodic review. `tests/test_sector_scoring.py` parses this table and checks it against the code, so the two can't silently disagree.

## What the AI layer does and doesn't do

The AI narrator (`ai/narrator.py`) receives the fully-computed `ScoreResult` (and the `WhatChanged` diff, if one exists) as structured JSON and is explicitly instructed to write a bull case, a bear case, a confidence level, catalysts to watch, risk factors, and what would change the reader's mind, not to recompute or second-guess the scores, and not to issue a Buy, Hold, or Sell recommendation. Every catalyst and risk factor is tagged with a `claim_type` (Fact, Inference, or Opinion) and a `based_on` field naming the specific category or metric it's traceable to, so the reader can judge how much weight to give each claim rather than treating all AI output as equally certain. If a threshold above seems wrong for a given ticker, the fix is in this table (or, for your own copy, in the override file described above), not in the AI layer.

If a prior thesis exists for the ticker (see `thesis_history.py`), its `what_would_change_my_mind` conditions are passed into the same call as `previous_invalidation_conditions`, and the model classifies each one Triggered / Not triggered / Unclear against today's data in the `invalidation_check` field -- this piggybacks on the existing single call rather than adding a second one, and it only runs when you manually research that ticker again, not on a schedule.

The same call also receives the prior thesis's catalysts and risk factors as `previous_claims` and judges each testable one Held up / Did not hold up / Too early to tell in `claim_accuracy_check`, strictly against the fundamental metric it was grounded in (its `based_on` field) -- never against the stock price, since that would function as a covert Buy/Sell signal. `accuracy.py` aggregates these across every recorded thesis into a running "Track record" on the report page. No new persistence store or AI call; it's a pure aggregation over `thesis_history.py`'s existing data.

**This is not financial advice.** MarketSignal shows deterministic signals computed from public market data and, optionally, AI-written reasoning about them. It does not know your portfolio, risk tolerance, or time horizon, and it does not recommend buying or selling anything.
