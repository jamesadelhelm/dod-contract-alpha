# DoD Contract Intelligence Agent

[![tests](https://github.com/jamesadelhelm/dod-contract-alpha/actions/workflows/tests.yml/badge.svg)](https://github.com/jamesadelhelm/dod-contract-alpha/actions/workflows/tests.yml)
![Python 3.10–3.14](https://img.shields.io/badge/python-3.10%E2%80%933.14-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Lint: ruff](https://img.shields.io/badge/lint-ruff-informational)](https://github.com/astral-sh/ruff)

**An equity-research pipeline that turns U.S. Department of Defense contract awards into a
ranked, position-sized watchlist of public companies.**

The DoD obligates hundreds of billions of dollars a year, but awards go to legal entities
(`ELECTRIC BOAT CORPORATION`, `VERTEX AEROSPACE LLC`), not stock tickers. This tool pulls
twelve months of DoD obligations from USAspending.gov, resolves each awardee to its public
parent, enriches it with market data and SEC filings, and runs every company through a
quality-and-value score and a three-scenario discounted-cash-flow model. The output is a
markdown report that says, for each name, whether to **buy, start a partial position, wait
for a better price, monitor, or pass**, and how much of a portfolio to allocate.

**See the output:** [one-page brief](docs/examples/sample_brief.md) ·
[full report](docs/examples/sample_report.md) (both from a live run on 2026-12-03)

> **Research tool only. Not investment advice.** Scores are a starting point for your own
> diligence, not a decision. The weights have not been backtested (see [Limitations](#limitations)).

---

## Highlights

- **Four live data sources, one pipeline.** It combines the USAspending REST API (transaction,
  award and recipient endpoints), SEC EDGAR (10-K text and XBRL financial facts), Yahoo
  Finance and the daily war.gov contract announcements. Transient failures are retried with
  backoff, award details are cached on disk, and a run that can't reach USAspending falls
  back to bundled data with a visible warning instead of failing.
- **Entity resolution.** Subsidiary names are matched to public parents in three passes: a
  curated map of 250+ subsidiaries, whole-word fuzzy matching, and an SEC company-index fallback
  guarded against joint-venture false positives.
- **Valuation engine.** It computes a six-component score (quality, value, DoD revenue
  stability, management, contract catalyst, balance sheet) and a 10-year owner-earnings DCF
  with bear/base/bull and stress cases. A reverse DCF shows the growth the current price
  implies, and every rate-sensitivity figure is an exact re-run of the model, not an
  approximation.
- **Portfolio construction.** Deployment tiers come from DCF margins of safety, with
  sizing, correlated-cluster caps and smaller positions ahead of earnings. Run-to-run
  tracking raises SELL / REDUCE / REVIEW signals, and a log of allocation signals measures
  the tool's own out-of-sample track record.
- **Built to be trusted.** Missing data scores as neutral, never as best case. Values are
  obligations within the window, not lifetime contract ceilings. 10-K extraction rules were
  tuned against 27 real filings, and `--audit-curated` checks hand-maintained data against
  the latest 10-Ks.
- **Tested.** Nearly 500 offline tests run on Python 3.10–3.14 in GitHub Actions, along with ruff
  lint. They include end-to-end CLI runs, fixtures from a real war.gov announcement, and
  tests that fail when this README drifts from the code.

**Stack:** Python · requests · BeautifulSoup · curl_cffi · yfinance · PyYAML · pytest · ruff ·
GitHub Actions

```mermaid
flowchart LR
    A[USAspending API<br/>DoD obligations] --> R
    W[war.gov daily<br/>announcements] -. --source live .-> R
    R[Entity resolution<br/>awardee → ticker] --> E
    Y[Yahoo Finance<br/>prices, multiples] --> E
    S[SEC EDGAR<br/>10-K text, XBRL] -. --edgar / --xbrl .-> E
    C[Curated overlay<br/>DoD %, backlog, moat] --> E
    E[Enrich + classify sector] --> SC[Score<br/>6 components]
    SC --> D[DCF<br/>bear/base/bull/stress]
    D --> P[Tiers, sizing,<br/>cluster caps]
    P --> O[Markdown report · brief<br/>JSON · CSV · alerts]
```

**Contents:** [Quick start](#quick-start) · [What you get](#what-you-get) ·
[How it works](#how-it-works) · [Command-line reference](#command-line-reference) ·
[Reading the results](#reading-the-results) · [Scoring and valuation](#scoring-and-valuation) ·
[Customization](#customization) · [Monitoring and portfolio tracking](#monitoring-and-portfolio-tracking) ·
[Limitations](#limitations) · [Development](#development)

Deeper references: **[Report guide](docs/REPORT_GUIDE.md)** (what every report section shows and
how to read it) · **[Methodology](docs/METHODOLOGY.md)** (exact scoring, DCF and sizing rules) ·
**[Changelog](CHANGELOG.md)**

---

## Quick start

Requires Python 3.10+.

```bash
git clone https://github.com/jamesadelhelm/dod-contract-alpha.git
cd dod-contract-alpha
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# 1. Offline demo: bundled sample contracts + curated fundamentals, no network needed
python3 main.py --source mock --no-live

# 2. Live run: USAspending DoD obligations (trailing 12 months) + live yfinance fundamentals
python3 main.py
```

Optionally, install it as a command, so you can run `dod-agent` from any directory with
the same flags as `python3 main.py`. Use an editable install; data and reports stay in
the repo:

```bash
pip install -e ".[dev]"      # also installs pytest
dod-agent --source mock --no-live
```

Each run prints a ranking to the terminal and writes `reports/report_YYYYMMDD_HHMM.md`. Open it
in any markdown viewer (VS Code, Obsidian, GitHub). A live run takes about 30 seconds for ~1,000
contracts. The offline demo finishes in about a second.

If the live contract fetch fails (network, API outage, or USAspending's reporting lag), the
run falls back to the bundled sample contracts. It says so in the terminal and with a
`🔶 DATA SOURCE FALLBACK` banner at the top of the report, and the run is not saved to
history. Don't act on a report that carries that banner.

---

## What you get

### Terminal ranking (offline demo)

```
#   Ticker  Score   Chg   Price  Data   MoS   Bear   Sig  Action          Verdict                       Sector
-----------------------------------------------------------------------------------------------------------------------------
1   BWXT     78.6     —    $113  100%  -60%   -73%  6/10  Wait for entry  🟠 High Quality But Expensive Energy / Nuclear
2   HII      76.8     —    $242  100%  +43%  S+16%  9/10  BUY 6.0%        🟡 Potentially Attractive     Shipbuilding
3   GD       73.8     —    $288  100%  +27%   S+3%  7/10  BUY 6.0%        🟡 Potentially Attractive     Shipbuilding
4   LMT      71.4     —    $463  100%  -20%   -33%  5/10  Wait for entry  🟡 Potentially Attractive     Traditional Defense Prime
5   NOC      70.5     —    $468  100%  -27%   -43%  5/10  Wait for entry  🟡 Potentially Attractive     Aerospace
6   CACI     65.8     —    $345  100%  +14%   -25%  4/10  Monitor         🔵 Watchlist                  Consulting / Services
...
20  RKLB     34.0     —     $26   81%   N/A    N/A  2/10  Pass            🔴 Ignore                     Space
```

| Column | Meaning |
|--------|---------|
| **Score** | Composite 0–100 quality-and-value score ([how it's built](#scoring-and-valuation)) |
| **Chg** | Score change since the previous live run (`new` = first appearance; `—` = tracking off for offline/demo runs) |
| **Data** | Share of key fundamental fields populated (`!` = under 50%; treat the score as directional) |
| **MoS** | Base-case DCF margin of safety: (intrinsic value − price) / price. Positive = trading below value |
| **Bear** | Margin of safety in the pessimistic scenario. `S` = **shield**, meaning the stock is undervalued even if growth disappoints |
| **Sig** | Signal Strength 0–10: how much to trust the signal (score, bear-case protection, data quality, stability) |
| **Action** | What the sizing framework says to do, with the suggested % of an equity portfolio |
| `-+` | MoS suppressed for Ignore-rated names (a high MoS on a low-quality name is usually a DCF artifact) |

Note LMT and NOC: both score as *Potentially Attractive* businesses, but they trade above
base-case intrinsic value, so they get **Wait for entry** and no allocation.

### The markdown report

A full report has a linked table of contents and these sections:

| Section | Answers |
|---------|---------|
| Macro Context | Is today's 10-yr yield above or below the DCF's 4.5% baseline, and what does that do to intrinsic values? |
| Executive Summary | Which names are buyable now, which are starters, which are good businesses at the wrong price? How much cash to hold? |
| Changes Since Last Run | What moved since the last live run? SELL / REDUCE / REVIEW signals for names that deteriorated |
| 1. Action Summary | Full ranking, signal tiers, position-sizing table with cluster caps, buy priority (1b), price-to-upgrade targets (1c), sector peers (1d), full-conviction entry prices (1e) |
| 2. Valuation Snapshot | Multiples, DCF intrinsic values (bear/base/bull), reverse DCF, rate and terminal-growth sensitivity |
| 3. Red Flags | Leverage, dilution, short interest, margin contraction, concentration, data-quality checks |
| 4. Market Context | Street consensus, price targets, 52-week range, short interest, next earnings date |
| 5. Specialist Tier | Mid-cap, high-DoD-concentration names where a single contract can move the stock |
| 6. Government Funding Durability | DoD/gov revenue %, backlog, moat, contract velocity vs. peers |
| 7. Company Deep Dives | Per-company breakdown, DCF detail with stress case, expected returns, pre-deployment checklist, "what would change my mind" |
| 8–9. Coverage Gap / Contract Awards | Awards that couldn't be matched to a ticker; every contract analyzed |
| 10. Sector Valuation vs. Peer Median | Premium/discount to sector peers on P/E, EV/EBITDA, FCF yield |
| 11. Data Quality & Limitations | Per-company data completeness, score stability across runs, known limitations |

`--brief` writes a one-page version (situation summary, actionable names, one-line thesis
and top risks per PA+ name) for a PM email or a morning check. Examples of both from a live
run are in [docs/examples/](docs/examples/). `--json` and `--csv` write
machine-readable exports. The [report guide](docs/REPORT_GUIDE.md) walks through every
section in detail.

---

## How it works

```
+-----------------------------------------------------------------------------+
|  1. FETCH     USAspending.gov API → DoD contract obligations, last 365 days |
|               (--days N to change; data publishes ~90 days late). The 1,000 |
|               largest obligations, summed per award (≥ $5M), plus award     |
|               end dates, PSC/NAICS codes, competition and pricing details,  |
|               and each recipient's total obligations.                        |
+-----------------------------------------------------------------------------+
|  2. RESOLVE   awardee name → public ticker, 3 passes:                        |
|                 • 258-entry curated subsidiary map  (ELECTRIC BOAT → GD)     |
|                 • prefix / fuzzy match              (HUMANA GOVT → HUM)      |
|                 • SEC EDGAR company index fallback  (~10,000 tickers, cached)|
|               unresolved awardees → Section 8 (coverage gap)                 |
+-----------------------------------------------------------------------------+
|  3. ENRICH    yfinance: price, multiples, margins, balance sheet, consensus, |
|               earnings date, short interest, 52-week range, ROIC (derived)   |
|               curated overlay — 46-entry database: DoD/gov revenue %,        |
|               backlog, moat, normalized FCF margin, earnings history         |
|               sector: keyword vote over contract text (15 sectors) + overrides|
|               macro: live 10-yr (^TNX) and 3-mo (^IRX) Treasury yields       |
+-----------------------------------------------------------------------------+
|  4. SCORE     6 weighted components → composite 0–100 → verdict              |
|               3-scenario DCF + stress case + reverse DCF → margin of safety  |
|               red flags, data-validation checks, score caps, specialist bonus|
+-----------------------------------------------------------------------------+
|  5. SIZE      deployment tier → action → position size → cluster caps        |
+-----------------------------------------------------------------------------+
|  6. REPORT    terminal ranking · markdown report or --brief · JSON / CSV     |
+-----------------------------------------------------------------------------+
```

`--source live` scrapes the daily DoD contract announcements (war.gov, formerly defense.gov)
instead of USAspending. It reads the latest day's announcement and skips shared multiple-award
ceilings that can't be attributed to one company. That's useful for same-day awards
that USAspending hasn't published yet; as a one-day news view, it isn't compared with or
saved into run history. `--source mock`
uses the 21 bundled sample contracts (20 public companies).

---

## Command-line reference

`python3 main.py --help` prints the same information.

**Data sources**

| Flag | Effect |
|------|--------|
| `--source {usaspending,live,mock}` | Contract source: USAspending API (default), the latest war.gov/defense.gov daily announcement, or the bundled sample contracts |
| `--no-live` | Use the curated offline fundamentals instead of yfinance. With `--source mock` this gives a fully offline run |
| `--days N` | USAspending only: obligations from the last N days (default 365). DoD contract data publishes about 90 days late, so windows under ~120 days come back thin |
| `--edgar` | Pull each company's 10-K from SEC EDGAR for government-revenue % and backlog (slow) |
| `--xbrl` | Pull EDGAR XBRL data: 3-year normalized FCF margin, plus backlog for capital-intensive sectors. Recommended for production runs |

The SEC asks every EDGAR client to identify itself. Before using `--edgar` or `--xbrl`, set
`export DOD_AGENT_SEC_USER_AGENT="Your Name you@yourdomain.com"`. Generic agents can be
throttled or blocked.

**Filters.** These change what's displayed; sizing and run history always use the full universe.

| Flag | Effect |
|------|--------|
| `--tickers GD,HII,…` | Only show these tickers |
| `--top N` | Only show the top N by score |
| `--min-score SCORE` | Only show companies scoring ≥ SCORE |
| `--specialist-only` | Only show mid-cap, high-DoD-concentration names ([specialist tier](docs/METHODOLOGY.md#specialist-tier)) |
| `--min-market-cap M` | Drop companies below $M million market cap |
| `--min-liquidity M` | Drop companies trading under $M million per day |

**Output**

| Flag | Effect |
|------|--------|
| `--output PATH` | Markdown report path (default `reports/report_YYYYMMDD_HHMM.md`) |
| `--brief` | Write the one-page executive summary instead of the full report |
| `--deep-dives {all,actionable,none}` | Which companies get a Section 7 deep dive. `actionable` = PA+, expensive-quality and Watchlist; it shortens long live reports. Default `all` |
| `--no-report` | Print the ranking only |
| `--quiet`, `-q` | Suppress progress output and the full ranking. Print only actionable names, material changes, data warnings and output paths, for cron and `--watch` |
| `--json [PATH]` | Also write a JSON export: run metadata plus, per company, scores, DCF, action, size and red flags |
| `--csv [PATH]` | Also write a CSV ranking, one row per company |
| `--audit-curated` | Compare the curated overlay's government %, DoD % and backlog with each company's latest 10-K (SEC EDGAR), print discrepancies of 10+ points with the source sentence, then exit. Combine with `--tickers` |
| `--history TICKER` | Print a ticker's saved score history (date, score, price, bear MoS, verdict, action) and allocation signals from live runs, then exit |
| `--compare OLD.json NEW.json` | Diff two `--json` exports (scores, verdicts, actions, sizes, new or removed names) and exit. Useful before and after editing `config.py` or the curated overlay |

**Portfolio**

| Flag | Effect |
|------|--------|
| `--portfolio [PATH]` | Review held positions (P&L and thesis check) from PATH. `data/portfolio.json` is reviewed automatically when it exists |
| `--portfolio-size DOLLARS` | Your investable equity. Adds $ amounts, share counts and bear/base/bull scenario P&L to the sizing table |

**Monitoring**

| Flag | Effect |
|------|--------|
| `--watch` | Re-run on an interval and print only material changes (SELL / REDUCE / REVIEW / NEW BUY / imminent earnings) |
| `--watch-interval SECONDS` | Time between `--watch` runs (default 86400 = 24h; minimum 60) |
| `--alert-email ADDRESS` | Email material changes in `--watch` mode. Needs `DOD_AGENT_SMTP_PASSWORD` in the environment |
| `--smtp-server HOST` | SMTP server (default `smtp.gmail.com`, port 587 with STARTTLS) |
| `--smtp-from ADDRESS` | Sender and SMTP login (default: the `--alert-email` address) |

`--version` prints the version.

**Common recipes**

```bash
python3 main.py --specialist-only --top 10        # the under-covered mid-cap names
python3 main.py --tickers GD,HII,LDOS --brief     # quick check on names you follow
python3 main.py --xbrl --json --csv               # production run with exports
python3 main.py --portfolio-size 250000           # dollar amounts + share counts
python3 main.py --min-liquidity 2                 # drop names trading < $2M/day

# What did my config change do? Export before and after, then diff:
python3 main.py --source mock --no-live --no-report --json before.json
#   …edit config.py or data/mock_fundamentals.json…
python3 main.py --source mock --no-live --no-report --json after.json
python3 main.py --compare before.json after.json
```

---

## Reading the results

### Verdicts

The composite score sets the verdict:

| Score | Verdict | Meaning |
|------:|---------|---------|
| ≥ 78 | 🟢 **Strong Candidate** | High conviction. Worth building a full model |
| ≥ 68 | 🟡 **Potentially Attractive** (PA+) | Strong fundamentals. Begin primary research |
| ≥ 68, Street consensus Sell (≥3 analysts) | 🟡 **Research Further** | The Street disagrees with the quality read. Find out why |
| ≥ 68, very expensive | 🟠 **High Quality But Expensive** | Great business, wrong price: P/E > 80× or EV/EBITDA > 60× (with FCF margin < 15%), or base-case MoS below −30% |
| 58–67 | 🔵 **Watchlist** | Monitor for price weakness or a catalyst |
| 48–57 | ⚪ **Low Conviction** | Marginal quality or limited data |
| < 48 | 🔴 **Ignore** | Fails the quality or value bar |

"PA+" in the report means Strong Candidate, Potentially Attractive or Research Further.

### From verdict to action

A good business is only buyable at a good price. Each PA+ name gets a deployment tier from
its DCF margins of safety:

| Tier | Condition | Action | Size |
|------|-----------|--------|-----:|
| 🟢 **Highest Conviction** | Bear-case MoS ≥ 0 (the shield) | **BUY** | 6% |
| 🟡 **Research Priority** | Base MoS > 0, bear MoS −15% to 0 | Start 75% | 4.5% |
| | Base MoS > 0, bear MoS −30% to −15% | Start 50% | 3% |
| | Base MoS > 0, bear MoS < −30% | Speculative 25% | 1.5% |
| ⏳ **Wait for Entry** | Base MoS ≤ 0, or overvaluation flag | Wait for entry | 0% |
| 🔍 **Unvalued** | No DCF possible (e.g. FCF margin unknown) | Research (no valuation) | 0% |

Watchlist names are **Monitor**, High Quality But Expensive names are **Wait for entry**, and
everything else is **Pass**. Sizes are halved within 21 days of earnings. Correlated clusters
are capped and scaled down to fit: Federal IT/consulting at 10%, defense primes/aerospace/
shipbuilding at 15%. Whatever isn't allocated is held as cash, and high cash is the expected
outcome when few names qualify.

### Signal Strength (0–10)

Signal Strength measures how much to trust the signal, separately from how good the company
looks. It adds up five parts:

- **Score position, 0–3:** ≥75 / ≥68 / ≥63
- **Bear-case MoS, 0–3:** ≥5% / ≥0% / ≥−15%
- **Data completeness, 0–2:** grade A / B
- **Score stability, 0–1:** ≤3-point spread over ≥3 live runs
- **No data-validation flags, 0–1**

7 or more is high conviction, 5–6 is moderate, and 4 or less means do the research before
deploying capital.

---

## Scoring and valuation

```
Score = Buffett Quality 25% + Graham Value 20% + DoD Stability 20%
      + Management 15% + Contract Catalyst 10% + Balance Sheet 10%   (+ specialist bonus, − caps)
```

| Component | What it measures |
|-----------|------------------|
| **Buffett Quality** | Durable business: moat, ROIC, FCF margin, operating margin, earnings stability, ROE |
| **Graham Value** | Reasonable price: P/E, forward P/E, EV/EBITDA, FCF yield, P/B, dividend yield. Brackets are calibrated for a universe where 18–30× P/E is normal |
| **DoD Stability** | Durable government revenue: DoD revenue %, backlog/revenue, sole-source position, contract duration, sector durability |
| **Management** | Capital allocation: ROIC, share-count discipline, FCF execution, insider ownership and buying, debt restraint |
| **Contract Catalyst** | Whether this run's awards matter: size versus revenue and market cap, funded versus ceiling (IDIQ haircut), award type, duration |
| **Balance Sheet** | Resilience: current ratio, Debt/EBITDA, interest coverage, net debt |

**Caps and adjustments**

- DoD revenue < 15% caps the score at 60; 15–24% caps it at 65. A commercial compounder
  shouldn't outrank a pure DoD play on a DoD screen.
- A dangerous balance sheet (current ratio < 1 and Debt/EBITDA > 4) caps the score at 65.
- The specialist-tier bonus is +1.5 to +8 for mid-caps with high DoD concentration.
- Missing data scores as *neutral*, never as best case.

**Valuation** is a 10-year owner-earnings DCF in three scenarios that vary revenue growth,
plus a stress case. The growth anchor blends 40% three-year revenue CAGR, 35% forward
consensus and 25% TTM growth, combined with sector defaults:

- **Bear:** growth slows to 40% of the anchor.
- **Bull:** recovers toward sector upside.
- **Stress:** bear growth plus 25% FCF-margin compression.

The discount rate starts at 9% (implying a 4.5% risk-free rate) and moves with DoD concentration,
moat, leverage, size and profitability. The terminal rate is 2.5–3.5% by sector. Intrinsic
value is converted from enterprise to equity by subtracting net debt. A **reverse DCF** solves
for the growth the current price implies, which is the best single sanity check. Every rate
and terminal-growth sensitivity in the report is an exact re-run of that company's DCF.

All thresholds, point tables and adjustments are in [docs/METHODOLOGY.md](docs/METHODOLOGY.md).

---

## Customization

### Ticker resolution

USAspending names are often subsidiaries. The first resolution pass is the curated map
(258-entry `data/ticker_map.yaml`: 189 public tickers, 69 explicit private suppressions).
Keys are matched case-insensitively.

```yaml
bath iron works:              # public subsidiary
  ticker: GD
  parent: General Dynamics
  confidence: 0.98
  notes: Acquired 1995

peraton:                      # confirmed private — stops EDGAR false positives
  ticker: null
  parent: Peraton (Veritas Capital)
  confidence: 1.0
```

Names that *start* with a mapped brand as whole words (`TEXTRON SYSTEMS`, `HUMANA MILITARY
HEALTHCARE SERVICES`) match it at a discounted confidence. A multi-word brand later in the
name (`… LOCKHEED MARTIN …`) matches too, at a lower confidence. Partial words never match,
so `MOSAIC INC` is not SAIC. To stop a false match, map the colliding name as a private
suppression. The longer key wins: `parsons electric` (private) overrides `parsons` → PSN.
Matches below 0.70 confidence are flagged `⚠ LOW TICKER CONFIDENCE`. Check Section 8 of a
live report for large unmatched awards worth mapping. After editing the map, delete
`data/resolved_cache.json` to force re-resolution of cached names.

| Awardee (examples) | Ticker | Why |
|--------------------|--------|-----|
| ELECTRIC BOAT CORPORATION | GD | GD subsidiary since 1952 |
| HEALTH NET FEDERAL SERVICES LLC | CNC | Acquired by Centene 2016 |
| UNITEDHEALTH MILITARY & VETERANS | UNH | TRICARE East subsidiary |
| VERTEX AEROSPACE LLC | VVX | Merged into V2X 2022 |
| SPACE EXPLORATION TECHNOLOGIES | *null* | SpaceX is private |

### Curated fundamentals overlay

`data/mock_fundamentals.json` is a 46-entry curated database. It supplies the fields
yfinance can't, and it is the entire data source for `--no-live` runs.

| Fields | Live-run behavior |
|--------|-------------------|
| `dod_revenue_pct`, `government_revenue_pct`, `backlog_to_revenue`, `moat_rating`, `roic`, `revenue_cagr_3yr`, `revenue_growth_forward` | Fill in when yfinance has no value |
| `earnings_stability_years`, `free_cash_flow_margin`, `shares_chg_1yr_pct` | Always override yfinance. yfinance caps earnings history at 4 years, TTM FCF is distorted by capex cycles, and its share-count delta jumps on M&A issuance |
| `annual_revenue_override: true` | Forces the overlay's `annual_revenue_millions`, for when yfinance's revenue is systematically wrong (e.g. LHX fiscal-year timing) |
| `curated_as_of` | Date you last checked the entry against filings. Update it whenever you review one. Section 11 shows each company's date, and entries older than 180 days are flagged there and in the Pre-Deployment Checklist |

To check curated entries against the latest filings, run
`python3 main.py --audit-curated` (or add `--tickers LMT,KTOS`). It lists every gap of 10+
points with the 10-K sentence it came from, so you can decide what to update.

Minimum useful entry for a new ticker:

```json
"PSN": {
  "curated_as_of": "2026-10-01",
  "dod_revenue_pct": 48,
  "government_revenue_pct": 78,
  "backlog_to_revenue": 1.8,
  "moat_rating": "Narrow",
  "earnings_stability_years": 8
}
```

### Sector overrides and other settings

Sector drives DCF growth and terminal rates, so a misclassification compounds. When contract
wording consistently mislabels a company (e.g. Leidos IT work described as "logistics"), pin it
in `TICKER_SECTOR_OVERRIDES` in `config.py`. The same file holds the component weights
(`SCORE_WEIGHTS`), verdict thresholds (`VERDICT_THRESHOLDS`), score caps (`OVERRIDE_RULES`),
specialist-tier bounds (`SPECIALIST_TIER`) and the fallback government-revenue table
(`CURATED_GOV_REVENUE_PCT`).

---

## Monitoring and portfolio tracking

**Run history.** Every live run saves `data/last_scores.json` (the latest snapshot),
`data/score_history.json` (up to 30 runs per ticker, one per day, with price and action)
and `data/signal_log.json`. The signal log records the date and price when a name first
gets an allocation, and again when that allocation goes to zero. It feeds the Signal
Track Record. These drive the `Chg`
column, the trend arrows, Changes Since Last Run, score stability and Signal Strength.
Only live runs are compared with or saved into history. Offline, demo and fallback runs say
so and leave the history untouched.

**Exit signals.** Every live run prints these in the terminal, under "MATERIAL CHANGES
SINCE LAST RUN", and the report's Changes Since Last Run section lists them:

- 🔴 **SELL**: a PA+ name collapses to Ignore.
- 🟠 **REDUCE**: a PA+ name downgrades to Watchlist or below. Trim to half.
- ⚠️ **REVIEW**: a PA+ name's bear MoS flips negative.

The terminal block and `--watch` also alert on 🟢 **NEW BUY** (a name newly PA+ with a positive bear-case MoS) and on
📅 earnings within 7 days for PA+ names.

**Email alerts.**

```bash
export DOD_AGENT_SMTP_PASSWORD='your-16-char-app-password'   # Gmail: myaccount.google.com/apppasswords
python3 main.py --watch --alert-email you@example.com
```

**Held positions.** Copy `data/portfolio_template.json` to `data/portfolio.json` and record
each position's shares, cost basis and the thesis at entry (`thesis_score`, `thesis_verdict`,
`thesis_bear_mos`). Each run then prints P&L and a thesis check (✅ intact / ⚠️ WATCH /
⚠️ REVIEW / 🟠 REDUCE / 🔴 SELL), and adds a Portfolio Review section to the report.
Positions that won no contracts in the current window still get a current price.

---

## Limitations

| Issue | Detail |
|-------|--------|
| **No backtesting** | Weights and thresholds come from first principles, not realized returns. This is the most important limitation for real capital. To start building evidence, every live run logs allocation signals to `data/signal_log.json`, and Section 11's **Signal Track Record** reports their returns |
| **DoD data lag** | DoD contract data is published about 90 days after the fact, so the last quarter of the window is nearly empty (the report states the data-through date). `--source live` covers same-day announcements from war.gov |
| **Window obligations, not contract ceilings** | Values are money obligated in the window, the right measure of momentum. A large multi-year obligation (e.g. a submarine block) can still make one year look unusually strong. Each award's lifetime total is kept in the JSON export |
| **Prime contracts only** | USAspending shows prime awards. Subcontract work, foreign military sales and classified programs don't appear, so obligations understate total DoD revenue. Contract velocity is therefore shown relative to peers |
| **Funded vs. ceiling** | USAspending search results report one award amount, so the IDIQ funded-vs-ceiling haircut can only fire on sources that report both (e.g. the sample contracts). Verify task-order funding before treating a ceiling as revenue |
| **yfinance accuracy** | Multiples can differ from Bloomberg/FactSet by 5–15%. Treat them as directional |
| **Curated overlay staleness** | DoD %, backlog and moat are hand-maintained. Confirm against the latest 10-K |
| **DCF sensitivity** | Terminal value is 60–80% of intrinsic value, and a +1pp discount rate cuts IV by roughly 15–20% for defense primes. Lean on the reverse DCF and the sensitivity tables, not point estimates |
| **Total-company DCF** | For diversified companies (ACN, HON, UNH) the DCF values the whole business, not the DoD slice. The DoD-concentration caps and caveats reflect this |
| **Engineering/construction** | FCF-based DCF understates firms with lumpy working capital (KBR, AECOM, Parsons). Use EV/EBITDA as the primary anchor; the overvaluation flag is suppressed |
| **Sector classification** | Keyword vote over short descriptions, with ticker overrides for known misfires |
| **Offline mode** | No earnings dates, liquidity or live rates, so earnings-window sizing and liquidity filters don't fire |
| **First-pass screen** | Not a substitute for reading the 10-K, listening to calls, or building your own model. Use it to decide where to spend research time |

---

## Development

```bash
pip install -e ".[dev]"      # pytest and ruff
python3 -m pytest            # full suite, offline, a few seconds
ruff check .                 # lint (config in pyproject.toml)
```

The suite runs entirely offline, and GitHub Actions runs it on Python 3.10–3.14, plus ruff, for every
push and pull request (`.github/workflows/tests.yml`). It includes end-to-end CLI runs against the mock data, plus
tests that keep this README in sync with the data files and the CLI flags.

```
dod_contract_agent/
├── main.py                    # CLI: argument parsing, pipeline orchestration, console output, --watch
├── config.py                  # weights, thresholds, caps, specialist tier, sector keywords/overrides
├── data/
│   ├── ticker_map.yaml        # curated awardee → ticker map
│   ├── mock_fundamentals.json # curated fundamentals overlay / offline data
│   ├── sample_contracts.json  # bundled contracts for --source mock and fallback
│   └── portfolio_template.json
├── docs/
│   ├── REPORT_GUIDE.md        # section-by-section guide to the report
│   ├── METHODOLOGY.md         # scoring, DCF and sizing rules
│   └── examples/              # sample report and brief from a live run
├── src/
│   ├── fetch_usaspending.py   # USAspending API client
│   ├── parse_contracts.py     # contract parsing, war.gov announcement scrape, source fallback
│   ├── entity_resolution.py   # awardee → ticker (map, fuzzy, EDGAR)
│   ├── edgar_company_lookup.py# SEC company-index fallback
│   ├── classify_sector.py     # keyword sector classifier
│   ├── fundamentals.py        # yfinance + curated overlay, macro rates
│   ├── scoring.py             # 6 components, caps, red flags, verdicts
│   ├── dcf.py                 # 3-scenario DCF, stress case, reverse DCF, re-valuation
│   ├── report.py              # allocations, markdown report, --brief
│   ├── export.py              # JSON / CSV exports
│   ├── edgar.py               # 10-K text + XBRL extraction (--edgar / --xbrl)
│   ├── track_record.py        # allocation-signal log and its returns
│   └── models.py              # dataclasses
└── tests/
```

`setup_live.sh` installs the dependencies and prints example commands.

## License

[MIT](LICENSE). Contract data is public domain (USAspending.gov); market data comes from
yfinance and is subject to Yahoo's terms of service.
