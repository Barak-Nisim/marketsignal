# MarketSignal

[![CI](https://github.com/Barak-Nisim/marketsignal/actions/workflows/ci.yml/badge.svg)](https://github.com/Barak-Nisim/marketsignal/actions/workflows/ci.yml)

AI-assisted investment research for US stocks and ETFs. Pulls real financial data from Yahoo Finance, scores it deterministically across five categories (Valuation, Growth, Profitability, Financial Health, Momentum), tracks what changed since your last look, and, optionally, has Claude write a reasoned thesis. No Buy/Sell button, by design: it shows the signals and the reasoning, and you draw the conclusion.

The scoring engine is deterministic, unit-tested, and has zero dependency on any AI service. The AI layer is a separate, optional piece bolted on top of it, same split as [RiskLens](https://github.com/Barak-Nisim/risklens). See [`docs/architecture.md`](docs/architecture.md) for why it's split that way, and [`docs/scoring_methodology.md`](docs/scoring_methodology.md) for the full threshold table.

**Not financial advice.** This shows deterministic signals from public market data and, optionally, AI-written reasoning about them. It doesn't know your portfolio, risk tolerance, or time horizon.

## Quickstart

```bash
pip install -e ".[dev]"

# Real data, no API key needed
marketsignal research AAPL --no-ai
```

Sample output (excerpt, from a real run against live data):

```
# MarketSignal Research Brief: Apple Inc. (AAPL)

**Sector:** Technology / Consumer Electronics
**As of:** 2026-08-24
**Overall Signal:** 2.68 / 4.0 (Above Average)

## Category Scores

| Category | Score | Signal |
|---|---|---|
| Valuation | 0.75 | Weak |
| Growth | 3.50 | Strong |
| Profitability | 3.67 | Strong |
| Financial Health | 2.50 | Above Average |
| Momentum | 3.00 | Above Average |
...
```

### With AI narration

Copy `.env.example` to `.env`, add an `ANTHROPIC_API_KEY`, then drop `--no-ai`:

```bash
marketsignal research AAPL
```

This adds a reasoned thesis, a confidence level, and key risk factors to the report, synthesized from the same scored signals above (the AI narrates them, it doesn't recompute them, and it never says Buy/Hold/Sell). `--depth quick` or `--depth deep` (or "Thesis length" on the web form) shortens or lengthens the bull and bear cases; the default is `standard`.

### What changed since last time

Every run is saved to `~/.marketsignal/history/<TICKER>.json` (outside the repo -- real personal research, never committed). Research the same ticker again later and the report shows exactly what moved.

### Unattended watchlist runs

`portfolio run` scores every ticker in a saved portfolio and logs each result to history, without opening the browser and without spending AI tokens -- the deterministic half of a research run only:

```bash
marketsignal portfolio create "Watchlist" AAPL MSFT NVDA
marketsignal portfolio run "Watchlist"
```

```
AAPL	2.68	Above Average	new
MSFT	3.10	Above Average	changed +0.22
NVDA	2.40	Average	unchanged
```

One tab-separated line per ticker: ticker, overall score, tier, and what changed since that ticker's last run. Failures print to stderr and don't stop the run; the exit code is non-zero if any ticker failed, so a scheduler can alert on it.

Every weekday at 6pm, via cron:

```
0 18 * * 1-5 marketsignal portfolio run "Watchlist" >> ~/marketsignal.log 2>&1
```

Or on Windows, via Task Scheduler:

```powershell
schtasks /create /tn MarketSignalWatchlist /tr "marketsignal portfolio run Watchlist" /sc daily /st 18:00
```

Browse the results later on `/app` -- these runs feed the same history, sparklines, and outcome tracking as any other research run.

### Sector-relative signal

Each report also shows a **sector-relative signal**: the same data scored again with the cutoffs moved toward what's typical for the ticker's sector, so a P/E that's normal for software isn't penalized like an expensive bank. It sits next to the overall signal, never replaces it, and isn't tracked in history. Tickers without a recognized sector (most ETFs) show n/a. The rules and sector norms are in [`docs/scoring_methodology.md`](docs/scoring_methodology.md#sector-relative-signal).

### Tuning the thresholds

The 0-4 cutoffs are documented defaults, not universal truths. Override any of them in `~/.marketsignal/scoring_overrides.yaml` -- four cutoffs per metric, for scores 4, 3, 2 and 1:

```yaml
thresholds:
  trailing_pe: [12, 18, 30, 45]
  revenue_growth: [0.25, 0.12, 0.06, 0.0]
```

```bash
marketsignal thresholds
```

prints the table actually in effect and stars anything your file changed. Metrics you don't list keep their defaults, and with no file at all the scores are exactly the documented ones. A typo (unknown metric, wrong number of cutoffs, cutoffs in the wrong order) stops the run with an explicit error rather than quietly scoring against the defaults. Full details in [docs/scoring_methodology.md](docs/scoring_methodology.md).

## Web UI

```bash
marketsignal serve
```

Opens a small product site at `http://127.0.0.1:8000`:

- `/` -- a landing page explaining what MarketSignal does
- `/how-it-works` -- a walkthrough of the actual scoring methodology
- `/app` -- the live demo: enter a real ticker, get a real report against live market data
- `/portfolios` -- named, saved portfolios: aggregate signals and price performance across holdings
- `/learn` -- a plain-language encyclopedia of every category and metric behind the scores

`marketsignal serve` logs one JSON line per request to stderr (method, path, status, duration, client) in place of uvicorn's access log. Query strings and form bodies (tickers, journal notes, holdings) are never logged, and nothing leaves the machine. Set `MARKETSIGNAL_LOG_LEVEL=DEBUG` to include static-asset requests, or `WARNING` to keep only errors.

## Development

```bash
pytest      # 35 tests, all mocked at the yfinance and AI boundaries -- no network calls, no cost
ruff check .
mypy        # type check; config in pyproject.toml
```

## Status

Core scoring engine, CLI, history/what-changed tracking, AI thesis, and web UI are all working end to end against real market data. See [`docs/enhancements.md`](docs/enhancements.md) for what's next, and [open issues](https://github.com/Barak-Nisim/marketsignal/issues) for the tracked roadmap.

## License

MIT
