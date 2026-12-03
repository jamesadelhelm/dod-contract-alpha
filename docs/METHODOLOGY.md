# Methodology

The exact rules behind every score, valuation and sizing decision. Thresholds live in
`dod_agent/config.py` (weights, verdict thresholds, caps, specialist tier) and in the scoring,
DCF and sizing modules (`dod_agent/scoring.py`, `dod_agent/dcf.py`, `dod_agent/report/sizing.py`). This document describes the code
as it stands, and when the two disagree, the code wins. Please fix the doc.

- [Sector classification](#sector-classification)
- [Composite score](#composite-score)
- [Component point tables](#component-point-tables)
- [Score caps and adjustments](#score-caps-and-adjustments)
- [Verdicts](#verdicts)
- [Specialist tier](#specialist-tier)
- [DCF valuation](#dcf-valuation)
- [Deployment tiers and position sizing](#deployment-tiers-and-position-sizing)
- [Signal Strength](#signal-strength)
- [Red flags and data checks](#red-flags-and-data-checks)
- [Missing data](#missing-data)

---

## Sector classification

Each contract's description (plus keywords, awardee and agency) is matched against
`config.SECTOR_KEYWORDS`. Matching is on whole words and case-insensitive, and a
plural "s"/"es" also matches. Each hit is one vote, except generic activity words
(`GENERIC_SECTOR_KEYWORDS`: maintenance, sustainment, logistics, parts, fuel, engine,
…), which count half, so a platform keyword outvotes them. "AIRCRAFT MAINTENANCE AND
LOGISTICS SUPPORT" is Aerospace.

USAspending contracts also carry their product/service (PSC) and industry (NAICS) codes.
A code that maps to a sector in `config.PSC_SECTOR_RULES` adds a strong vote: +3 for the
PSC and +2 for the NAICS code. Generic codes such as "NATIONAL DEFENSE R&D SERVICES" match
no rule and leave the decision to the keywords. Ties go to the sector with more specific
(non-generic) evidence. When nothing matches, the awardee's name decides a few obvious
cases (health → Military Healthcare, ship/marine → Shipbuilding, cyber → Cybersecurity);
otherwise the sector is Unclear.

A company's sector is the one with the most contract *value* across its awards, unless
`TICKER_SECTOR_OVERRIDES` pins it. Sector drives the DCF growth and terminal rates, the
DoD Stability sector points, and the risk clusters.

---

## Composite score

```
final = 0.25·Buffett + 0.20·Graham + 0.20·DoD + 0.15·Management + 0.10·Catalyst + 0.10·BalanceSheet
        → balance-sheet cap → + specialist bonus → DoD-concentration cap
```

Each component scores 0–100. The weights are judgment-calibrated, not regression-fitted (see
the [limitations](USAGE.md#limitations)).

---

## Component point tables

Brackets are inclusive at the threshold shown ("≥ 15 → 17" means 15.0 earns 17 points).

### Buffett Quality (25%): is this a durable, high-quality business?

| Signal | Max | Brackets |
|--------|----:|----------|
| Moat | 20 | Wide 20 · Narrow 11 · none 2 |
| ROIC % | 20 | ≥20 → 20 · ≥15 → 17 · ≥12 → 14 · ≥9 → 10 · ≥6 → 6 · ≥3 → 3 · >0 → 1 |
| FCF margin % | 15 | ≥20 → 15 · ≥14 → 13 · ≥10 → 11 · ≥7 → 8 · ≥4 → 5 · >0 → 2 |
| Operating margin % | 15 | ≥18 → 15 · ≥14 → 13 · ≥10 → 11 · ≥7 → 8 · ≥4 → 5 · >0 → 2 |
| Earnings stability (yrs) | 15 | ≥20 → 15 · ≥15 → 13 · ≥10 → 10 · ≥7 → 8 · ≥5 → 5 · ≥3 → 3 · ≥1 → 1 |
| ROE % | 15 | ≥30 → 15 · ≥20 → 13 · ≥15 → 11 · ≥10 → 8 · ≥5 → 4 · >0 → 1. Capped at 10 when ROE > 40% and D/E > 2 (leverage-inflated) |

Capped at 45 when both FCF margin and operating margin are ≤ 0.

### Graham Value (20%): is the price reasonable?

The brackets are calibrated for a defense universe where 18–30× earnings is normal (Graham's
original framework treated ≤ 12× as cheap).

| Signal | Max | Brackets |
|--------|----:|----------|
| P/E | 20 | ≤12 → 20 · ≤16 → 17 · ≤20 → 13 · ≤25 → 10 · ≤35 → 6 · ≤60 → 2 |
| Forward P/E | 10 | ≤14 → 10 · ≤18 → 8 · ≤22 → 6 · ≤30 → 3 · ≤50 → 1 |
| EV/EBITDA | 15 | ≤10 → 15 · ≤13 → 12 · ≤16 → 9 · ≤22 → 5 · ≤35 → 2 |
| FCF yield % | 20 | ≥6 → 20 · ≥4.5 → 16 · ≥3 → 12 · ≥1.5 → 7 · ≥0.5 → 3 · >0 → 1 |
| P/B | 15 | ≤1 → 15 · ≤1.5 → 12 · ≤2.5 → 9 · ≤4 → 5 · ≤8 → 2 · ≤15 → 1 (buyback-shrunk book value is common in defense) |
| Earnings stability (yrs) | 10 | ≥10 → 10 · ≥7 → 7 · ≥5 → 4 |
| Dividend yield % | 10 | ≥3 → 10 · ≥2 → 7 · ≥1 → 5 · ≥0.1 → 2 |

### DoD Stability (20%): how durable is the government revenue?

| Signal | Max | Brackets |
|--------|----:|----------|
| DoD revenue % | 25 | ≥70 → 25 · ≥50 → 20 · ≥30 → 14 · ≥15 → 8 · ≥5 → 4. When unknown: the sector's typical DoD share × 0.55, flagged |
| Backlog / revenue | 20 | ≥3.5× → 20 · ≥2.5× → 16 · ≥1.5× → 11 · ≥0.75× → 6 · >0 → 2 |
| Sole-source position | 20 | sole-source in a critical sector¹ 20 · sole-source 13 · critical sector 10 · otherwise 4 |
| Contract duration | 15 | any visible contract running to 2030 or later → 15 · otherwise 6 |
| Sector durability | 20 | Shipbuilding, Energy/Nuclear 20 · Defense Prime 18 · Aerospace, Military Healthcare 16 · Cybersecurity 14 · AI/Data, Space 12 · Cloud/IT, Medical Devices 10 · Pharma 9 · Logistics, Industrial 8 · Infrastructure 7 · Consulting 5 · Unclear 3 |

¹ Shipbuilding, Energy/Nuclear, Traditional Defense Prime, Aerospace.

If all of a company's visible contracts (≥ 3) come from one military branch, a
single-customer-concentration red flag is raised.

### Management (15%): does management allocate capital well?

| Signal | Max | Brackets |
|--------|----:|----------|
| ROIC % | 25 | ≥18 → 25 · ≥13 → 20 · ≥9 → 15 · ≥6 → 8 · >0 → 3 |
| Share-count change YoY | 25 | < −5% → 25 · < −2% → 20 · ≤ +1% → 15 · ≤ +3% → 8 · ≤ +7% → 3 · above → 0 · unknown → 10 |
| FCF margin % | 25 | ≥12 → 25 · ≥8 → 19 · ≥5 → 13 · ≥2 → 7 · ≥0 → 2 |
| Insider ownership % | 15 | ≥10 → 15 · ≥5 → 11 · ≥2 → 7 · ≥0.5 → 4 · else 1 |
| Net insider buying, 6 months | 8 | ≥20% of held shares → 8 · ≥10% → 5 · ≥5% → 3 · ≥0 → 1 · net selling → 0 |
| Debt discipline | 10 | D/E ≤ 0.5 or Debt/EBITDA ≤ 1.5 → 10 · ≤1.0 / ≤2.5 → 7 · ≤2.0 / ≤3.5 → 4 · else 1. Only known ratios count; both unknown → 5 |

The maxima add up to 108, and the component is clamped at 100.

### Contract Catalyst (10%): do this run's awards matter?

| Signal | Max | Brackets |
|--------|----:|----------|
| Total visible contract value / revenue | 25 | ≥15% → 25 · ≥8% → 18 · ≥4% → 12 · ≥2% → 7 · ≥0.5% → 3 · else 1 |
| Funded / ceiling (largest award) | 20 | 20 × funded ratio (≥ 95% → 20). An IDIQ under 30% funded scores 4 and is flagged |
| Award type (largest award) | 20 | sole-source 20 · competitive new award 15 · new award 12 · option exercise 10 · delivery/task order 9 · modification 7 · IDIQ ceiling 5 · other 4 |
| Total contract value / market cap | 20 | ≥5% → 20 · ≥2% → 14 · ≥0.5% → 8 · ≥0.1% → 3 · else 1 |
| Duration (largest award) | 15 | ends 2030+ → 15 · earlier → 6 · unknown → 4 |

Capped at 40 when the largest award is an IDIQ less than 25% funded.

### Balance Sheet (10%): can the company survive a downturn?

| Signal | Max | Brackets |
|--------|----:|----------|
| Current ratio | 25 | ≥2.0 → 25 · ≥1.5 → 20 · ≥1.2 → 14 · ≥1.0 → 7 · below → 0 (flagged) |
| Debt / EBITDA | 30 | ≤0.5 → 30 · ≤1.5 → 24 · ≤2.5 → 16 · ≤3.5 → 8 · ≤5.0 → 3 · above → 0 (flagged). Undefined with net cash → 30; undefined with net debt (EBITDA ≤ 0) → 3 (flagged); unknown → 12 |
| Interest coverage | 25 | ≥12 → 25 · ≥8 → 19 · ≥5 → 12 · ≥3 → 6 · ≥1.5 → 2 · below → 0. Negative (operating loss) → 0, flagged. Unknown with net cash → 20 |
| Net debt / revenue | 20 | net cash (< −5%) → 20 · < 10% → 16 · < 25% → 11 · < 50% → 6 · else 1 (flagged). Unknown → 8 |

Capped at 40 when current ratio < 1.0 and Debt/EBITDA > 4.

---

## Score caps and adjustments

| Condition | Effect |
|-----------|--------|
| Current ratio < 1.0 **and** Debt/EBITDA > 4 | Final score capped at 65 |
| Specialist tier | +1.5 to +8 (see below) |
| DoD revenue < 15% | Final score capped at 60. Commercial quality shouldn't outrank DoD plays on a DoD screen |
| DoD revenue 15–24% | Final score capped at 65 |

Large diversified companies (DoD < 20%, market cap > $15B) also carry a DCF caveat: their
margin of safety reflects the whole enterprise, not the DoD business.

---

## Verdicts

| Rule (applied in order) | Verdict |
|-------------------------|---------|
| Score ≥ 78 | Strong Candidate |
| Score ≥ 68 | Potentially Attractive |
| … and (P/E > 80 or EV/EBITDA > 60) with FCF margin < 15% | → High Quality But Expensive |
| … and Street consensus Sell/Underperform with ≥ 3 analysts | → Research Further |
| … and, after the DCF, base-case MoS < −30% (not Infrastructure/Construction) | → High Quality But Expensive |
| Score ≥ 58 | Watchlist |
| Score ≥ 48 | Low Conviction |
| Otherwise | Ignore |

"PA+" means Strong Candidate, Potentially Attractive or Research Further. The thresholds sit
5–7 points below Graham-absolute levels because a quality defense company's natural ceiling is
about 72–80, not the 85–90 of a low-multiple consumer compounder.

---

## Specialist tier

The thesis: contract news for large primes is priced in within hours, so the edge is in
under-covered mid-caps where a single award is material.

| Dimension | In-tier requirement |
|-----------|---------------------|
| Market cap | $400M – $15B (up to $25B with a sole-source award) |
| DoD revenue | ≥ 35% |
| Visible contracts / revenue | ≥ 3% |

| Status | Bonus |
|--------|------:|
| In tier, all three met | +6 (+8 with sole-source and DoD ≥ 70%; +3 if market cap is unknown) |
| Near tier, two of three met | +3 |
| DoD 21–35%, otherwise eligible | +1.5 |
| Large prime (LMT, NOC, RTX, GD, BA, HII, LHX, TXT, L3H), < $400M, or DoD < 21% | 0 |

---

## DCF valuation

A 10-year owner-earnings DCF with a Gordon-growth terminal value, run for three scenarios
plus a stress case. Owner earnings = FCF margin × revenue, where the FCF margin is the
curated 5-year normalized figure when available, the 3-year XBRL average with `--xbrl`,
otherwise yfinance TTM. Enterprise value is converted to equity by subtracting net debt, and
the result is divided by shares outstanding.

### Discount rate (base 9%, implying Rf ≈ 4.5%)

| Adjustment | Change |
|------------|-------:|
| DoD ≥ 70% and a sole-source award | −1.0 |
| DoD ≥ 50% | −0.5 |
| DoD 25–40% / 15–25% / < 15% | +0.5 / +1.0 / +3.0 |
| Wide moat / no moat | −0.5 / +1.0 |
| D/E > 2.0 / > 1.5 | +0.75 / +0.5 |
| Market cap < $1B / < $3B | +1.5 / +0.75 |
| FCF margin < 0 / < 3% | +2.0 / +0.5 |
| Shipbuilding or Energy/Nuclear | −0.25 |

### Growth

The **anchor** blends the company's own data: 40% three-year revenue CAGR, 35% forward
consensus and 25% TTM growth. When a source is missing it falls back to the available
pairs (CAGR/forward 50/50, CAGR/TTM 60/40, forward/TTM 60/40) or a single source. Values
outside −10% to 60% are ignored as artifacts.

| | Years 1–5 | Years 6–10 |
|-|-----------|------------|
| **Base** | 60% anchor + 40% sector base, clamped −2% to 40% | Mean-reverts: 40% of (anchor × 0.45) + 60% sector, ≥ 1% |
| **Bear** | min(40% of anchor, sector bear), ≥ −5% | 65% of bear yr 1–5, ≥ −2% |
| **Bull** | max(85% of anchor, 90% of sector bull); for underperformers (anchor < 40% of base) max(1.5 × anchor, base + 4); always ≥ base + 3 | 55% of bull yr 1–5 |
| Adjustments | Wide moat: bull +2pp. Negative FCF: bear −2pp | |

Sector defaults (bear / base / bull, years 1–5 → years 6–10):

| Sector | Bear | Base | Bull |
|--------|------|------|------|
| Shipbuilding, Aerospace | 3 → 2 | 5 → 3 | 8 → 5 |
| Energy / Nuclear | 4 → 3 | 6 → 4 | 9 → 6 |
| Traditional Defense Prime | 2 → 2 | 4 → 3 | 7 → 4 |
| Cybersecurity | 8 → 5 | 14 → 9 | 22 → 14 |
| AI / Data / Software | 10 → 6 | 18 → 11 | 28 → 18 |
| Cloud / IT Services | 5 → 3 | 8 → 5 | 14 → 9 |
| Space | 8 → 5 | 15 → 9 | 25 → 15 |
| Military Healthcare | 3 → 2 | 5 → 3 | 7 → 4 |
| Pharma / Biotech | 4 → 3 | 7 → 5 | 12 → 8 |
| Medical Devices | 5 → 3 | 8 → 5 | 13 → 8 |
| Logistics | 2 → 1 | 4 → 3 | 7 → 4 |
| Infrastructure / Construction | 3 → 2 | 5 → 4 | 9 → 6 |
| Industrial Components | 3 → 2 | 5 → 3 | 9 → 5 |
| Other (incl. Consulting) | 2 → 1 | 4 → 3 | 8 → 5 |

**Terminal growth:** 2.5% when DoD ≥ 70% (bounded by defense-budget growth); 3.5% for
Cybersecurity, AI/Data and Space; 3.0% otherwise.

### Scenarios, stress and sensitivity

- Bear, base and bull vary **growth only**, at the normalized FCF margin. The exception is
  loss-making companies with negative owner earnings, which are projected from revenue: there
  the bear case deepens losses 25% and the bull case halves them.
- **Stress case:** bear growth *and* a 25% FCF-margin compression, shown in every DCF Detail
  table.
- **Sensitivities:** the WACC table, terminal-growth table, rate-adjusted IVs, rate-spike
  scenario and checklist rate check all re-run the company's own DCF with shifted inputs
  (`dcf.revalue`). For low-WACC defense names, +1pp of discount rate typically cuts intrinsic
  value 15–20%.
- **Reverse DCF:** solves for the constant growth rate over years 1–10 (years 6–10 at 60% of
  it) that makes enterprise value equal market cap plus net debt. The search is bounded at
  −5% and 50%. A result at a bound is shown as `≤−5%/yr` or `≥50%/yr`.
- **No FCF margin:** no valuation is produced. The model no longer assumes a margin.
  The discount-rate rationale also no longer states unknown DoD %, size or margin as
  zero.
- **Negative intrinsic value:** when projected cash flows are negative, MoS is not
  meaningful. It is suppressed, and the verdict reads "Negative IV — capital destruction risk".
- **DCF verdicts:** base MoS ≥ 35% Significantly Undervalued · ≥ 20% Undervalued · ≥ 10%
  Modestly Undervalued · ≥ 0 Fairly Valued · ≥ −15% Modestly Overvalued · ≥ −30% Overvalued
  · below that Significantly Overvalued.

### Macro rate adjustment

The live 10-year Treasury yield is compared with the 4.5% baseline. Each PA+ name's DCF is
re-run with its discount rate shifted by the difference, and the report's headline "IV impact"
is the median exact impact across companies. This assumes a one-for-one pass-through from the
risk-free rate to the discount rate.

---

## Deployment tiers and position sizing

Computed once per run (`report.apply_allocations`) over the full scored universe, before any
display filter.

| Tier | Condition (PA+ only) |
|------|----------------------|
| `tier1` Highest Conviction | not flagged overvalued, base MoS > 0, bear MoS ≥ 0 |
| `tier2` Research Priority | not flagged overvalued, base MoS > 0, bear MoS < 0 |
| `wait` Wait for Entry | base MoS ≤ 0, or the post-DCF overvaluation flag (base MoS < −30%) |
| `unvalued` | no base-case MoS (DCF couldn't run, e.g. FCF margin unknown). Action "Research (no valuation)", 0% |

| Bear-case MoS | Fraction of the 6% base position | Action |
|---------------|---------------------------------:|--------|
| ≥ 0 | 100% → 6.0% | BUY |
| −15% to 0 | 75% → 4.5% | Start 75% |
| −30% to −15% | 50% → 3.0% | Start 50% |
| < −30% | 25% → 1.5% | Speculative 25% |
| no bear IV | 50% → 3.0% | Start 50% |

1. **Earnings window:** size is halved when the next earnings date is 1–21 days away (live
   runs only).
2. **Cluster caps** are enforced after that. When members of a cluster exceed its cap,
   each is scaled by cap / total:

   | Cluster | Members | Cap |
   |---------|---------|----:|
   | Federal IT / Consulting (DOGE risk) | AI/Data, Cloud/IT and Consulting sectors, plus BAH, LDOS, SAIC, ACN, CACI, AMTM, PLTR, PSN | 10% |
   | Defense Primes / Aerospace / Shipbuilding | Aerospace, Defense Prime and Shipbuilding sectors, plus LMT, NOC, GD, GE, TXT, RTX, BA, HII, LHX, AVAV | 15% |

3. **Non-PA+ actions:** Watchlist → Monitor; High Quality But Expensive → Wait for entry;
   everything else → Pass.

The remainder is cash. `--portfolio-size` converts weights into dollars and whole shares,
and adds the scenario P&L if prices converged to each IV.

---

## Signal Strength

A 0–10 measure of how much to trust the signal, separate from how attractive the company
looks.

| Part | Points |
|------|-------:|
| Composite score ≥ 75 / ≥ 68 / ≥ 63 | 3 / 2 / 1 |
| Bear MoS ≥ 5% / ≥ 0% / ≥ −15% | 3 / 2 / 1 |
| Data completeness grade A (≥ 90%) / B (≥ 75%) | 2 / 1 |
| ≥ 3 live runs in history with score spread ≤ 3 pts | 1 |
| No `⚠️ DATA CHECK` flags | 1 |

Labels: 9–10 maximum · 7–8 high · 5–6 moderate (start at 50%) · 3–4 low · 0–2 insufficient.
Stability needs live history, so offline runs top out at 9.

---

## Red flags and data checks

Component scorers produce many informational notes. These are promoted to the report's
**Red Flags** section:

| Flag | Trigger |
|------|---------|
| Score capped | Any hard cap above (DoD concentration, balance sheet, IDIQ catalyst) |
| Analyst consensus negative | Sell/Underperform with ≥ 3 analysts |
| Earnings imminent | Next report within 14 days |
| Share dilution | Share count up > 5% YoY |
| Short interest | > 15% of float (elevated), > 25% (very high) |
| Margin contraction | Operating margin down > 3pp YoY, or gross margin down > 2pp |
| Leverage | Debt/EBITDA > 5×, or undefined (EBITDA ≤ 0) while carrying net debt; net debt ≥ 50% of revenue |
| Interest coverage | Negative (operating loss), or below 1.5× |
| Liquidity | Current ratio < 1.0 |
| IDIQ funding | Largest award is an IDIQ under 30% funded |
| Customer concentration | All of ≥ 3 visible contracts from one branch |
| Program concentration | ≥ 45% of visible contract value (and > $50M) in one of 13 major programs (F-35, B-21, Columbia, Virginia, HIMARS, Patriot, THAAD, …) |
| DOGE / efficiency risk | Federal IT or consulting sector, ≥ 40% government revenue, TTM revenue down > 3% |
| DCF overvaluation | Base MoS < −30% (not Infrastructure) |
| DCF bear case | PA+ name with bear MoS < −30% |
| Negative FCF / ROE | Self-explanatory |

**`⚠️ DATA CHECK` flags** are data-hygiene alerts, not investment judgments. They count against
Signal Strength.

- P/E < 2× or > 5,000×
- EV/EBITDA < 0
- FCF yield > 30%
- FCF yield > 4× ROIC
- Interest coverage = 0 with > $100M net debt
- Debt/EBITDA > 8× with D/E < 1
- ROIC > 80%
- Operating margin > 15% with FCF margin < −5%
- FCF below 30% of operating margin (when FCF margin < 5%)
- FCF yield more than 2× above or below the yield implied by the normalized FCF margin ×
  revenue ÷ market cap. The multiples and the DCF disagree on cash generation
- Dividend yield > 2% with a payout ratio > 100%, or FCF margin below half the yield

---

## Missing data

A missing input scores as **neutral or conservative, never as best case**. For example:

- Missing leverage ratios earn mid-range points.
- An unknown DoD share falls back to a discounted sector estimate.
- An unknown share-count change earns 10 of 25 points.

Section 11's data-completeness table lists which key fields are missing per company. Fill
them in `data/mock_fundamentals.json` to firm up a score.
