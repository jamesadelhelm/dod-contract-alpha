# Report guide

What each part of the markdown report shows, how to read it, and what to do with it. The
exact formulas are in [METHODOLOGY.md](METHODOLOGY.md).

A suggested reading order when you open a new report:

1. **Header**: check for a `🔶 DATA SOURCE FALLBACK` banner. If it's there, the report is
   built on demo contracts. Stop.
2. **Executive Summary**: what's buyable, what's a starter, what's waiting for a better
   price, and how much cash to hold.
3. **Changes Since Last Run**: anything you hold that now says SELL, REDUCE or REVIEW.
4. **Section 1**: the ranking, sizing table and buy priority.
5. **Section 7**: the deep dive for each name you're considering, especially the
   Pre-Deployment Checklist and "What Would Change My Mind".

Every full report opens with a linked **Contents** list, including a jump list to each
company's deep dive.

---

## Glossary

| Term | Meaning |
|------|---------|
| **PA+** | Strong Candidate, Potentially Attractive or Research Further: a score ≥ 68 |
| **IV** | Intrinsic value per share from the DCF (bear / base / bull / stress) |
| **MoS** | Margin of safety, (IV − price) / price. Positive = trading below value |
| **Bear MoS** | MoS in the pessimistic scenario |
| **🛡️ Shield** | Bear MoS ≥ 0: undervalued even if growth disappoints. The strongest entry signal |
| **Reverse DCF** | The growth rate the current price implies. Compare it with what the business can do |
| **Tier 1 / Tier 2 / Wait** | Highest Conviction (shield) / Research Priority (positive base, negative bear) / quality at the wrong price |
| **Signal Strength** | 0–10 trust score: composite score, bear protection, data quality, stability, data checks |
| **Specialist tier** | Mid-cap ($400M–$15B), ≥ 35% DoD revenue: under-covered names where one award matters |
| **`-+` / `—†`** | MoS suppressed for an Ignore-rated name, where a high MoS is usually a DCF artifact |

---

## Header and Macro Context

The header shows the run time (local timezone), contracts analyzed, companies scored and
unmatched awards. A fallback banner appears when a live fetch failed.

**Macro Context** compares the live 10-year Treasury yield with the DCF's 4.5% baseline
risk-free rate:

- **Yield above baseline:** intrinsic values in the report are optimistic by roughly the stated
  percentage. Each PA+ name's IV is re-run at the live rate and listed.
- **Yield below baseline:** the stated IVs are conservative.
- **Inverted curve:** the 10-year minus 3-month spread is negative. Historically this
  precedes recessions.

---

## Executive Summary

Up to six bullets:

- Rate environment
- 🛡️ Highest-conviction names (bear MoS ≥ 0), with the market's implied growth versus our base case
- 🟡 Starter positions (positive base MoS, negative bear MoS)
- ⏳ Quality above price: PA+ businesses trading at or above base IV, which get no allocation
- 🔵 Watchlist names within 5 points of PA+
- 📊 Deployable % versus cash

High cash is the expected answer when few names qualify.

---

## Changes Since Last Run

This only appears for live runs. Offline, demo and fallback runs say change tracking is off
and don't touch history. The section compares this run with `data/last_scores.json`:

- **Table:** score Δ, trend arrow (↑ ↓ → from the last 3 runs; needs ≥ 3 runs), verdict
  change, and bear MoS change. Sign flips are marked ⚠️.
- **Attribution:** for moves ≥ 3 points, the two components that drove the change.
- **New / no longer appearing:** tickers that entered or left the contract universe.
- **Position management signals:**
  - 🔴 **SELL**: a PA+ name dropped to Ignore. The thesis is broken.
  - 🟠 **REDUCE**: a PA+ name dropped to Watchlist or below. Trim to half and re-evaluate
    next run.
  - ⚠️ **REVIEW**: a PA+ name's bear MoS went from positive to negative. Downside protection
    is lost; reduce to 75%.

---

## Portfolio Review

This shows when `data/portfolio.json` exists or `--portfolio PATH` is given. For each
position it lists shares, cost, current price, P&L, current score and bear MoS, and a
thesis check against the state you recorded at entry:

- ✅ Thesis intact
- ⚠️ WATCH: score down > 3 points
- ⚠️ REVIEW: bear MoS sign flip
- 🟠 REDUCE
- 🔴 SELL

Positions that won no contracts this window still show a price, but are marked
"not in this run".

---

## 1. Action Summary

**Ranking table:** price, score, base and bear MoS, Signal Strength and verdict for every
company.

**Portfolio concentration notes:** groups of actionable names that share one risk factor.
These are Federal IT/DOGE exposure, defense primes/aerospace/shipbuilding, and military
healthcare. Size such groups as one bet, not several.

**Liquidity warnings:** PA+ names trading under $2M/day. Keep orders under ~5% of daily
volume.

**Signal tiers:**

- 🟢 Highest Conviction
- 🟡 Research Priority
- 🔵 Monitor (Watchlist with base MoS > 5%)
- ⏳ Wait for Entry

**Fair-value entry prices:** the base-case IV for Watchlist, expensive and wait-tier names.
Below that price the base case shows a margin of safety. When a stock already trades below
it, the score rather than the price is what's holding it back.

**Position sizing table:** one row per name with an allocation, showing:

- current price
- entry target (bear IV, the price where even the bear case breaks even)
- action
- tier
- bear MoS
- sizing logic, including earnings halving and cluster scaling
- weight

With `--portfolio-size` it adds $ amounts and share counts, plus a **Portfolio Scenario
Analysis**: aggregate bear/base/bull P&L if prices converged to each IV. The cluster lines
show each cap and whether members were scaled down to fit. The **Implied Sector
Allocation** shows how deployed capital splits by sector, and flags any sector over 30% of
it.

### 1b. Buy Priority

Shown when two or more names have an allocation. It answers "which one first?" by ranking
shield names first, then by score.

- **Gap to Entry:** (bear IV − price) / price. A positive value means you're already inside
  the bear-case safety margin.
- **Mkt vs Base:** reverse-DCF implied growth minus our base-case growth. Negative means the
  market is more pessimistic than our base case, so you're being paid to be right.
- **Cluster warnings:** names in the same cluster share a cap.

### 1c. Watchlist — Price-to-Upgrade Targets

For Watchlist names, this estimates the price at which a pullback would lift the score over
the PA+ threshold. It re-scores Graham Value with P/E, forward P/E, P/B and FCF/dividend yields
scaled to the new price. Only the equity part of EV moves, and every other component is held
constant. Names a drop of 10% or less would promote are marked "(close)". Two kinds of names
are listed separately:

- names no drop up to 50% can promote, where quality or stability is the bottleneck
- names held down by a hard score cap, where no price helps until the capped condition changes

These are estimates. A re-run confirms the upgrade.

### 1d. Sector Peer Comparison

For each sector with 2+ names: EV/EBITDA, FCF yield, ROIC, base IV upside, bear MoS and
verdict, side by side. ⭐ marks the top score in the sector. Use it to pick the best value
within a cohort, for example LMT vs. NOC or SAIC vs. LDOS.

### 1e. Tier 2 → Full-Conviction Entry Prices

For Tier 2 names, this gives the price at which the bear MoS reaches 0, which is the bear
IV. Entering at or below it means even the pessimistic scenario pays you. Set limit orders
here if you're patient. The comment column grades the gap: close (≤ 10%), moderate
(≤ 20%), or wide.

---

## 2. Valuation Snapshot

**2a. Market multiples:**

- P/E and forward P/E
- EV/EBITDA
- FCF yield
- dividend yield
- share-count change (✅ buyback ≤ −2%, 🔺 dilution > 3%)
- D/E
- Graham score

**2b. DCF intrinsic values:** bear/base/bull IV, bear and base MoS, reverse DCF, discount
rate and DCF verdict. `≥50%/yr` / `≤−5%/yr` means the reverse-DCF solve hit its bound. Read
the reverse DCF first. If the price requires 20%+ a year for a decade, the point IVs hardly
matter.

**2c. Rate & terminal-growth sensitivity (PA+ names):**

- Base IV at +0.5, +1.0 and +1.5pp of discount rate, and whether the bear IV still covers
  the price at +1pp.
- Base IV with terminal growth −0.5, −1.0 and +0.5pp, starting from each company's actual
  terminal rate.

Every cell is a re-run of that company's DCF.

---

## 3. Red Flags

Per company, every promoted flag. These include leverage, dilution, short interest, margin
contraction, customer and program concentration, DOGE exposure, DCF overvaluation and bear
case, dividend coverage, and score caps. `⚠️ DATA CHECK` flags are data-hygiene alerts
(e.g. P/E < 2, FCF yield > 30%) to verify before trusting the score. The full list is in
[METHODOLOGY.md](METHODOLOGY.md#red-flags-and-data-checks).

## 4. Market Context

- 52-week range and distance from the high
- 1-year return
- short interest (⚠️ over 15% on a Watchlist-or-better name)
- Street target and upside
- analyst count and consensus (⚠️ Sell on a Watchlist-or-better name)
- next earnings date (⚠️ within 14 days)

These are offline in mock mode.

## 5. Specialist Tier

In-tier names show market cap, DoD %, contracts/revenue, sole-source status and bonus, with a
rationale and coverage estimate. Near-tier names are listed separately. Large primes are
excluded from the bonus because their contract news is priced in quickly.

## 6. Government Funding Durability

- DoD and government revenue %
- backlog/revenue
- moat
- sole-source presence
- **Window value / contract velocity**: total DoD obligations to the company in the
  fetch window (all awards, from USAspending recipient totals), annualized over the
  span with published data, ÷ historical DoD revenue. Prime contracts never cover all
  DoD revenue, so the marker compares each company with the peer median (📈 ≥ 1.3×,
  📉 ≤ 0.7×)
- DoD Stability score

Velocity is most meaningful for mid-caps. For large primes, the ~1,000-award sample captures
only their biggest awards.

---

## 7. Company Deep Dives

One block per company, highest score first.

- **Header line:** price, 52-week range, 1-year return, Street target and consensus, short
  interest, earnings date.
- **Thesis (PA+):** price → base IV, moat / DoD % / backlog, bear-case status, 3-year
  return range.
- **Revenue visibility (PA+):** backlog ≥ 3× exceptional · ≥ 2× strong · ≥ 1× fair · < 1×
  monitor.
- **Signal Strength (PA+):** the 0–10 trust score with its label.
- **Score breakdown and component details:** every point awarded, with its reason.
- **Capital allocation quality (PA+):** buyback/dilution pace, insider ownership, ROIC versus
  cost of capital.
- **DCF Detail:**
  - discount rate and each adjustment
  - EVA spread (ROIC − WACC)
  - bear/base/bull rows plus a **🧯 Stress** row (bear growth and a 25% margin compression)
  - reverse DCF and DCF caveats
- **Expected Return, 3-year (PA+):** the annualized return if the price converged to each IV,
  plus dividends. It includes the bear-case break-even horizon and a **Risk/Reward** ratio
  (base upside ÷ bear downside; ∞ with a shield).
- **Key Signals (PA+):** market pessimism versus our base case, bear-case framing, insider
  buying or selling, and the recommended weight (or why there's none).
- **Pre-Deployment Checklist (PA+):** six checks.
  - Earnings timing: ❌ under 7 days, ⚠️ under 21 days
  - Street consensus
  - Price versus 52-week high
  - Insider activity
  - Live-rate check, including whether the bear IV still covers the price at today's rate
  - Data completeness

  Verdict: ✅ Ready to Deploy / ⚠️ Conditional / ❌ Hold, or ⏳ Not Deployable at This Price
  for names without an allocation.
- **What Would Change My Mind (PA+):**
  - how far each component could fall on its own before the verdict drops below PA+, and the
    score it would have to reach (🔴 ≤ 10 raw points, 🟡 ≤ 20, 🟢 more, ⚪ can't flip it alone)
  - concrete thesis-break scenarios for the most fragile components that can flip it
  - for shield names, the exact discount-rate rise that would erase the bear-case
    protection
- **Contract Quality Scorecard:** sole-source rate, pricing mix (fixed-price vs. cost-plus vs.
  T&M, from USAspending pricing codes or description text), average award, IDIQ share.
- **Recent DoD contracts**, then **investment analysis:** why it matters, why it might not,
  key risks, and what to verify next.

---

## 8–9. Coverage Gap and Contract Awards

**Section 8** lists awards that couldn't be matched to a public ticker, largest first. Big
recurring names here are candidates for `data/ticker_map.yaml`. **Section 9** lists every
contract analyzed. Both collapse into a `<details>` block when longer than 25 rows.

## 10. Sector Valuation vs. Peer Median

Each company's P/E, EV/EBITDA and FCF yield as a premium or discount to the median of its
sector peers in this run. This complements 1d, which compares names side by side.

## 11. Data Quality & Limitations

- **Data completeness by company,** worst first: grade A–F, the key fields that are
  missing, and **curated as of**, the date the hand-maintained overlay entry was last
  reviewed (⚠️ when older than 180 days). Fill D/F names and refresh stale entries in
  `data/mock_fundamentals.json` before trusting their scores.
- **Score stability:** range, spread and trend across live runs.
  - ✅ High: ≤ 2 points
  - 🟡 Moderate: ≤ 5
  - ⚠️ Low: ≤ 10
  - ❌ Very Low: more than 10
- **Signal Track Record** (once live runs have logged signals): every allocation signal,
  meaning the date and price when a name first got a BUY / Start N% allocation and when it
  lost it. It shows realized returns for closed signals and mark-to-market for open ones,
  with mean, median and hit rate. It's the tool's own out-of-sample record. Price-only, so
  compare with a defense benchmark over the same dates.
- **Known limitations and methodology notes.**

---

## `--brief`

One page:

- provenance line
- rates
- **Situation**: the executive-summary bullets
- **Actionable Names**: PA+, expensive-quality and Watchlist, with base and bear MoS,
  Signal Strength and action/size. Low Conviction and Ignore names appear in one line.
- one thesis line per PA+ name with up to two red flags

## Exports

`--json` writes `{schema_version, generated_at, run: {...}, companies: [...]}`. `run` records
the contract source, live vs. mock fundamentals, lookback window, any fallback note, whether
change tracking ran, the filters and the 10-yr yield. Each company record carries:

- components and verdict
- Signal Strength
- deployment (tier, action, size, rationale)
- market data
- DCF (IVs, MoS, stress IV, reverse DCF and its bound, discount and terminal rates)
- specialist tier
- contract count and value
- red flags

`--csv` writes the same essentials as one flat row per company.
