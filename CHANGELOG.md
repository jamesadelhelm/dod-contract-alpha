# Changelog

All notable changes to the DoD Contract Intelligence Agent. Newest first.

## Unreleased

### Code structure
- The code is a `dod_agent` package: `src/` became `dod_agent/`, and `main.py` and
  `config.py` moved in as `dod_agent/cli.py` and `dod_agent/config.py`. Run it with
  `python3 main.py` (unchanged), `python3 -m dod_agent`, or the `dod-agent` command.
- `report.py` (3,879 lines) is now the `dod_agent/report/` package: one module per report
  part (overview, action summary, analysis, deep dive, brief) plus shared sizing, signals
  and formatting. `generate_report()` takes a single `ReportInputs` object instead of 20
  parameters.
- Console output goes through Python's `logging` (`dod_agent.console`) instead of
  `print()` in library code. `--quiet` is now a log level rather than captured stdout,
  so real data warnings still show in quiet runs.
- None of this changes output: ten captured report runs and eleven offline CLI runs are
  byte-for-byte identical before and after.

### Documentation
- README "How it works" is a six-step numbered list instead of a diagram, which was hard
  to read at GitHub's width.

## 2.1.0 — 2026-12-03

Maintainability, data freshness and documentation: the report generator is split into
one function per section, 17 curated entries are refreshed from the latest 10-Ks, and the
README is shorter, with screenshots and a working architecture diagram.

### Maintainability
- `generate_report` was one 1,654-line function. It's now a short outline that calls one
  function per report section, and each company's deep dive is split into thesis,
  management, DCF, key-signals and contract-scorecard parts. Output is unchanged: ten
  captured report runs render byte-for-byte identical before and after.
- The version lives in one place (`src/__init__.py`). The report footer said "v1.0".

### Documentation
- The README is about 130 lines (was ~560): pitch, highlights, diagram, quick start,
  common commands and links. The full command-line reference, result-reading guide,
  scoring summary, customization, monitoring and limitations moved unchanged to the new
  `docs/USAGE.md`, and the doc-sync tests now check that file.
- The architecture diagram showed "Unable to render rich display" on GitHub. It's now a
  pre-rendered SVG (source in `docs/images/architecture.mmd`), so it no longer depends on
  GitHub's Mermaid renderer.
- The README opens with an image of a live run's terminal ranking and shows a screenshot
  of the one-page brief. The ASCII pipeline box is now a table.
- New `docs/README.md` indexes the guides and explains how to keep the ticker map and
  curated data current.
- METHODOLOGY's sector section covers the PSC/NAICS code votes.
- Sample reports in `docs/examples/` regenerated with the refreshed data.
- The executive summary says "LMT scores PA+ but trades…" for a single name instead of
  "score … trade".

### Curated data refreshed from the latest 10-Ks (2026-12-03)
Values come from stated 10-K sentences, recorded in each entry's `data_notes`. Backlog
ratios use revenue from the same filing (SEC XBRL). Where a government share fell below
the curated DoD share, DoD is capped at it.

| Ticker | Field | Was | Now |
|--------|-------|----:|----:|
| RTX | gov % / DoD % / backlog÷rev | 67 / 62 / 1.9 | 46 / 46 / 3.02 |
| BWXT | gov % / DoD % | 93 / 82 | 68 / 68 |
| BAH | gov % / DoD % / backlog÷rev | 97 / 52 / 1.9 | 98 / 54 / 3.40 |
| CW | gov % / DoD % / backlog÷rev | 65 / 62 / 1.6 | 58 / 58 / 1.17 |
| OSK | gov % / DoD % | 35 / 30 | 20 / 20 |
| LHX | gov % / DoD % / backlog÷rev | 80 / 78 / 2.0 | 75 / 75 / 1.77 |
| BA | gov % / DoD % / backlog÷rev | 42 / 40 / 8.5 | 35 / 35 / 7.6 |
| GD | gov % / backlog÷rev | 70 / 2.8 | 68 / 2.25 |
| FLR / OLN | gov % | 25 / 12 | 17 / 13 |
| HON / PSN / NOC / HII | backlog÷rev | 1.8 / 1.8 / 2.4 / 4.1 | 1.0 / 1.37 / 2.28 / 4.25 |
| AMTM / LDOS / CACI | backlog÷rev | 3.33 / 2.78 / 3.28 | 3.49 / 2.85 / 3.34 |

GE is unchanged: its 10-K's 10% counts only direct sales. Twenty entries, mostly
commercial companies whose 10-Ks don't break out government revenue, still carry their
June dates and will show the staleness flag until someone reviews them by hand.

### `--audit-curated`
- Backlog ratios divide by the filing's own revenue (XBRL) instead of the curated
  revenue, which could be years old. CACI's curated $7.7B against $9.6B filed turned
  3.3× into a false 4.2×.
- A segment's backlog ("BCA total backlog of $567B" at Boeing) is no longer read as the
  company total.

## 2.0.0 — 2026-12-03

Accuracy, usability and documentation pass, driven by live end-to-end runs against
USAspending, SEC EDGAR, Yahoo Finance and war.gov. Breaking changes: the default
USAspending window is now the trailing 12 months, and `--json` writes schema v2 (a wrapper
object with run metadata; companies are under `companies`).

### Repository
- MIT license.
- Python 3.10+ (3.9 is end-of-life and no longer on GitHub's runners). CI tests 3.10–3.14.
- ruff lint config in `pyproject.toml`, and a lint job in CI.
- Sample brief and full report from a live run in `docs/examples/`.
- The README opens with highlights and an architecture diagram.

### Curated data corrected from the latest 10-Ks
Applied after `--audit-curated`. Each value comes from a stated sentence in the
company's most recent 10-K, recorded in the entry's `data_notes`, with
`curated_as_of` set to 2026-10-25. Where the 10-K lowers the U.S.-government share
below the curated DoD share without stating DoD separately, DoD is capped at the
government share (DoD revenue is a subset).

| Ticker | Field | Was | Now (10-K) |
|--------|-------|----:|-----------:|
| LMT | gov % / DoD % / backlog÷rev | 97 / 73 / 2.0 | 72 / 63 / 2.45 |
| SAIC | gov % / DoD % | 99 / 68 | 98 / 52 |
| AVAV | DoD % | 88 | 63 |
| KTOS | gov % / DoD % | 92 / 85 | 68 / 68 (cap) |
| KBR | gov % / backlog÷rev | 92 / 1.3 | 57 / 2.19 |
| VSAT | gov % / DoD % | 40 / 35 | 16 / 16 (cap) |
| TXT | gov % / DoD % | 38 / 35 | 27 / 27 (cap) |
| TTEK | DoD % | 28 | 11.6 |
| VVX | gov % / backlog÷rev | 98 / 1.6 | 96 / 2.27 |
| AMTM / CACI / LDOS | backlog÷rev | 1.4 / 1.5 / 2.0 | 3.33 / 3.28 / 2.78 |

Deliberately **not** changed:
- **GE:** the 10-K's 10% counts only direct sales to U.S. agencies, while the curated
  figure includes defense work through primes.
- **BWXT:** the only figure was derived from two dollar amounts, not stated.
- **AVAV gov %:** the 10-K gives DoD 63% and international ~28% but no total U.S.
  government share.

The gov-share extractor also handles "% of our total consolidated **sales**" phrasing
(it missed Lockheed's 72%).

### Resilience and API load (from live runs)
- **A single dropped connection sent a whole live run to demo data.** USAspending
  requests now retry transient failures (connection errors, timeouts, 429/5xx) with
  exponential backoff (1s, 2s, 4s); award-detail lookups retry once.
- **Award details are cached on disk** (`data/award_detail_cache.json`, 30-day expiry).
  Competition status and pricing type are fixed at award time, and re-fetching
  ~300 of them every run is what got this machine temporarily rate-limited by
  USAspending during testing. Concurrency dropped from 6 workers to 4.
- The fallback warning explains a refused connection ("usually temporary rate
  limiting — wait and re-run").

### Report rendering fixes (from scanning a live report)
- **Pre-Deployment Checklist tables were malformed.** Detail text contained " | "
  ("(21 analysts) | target $407"), which splits markdown cells, on every PA+ name with
  live consensus data. Separators are now " · ", and a new test checks that every
  table row matches its header's column count.
- Negative values read "-$2.58" (not "$-2.58"); margins that round to zero read "+0%"
  (not "-0%"); a moat rating of "None" reads "No moat" instead of looking like a
  missing value.

### `--watch` fixes (from a live run)
- **The earnings alert repeated every cycle.** "📅 EARNINGS GD in 4 days" counted as a
  material change on every run, so an hourly watch with `--alert-email` would send it
  dozens of times. The snapshot now records the alerted earnings date, so it fires once
  per event (again only if the date moves).
- Watch output in `--quiet` mode no longer glues the summary onto the "Run #N…" line or
  prints the company count twice.

### Portfolio review fixes (from a live run)
- **Gaining downside protection was flagged as a problem.** A held LDOS position whose
  bear MoS went −12% → +16% showed "⚠️ REVIEW — bear MoS sign flip, re-examine the
  thesis". REVIEW now fires only when the shield is *lost* (positive → negative), and
  the Changes table labels flips "🛡️ shield gained" or "⚠️ shield lost".
- Report P&L shows `+$236` (not `$+236`), and the section no longer claims positions
  come from `data/portfolio.json` when another file was given.

### History integrity across enrichment modes
- Run snapshots record which SEC enrichment was used (`--xbrl` / `--edgar`). When the
  previous run used different enrichment, Changes Since Last Run says so. A live
  check showed a standard run diffed against an `--edgar` run reporting a verdict
  flip (LDOS) that came purely from the data source.
- The DCF table no longer shows the 🛡️ shield for Ignore-rated names, consistent with
  the rest of the report.

### `--audit-curated`
- **`python main.py --audit-curated [--tickers …]`** compares the curated overlay's
  government %, DoD % and backlog/revenue with each company's latest 10-K. It flags
  percentage gaps of 10+ points and backlog differences of ±25%, each with the
  sentence it came from. It's a maintenance tool: the overlay is hand-maintained and
  the first audit found stale entries (e.g. LMT DoD 73% curated vs 63% in its 10-K).
- Backlog extraction skips ambiguous table rows (funded / unfunded / total columns)
  in favor of prose statements.

### `--edgar` fixed and validated against real 10-Ks
- **`--edgar` never extracted anything.** The filing-index URL dropped the dashes from
  the accession number, so every fetch 404'd and all 32 live companies came back
  empty. It now opens the primary document named in the SEC submissions API,
  preferring an original 10-K over a 10-K/A. It reads up to 12 MB, since inline-XBRL
  10-Ks run 10–30 MB, and strips the hidden `ix:header` block.
- Extraction was then tuned against 27 real filings, each case now a test:
  - **Not shares of total revenue:**
    - contract-type splits ("Of our U.S. government revenue, fixed-price contracts
      accounted for 51%")
    - segment shares ("Defense Systems represented 13%")
    - international subsets ("operating internationally represented 42%")
    - concentration thresholds ("no other customer accounted for more than 5%")
    - table total rows ("Total … 100.0 %")
    - combined groupings ("DoW and IC customers")
  - **Year lists** ("68%, 67% and 69% of total revenues in 2025, 2024 and 2023")
    take the current year.
  - **Closest figure wins:** the number nearest the agency name is used, not an
    earlier one in the same sentence.
  - "Department of War" / "DoW" are recognized.
  - "U.S." no longer ends a sentence early in matching.
  - DoD-subject sentences ("The DoD, our principal U.S. government customer,
    accounted for 63%") are read as DoD share.
  - "derived from sales to US Government customers … was 75%" phrasing is handled.
- `--edgar` won't apply a filed government share that's below the DoD share it keeps
  (e.g. GE's 10% direct-sales figure vs. 42% DoD). That combination is impossible and
  signals a definition mismatch; it's noted in the company's data notes instead.
- When the filing text states backlog but not revenue, backlog/revenue is computed
  from the company's fundamentals revenue.
- `--json` run metadata records `--xbrl` / `--edgar`, and `--compare` notes when two
  runs used different SEC enrichment.

### `--source live` verified against the real site
- **The site moved to war.gov.** It renders its listing with a JS component whose links
  sit in `article-url` attributes, so the scraper never reached an announcement. It now
  follows them, and the default URL is war.gov.
- Fixes from a real announcement (Oct. 23, 2026), saved as a test fixture:
  - **Shared multiple-award ceilings** ("A …; B …; and C … are awarded a shared $98M
    ceiling") are skipped instead of credited to the first company (HII).
  - **Obligated funding is summed across clauses** ($582,062 + $15,838 for Fluor), and
    a later "expired" amount isn't counted.
  - "(Awarded Sept. 24, 2026)" sets the award date.
  - "completed on <date>" is recognized.
  - The announcement's own "Northrup Grumman" misspelling maps to NOC.
- `--source live` runs no longer participate in change tracking. One day's
  announcements diffed against the 12-month USAspending history would show most names
  as dropped and fire false REDUCE signals.

### USAspending fetch rebuilt from live end-to-end runs
- **The default window returned almost nothing.** DoD contract data is published with
  a ~90-day delay, so "fiscal year to date" in late October found **5 awards and 1
  public company**. The default is now the **trailing 12 months** (`--days N`
  overrides), which gave 695 awards and 35 companies in the same live session.
- **Values are now obligations made within the window,** summed per award from
  USAspending's transaction search. The old award search ranked awards by
  *lifetime* value and included any award with activity, so decade-old mega-awards
  (a 2017 Electric Boat contract at $35.7B) dominated. The lifetime total is kept as
  `lifetime_value_millions`.
- **Completion dates were always empty in live runs:** `Period of Performance Current
  End Date` is not a valid award-search field and the API silently drops it. The fetch
  now uses `End Date`, so long-duration scoring works on live data.
- **Sole-source status and pricing type now come from award detail** (FPDS "extent
  competed" and "type of contract pricing") for each public company's largest awards,
  fetched concurrently. Live runs previously only matched the words "sole source" in
  descriptions, which USAspending descriptions almost never contain. Effectively every
  live contract was treated as competed (DoD Stability −7 to −16, Catalyst up to −16).
- Pricing code `V` (cost-plus-incentive-fee) was mislabeled time-and-materials;
  T&M is `Y`/`Z`.
- **Contract velocity uses total DoD obligations per company** (USAspending recipient
  totals, all awards) rather than the top-1,000-transaction sample. BAH showed $47M
  from the sample; its actual total is $1.9B. Because prime contracts never cover all
  DoD revenue (subcontracts, FMS and classified work don't appear), the markers are
  now relative to the peer median instead of an absolute 1.0× line. Previously every
  company read "📉 below run-rate".
- Contract velocity annualizes over the span that actually has published data (window
  start → latest action date), not the nominal window. The JSON run metadata records
  the window and the data-through date.

### Ticker resolution — live-run findings
- The EDGAR fallback no longer matches **joint ventures** to public companies.
  Live examples: "C AND C JOINT VENTURES" → JYNT (The Joint Corp, chiropractic) and
  contractor JVs like "FLATIRON-AECON JOINT VENTURE".
- Metro Machine Corp. (GD NASSCO-Norfolk) → GD; all BAE Systems U.S. units, Airbus U.S.
  and Glencore → foreign-listed parents; Blue Origin → private.
- New mappings for unmatched or mismatched live awardees: Dynetics → LDOS, Dell
  Marketing → DELL. Private, foreign or nonprofit suppressions for Nova Group (was →
  NVMI, Nova Ltd, at 1.00 confidence), Griffon Aerospace (was → GFF), Kongsberg,
  Rolls-Royce, Fincantieri Marinette Marine, Ultra Maritime, FlightSafety, Thalle,
  TOTE, Draper Lab, Johns Hopkins and Martin's Point.

### Sector classification from PSC / NAICS codes
- USAspending descriptions now carry the award's PSC and NAICS descriptions. Specific
  codes are a strong vote (PSC +3, NAICS +2); generic ones such as "NATIONAL DEFENSE
  R&D SERVICES" defer to the keyword vote. An audit of the live run's largest
  contracts fixed managed-healthcare → Shipbuilding ($1.5B, via "carrier"), guided
  missiles → Logistics ($1.2B), transportation → Space ($2.0B), aircraft components →
  Industrial ($2.1B), space vehicles → Defense Prime, and utilities construction →
  Cloud/IT.
- Keyword fixes: "carrier" → "aircraft carrier"; "laboratory" and "circuit" count
  half; added managed-health-care and strategic-metals terms. Ties prefer the sector
  with more specific evidence.

### Quiet mode
- **`--quiet` / `-q`** captures the pipeline's console output and prints a compact
  summary: number of companies scored, deployable %, each allocated / wait / unvalued
  name with its action, material changes, and output paths. A data-source fallback
  warning is always printed. It also works with `--watch`, for cron-style monitoring.

### Signal track record
- **`--history TICKER`** prints a company's saved live-run score history (date, score,
  price, bear MoS, verdict, action) and its allocation signals, without running the
  pipeline.
- **The tool now builds its own out-of-sample record.** Each live run logs allocation
  signals to `data/signal_log.json`. A signal opens when a name first gets an
  allocation and closes when the allocation goes to 0, with dates and prices. Section
  11 gains a **Signal Track Record**: realized returns for closed signals,
  mark-to-market for open ones, and mean / median / hit rate. It's a step toward the
  #1 limitation, since the weights have never been backtested.
- `score_history.json` entries now include price and action.
- **Test isolation:** a shared `conftest.py` redirects every persisted-state path to a
  temp directory, so tests that force change tracking on can never touch the real
  `data/` history files.

### Packaging
- **CI:** a GitHub Actions workflow runs the offline suite on Python 3.9–3.13. Locally
  the suite was verified on 3.10 and 3.14, and a test parses every source file with 3.9
  grammar so 3.10+ syntax can't slip in.
- **`dod-agent` command:** `pip install -e ".[dev]"` installs a console entry point
  that works from any directory with the same flags as `python main.py`. The install
  is editable because data and reports live in the repo.
- The version is single-sourced from `main.__version__` (pyproject said 1.0.0 while
  `--version` said 1.1.0). A `dev` extra installs pytest.
- `main.cli()` returns an exit code (`--compare` failures exit 2).

### Data provenance
- **Report header shows fundamentals coverage**: how many companies have live +
  curated data, live-only data (no DoD %/backlog/moat curation) or none, with a
  "treat as directional" note when any rely on less.
- `config.CURATED_GOV_REVENUE_PCT` holds *total* U.S.-government revenue %, but it was
  written into `dod_revenue_pct` (counting e.g. Medicare as DoD exposure). It now only
  fills `government_revenue_pct`. The fallback never fired for current tickers, since
  all have curated DoD figures. **Review needed:** the table disagrees with the curated
  overlay's government % for several healthcare names (HUM 22 vs 92, UNH 20 vs 60, CNC
  8 vs 95, CI 15 vs 3). The overlay wins, and the numbers were left for you to verify.
- "No longer appearing" lists every dropped ticker. The old message blamed a
  "live→mock source switch", which can no longer happen.

### No valuation from invented inputs
- **The DCF no longer invents a cash-flow margin.** With the FCF margin unknown it
  assumed 8% and reported the result as intrinsic value and MoS, and that drove the
  deployment tier and position size. It now declines to value ("Not valued — FCF
  margin unknown").
- PA+ names without a valuation get a new 🔍 **Unvalued** tier: action "Research (no
  valuation)", 0% allocation, a bullet in the executive summary and a matching
  checklist verdict. Previously a missing MoS fell into the 50%-sized "Research
  Priority" tier.
- The discount-rate rationale no longer states unknowns as facts ("Very low DoD
  concentration (0%)", "Small cap (<$1B)", "Very thin FCF margin"). Unknown DoD share
  adds an explicit +0.5% "unverified durability" premium; unknown size makes no
  adjustment.

### More missing-data-as-best-case fixes
- **Missing metrics are no longer reported as bad ones.** A missing ROE was flagged
  "Negative ROE", which is a red-flag keyword, so it appeared in Section 3. Missing FCF
  margin read as "Negative free cash flow", and missing operating margin as "Low
  operating margin (0.0%)". The unprofitable-business cap could fire when both margins
  were simply unknown. Missing values now read "N/A", and the cap and flags require
  known values.
- **Contract Catalyst** divided by revenue and market cap that defaulted to **$1M**
  when unknown, so any award read as "2,000% of revenue" and earned the maximum (a
  company with no data scored 73/100 on this component). Unknown now earns neutral
  points (it scores 41).
- **Specialist tier** treated unknown market cap, DoD % and contract/revenue as
  *meeting* the criteria, so a company with no data was "In Tier" with a bonus. Each
  dimension must now be known to count, and fewer than two known gives status Unknown
  with no bonus.
- The "why it might not matter" narrative said "DoD revenue is only ~0%" when DoD
  share was simply unknown.
- `--compare` against the previous build confirms no change to the fully populated
  mock universe.

### "What Would Change My Mind"
- The fragility table showed impossible drops (Balance Sheet scoring 46 "needs −88
  pts") as 🟢 Resilient. Each row now shows the score the component would have to
  reach, and components that can't flip the verdict alone are marked ⚪ and excluded
  from the scenarios.
- Scenario narratives state "from X to Y" and what that would take, instead of
  claiming one input moves a component further than its weight allows ("FCF margin
  compression would reduce Buffett Quality by ~35 pts", when FCF margin is worth 15).
  When no component can flip the verdict alone, the analysis says so.

### Data checks
- New `⚠️ DATA CHECK` when FCF yield and the FCF implied by the normalized margin
  (margin × revenue ÷ market cap) differ by more than 2×. The Graham multiples and the
  DCF then disagree about cash generation; a common cause is a revenue base from before
  an acquisition. An audit of the curated dataset found this in 3 of 39 companies
  (AVAV, FLR, UNH). Curated values were not changed without sources; the check makes
  the conflict visible and counts against Signal Strength.

### `--compare`
- **`python main.py --compare OLD.json NEW.json`** diffs two `--json` exports:
  per-company score Δ, verdict, action and size changes, plus new and removed names
  and total deployed %. It works for any two runs, offline included, which makes it
  the way to see what an edit to `config.py` or the curated overlay actually does
  (recipe in the README). It warns when the runs used different display filters, and
  rejects pre-v2 exports with a clear message. The JSON run metadata now records
  `--tickers`.

### Report scope and honesty
- **`--deep-dives {all,actionable,none}`**: limit Section 7 to PA+, expensive-quality
  and Watchlist names (the mock report drops from ~2,680 to ~1,980 lines; live reports
  with 30+ companies shrink more). Omitted names are listed. The default stays `all`.
- Section 6 and the README now state that USAspending award amounts are **cumulative
  lifetime obligations** for any award with activity in the window. Old multi-year
  awards modified this year count in full, so velocity and contract-materiality can be
  *overstated*; the old note only warned about understatement.
- `--watch` no longer prints "No material changes" for a run where no comparison was
  possible (offline or fallback data). It says tracking was off.

### `--edgar` 10-K extraction
- Percentages are only taken from share-of-revenue statements. A match whose own
  text describes a change ("increase", "growth", "budget", "margin", …) or lacks
  revenue/sales context is skipped. Previously the first % near "DoD" anywhere in
  the filing won.
- A stated government % is no longer overridden by one derived from two separately
  regex-matched dollar figures. Derived government % (5–100%) and backlog/revenue
  (0.1–15×) are range-checked, and a DoD % above the government % is dropped as
  inconsistent.
- **Low-confidence extractions no longer overwrite curated data.** Only extractions
  that corroborate at least two fields replace curated DoD %, government % or
  backlog. Low-confidence hits just fill empty fields, and every replacement is
  noted in the company's data notes.

### Live-run experience
- **Material changes print in every live run** (SELL / REDUCE / REVIEW / NEW BUY /
  imminent earnings), not only in `--watch` mode, so a downgrade on a name you hold
  can't sit unnoticed in the report.
- Alerts are computed once inside the pipeline, against the snapshot loaded *before*
  the run overwrites it. `--watch` reuses them for its summary and email instead
  of recomputing, and the duplicate alert block is gone.
- **Fundamentals are fetched concurrently** (4 workers) in live runs. Each yfinance
  lookup is several HTTP round-trips, and doing them one at a time dominated live-run
  time. Order and results are unchanged, and offline runs stay sequential.

### Maintenance and transparency
- **Signal Strength shows how it was earned.** The per-component breakdown was
  computed and then thrown away. It now prints under the score in each deep dive
  (e.g. `score ≥75 (+3) · bear MoS +16% (+3) · data A (+2) · history <3 runs (+0) ·
  no data flags (+1)`) and is included in the JSON export.
- Added direct tests for the DCF growth blend (`_growth_assumptions`): the
  three-source weights, two-source fallbacks, out-of-range rejection, scenario
  ordering, and the moat and negative-FCF adjustments. It drives every scenario IV
  but was imported by the DCF tests and never exercised.
- pyflakes-clean `src/` and `tests/`: removed unused imports and dead variables,
  and made `edgar.py`'s type hints resolvable.

### defense.gov scraper (`--source live`)
- **Contract values were a million times too large.** defense.gov prints full dollar
  figures ("$4,513,215,000"); the scraper kept them in dollars while the whole
  pipeline uses millions, maxing out every contract-materiality score.
- The default URL is the Contracts *listing* page, which the old parser could never
  read. The scraper now follows the newest "Contracts For <date>" announcement
  linked from it.
- Rewritten as a paragraph parser (`parse_dod_announcement_html`):
  - branch from agency headings (ARMY, NAVY, DLA, …) and the contracting activity
  - funded amount from "funds … were obligated", so the IDIQ haircut can apply
  - completion date from "estimated completion date of …" / "completed by …" (it was
    previously stored as the *award* date); the award date is now the announcement
    date
  - sole-source detection from statutory language (10 U.S.C. 3204(a)(1) / 2304(c)(1),
    "not competitively procured") and competitive detection from offers received
  - multi-awardee "The following companies…" paragraphs skipped
- Fixture-based tests in the published announcement format.

### Sector classification
- A probe of 25 realistic USAspending descriptions found 9 misclassified; all 28
  probe cases now pass and are regression-tested. Fixes:
  - **Plurals match:** `helicopter` ↔ HELICOPTERS, and `cybersecurity` /
    `ammunition` are recognized.
  - **Generic activity words count half,** so "AIRCRAFT MAINTENANCE AND LOGISTICS
    SUPPORT" is Aerospace and "RADAR SYSTEM SUSTAINMENT" isn't Logistics.
  - "electronic warfare" and "directed energy" moved from Infrastructure /
    Construction to Defense Prime.
  - Jet fuel / JP-8 / subsistence go to Logistics, not Energy / Nuclear.
  - Added keywords for artillery, ordnance, radar, Black Hawk, JLTV and other
    tactical vehicles, SDA layers and military construction.
- Documented in METHODOLOGY.md.

### Curated-data freshness
- Every `data/mock_fundamentals.json` entry now has a `curated_as_of` date, initialized
  from the last commit that touched it (`git blame`). Live runs carry it through the
  overlay.
- Section 11's completeness table shows each company's curated date and age. Entries
  older than 180 days are ⚠️-flagged there, and they turn the Pre-Deployment
  Checklist's data-confidence check into a caution. The JSON export includes the date.

### Ticker resolution
- **The fuzzy "prefix" pass was dead code.** It sat in an `elif` behind a substring
  check that always matched first and then scored below threshold. Subsidiary names
  like the README's own example `HUMANA GOVERNMENT BUSINESS → HUM` — and
  `TEXTRON SYSTEMS`, `KBR WYLE SERVICES`, `SAIC GEMINI`, `BWXT NUCLEAR OPERATIONS` —
  never resolved through the curated map. Matching is now whole-word: a brand that
  starts the name matches at 0.8–0.9× confidence; a multi-word brand later in the
  name at 0.75×; single-word brands mid-name are ignored.
- **Word boundaries:** `MOSAIC INC` no longer resolves to SAIC.
- Name normalization strips "the" and stacked suffixes ("Corporation" was only
  removed after a comma), so `BATH IRON WORKS CORPORATION` hits its exact key.
- `data/ticker_map.yaml`: added Honeywell, Oshkosh, Aerojet Rocketdyne (L3Harris),
  Rockwell Collins (RTX), Insitu (Boeing) and private ManTech, United Launch
  Services, ADS and Parsons Electric (a collision with PSN); two entries were missing
  `confidence` (Bath Iron Works silently resolved at 0.8). New map well-formedness test.

### Report wording accuracy
- The Pre-Deployment Checklist said **"✅ Ready to Deploy — All checks clear"** when
  most checks couldn't run (offline runs have no earnings date, consensus, 52-week
  range, insider data or rates). Checks that can't run now make the verdict
  "⚠️ Conditional Deploy" and are named.
- "Why it matters" / "why it might not matter" narratives used `str.capitalize()`,
  which lowercased everything after the first letter ("(shipbuilding)", "dod") and
  left later sentences starting in lowercase. Each sentence is now capitalized
  properly.
- The "What would change my mind" exit rule referred to "❌ scenarios" that never
  appear.

### EDGAR and configuration
- **Ticker resolution no longer stalls when the SEC is unreachable.** When the
  weekly company-index refresh failed, the error propagated and the next unresolved
  awardee retried the 30-second download. A live run has ~340 of those, and the
  usable cached index was ignored throughout. A failed refresh now falls back to the
  cached copy with one warning. With no cache at all, lookups return "unresolved"
  without recording permanent misses for a temporary outage.
- `--edgar` / `--xbrl` downloaded SEC's ~1 MB ticker→CIK file once **per ticker**.
  It's now fetched once per run and cached.
- The XBRL staleness guard was a hard-coded `year < 2022`, which treated 4-year-old
  filings as current in 2026. It's now relative to today (older than 3 years =
  stale).
- EDGAR requests now send a configurable User-Agent (`DOD_AGENT_SEC_USER_AGENT`)
  instead of a hard-coded `research@example.com` placeholder, per SEC fair-access
  rules. Documented in the README.
- An invalid sector name in `config.TICKER_SECTOR_OVERRIDES` was silently ignored;
  it now prints a warning. New config-integrity tests: weights sum to 1, verdict
  thresholds descend, override and keyword sectors are valid, and the specialist
  band and cluster caps are sane.

### Robustness
- New randomized robustness suite: 25 sparse/extreme universes (35% of fields
  missing, negative or zero FCF, no price, mixed contracts) through scoring, the full
  report, `--brief` and both exports. It asserts no crash and no leaked `None%` /
  `+-` / `$None` artifacts. A 400-universe exploratory run found none after this
  round of fixes.
- **Contract velocity (Section 6) annualizes over the actual fetch window.** With
  `--days 60` it used to divide 60 days of awards by the fiscal-year-to-date span,
  understating velocity several-fold. The section also no longer claims a
  "1,000-contract sample" regardless of size.

### Documentation
- **README rewritten** as an entry point: quick start, what the output looks like
  (with a column legend), how the pipeline works, a complete command-line reference
  grouped like `--help`, how verdicts become actions and sizes, a scoring/valuation
  summary, customization, monitoring and limitations. The ~330-line accumulated
  feature log, which had drifted from the code (tiers, sizing, rate sensitivity),
  is replaced by two maintained references:
  - **[docs/REPORT_GUIDE.md](docs/REPORT_GUIDE.md):** section-by-section guide to the
    report, a glossary, and a suggested reading order.
  - **[docs/METHODOLOGY.md](docs/METHODOLOGY.md):** every point table, cap, verdict
    rule, DCF parameter, sizing rule, Signal Strength rule and red-flag trigger,
    written from the code.
- New test: every CLI flag is documented in the README, the README documents no
  non-existent flags, and `setup_live.sh` only uses real flags.
- `setup_live.sh` installs from `requirements.txt` (it was missing `curl_cffi`,
  needed by `--source live`), smoke-tests the offline pipeline, and shows current
  examples.
- `reports/*.csv` is git-ignored; removed an empty stray `{data,src,reports}`
  directory left by a failed `mkdir` brace expansion.

### `--brief` one-pager
- Opens with a provenance line (contract count, companies scored, live vs. mock
  fundamentals) and the same **Situation** bullets as the full report's executive
  summary (shared code, so they can't diverge).
- The "Actionable Names" table previously listed every company; it now shows PA+,
  expensive-quality and Watchlist names with base *and* bear MoS, and lists the
  Low Conviction / Ignore tickers in one line. A legend explains the columns.
- Thesis lines end with the action and size; up to two red flags per name, trimmed
  at a word boundary instead of cut mid-word at 120 characters.
- Fixed a misleading bear-case red flag: "Positive base-case MoS assumes growth
  holds" was printed even when the base case was negative.

### Command line
- `--help` is organized into groups (data sources / filters / output / portfolio /
  monitoring) with an examples section; new `--version`.
- **Input validation:** `--top 0`, negative `--days`/`--min-score`/`--min-*`,
  `--watch-interval` under 60s, non-positive `--portfolio-size`, and `--brief` with
  `--no-report` are rejected with a clear message instead of silently misbehaving.
  `--alert-email` without `--watch` and `--days` with a non-USAspending source print a note.
- **New `--tickers GD,HII,…`** focuses the console, report and exports on specific
  names (and says when a requested ticker had no contracts in the run).
- **`--portfolio [PATH]`** now does something: it reviews positions from any file
  (`data/portfolio.json` is still picked up automatically). Held positions that won
  no contracts in the current window now get a live price for P&L instead of "—",
  and the review checks against the full universe, not the display-filtered list.
- **Console ranking** gains `Sig` (Signal Strength) and `Action` (with size) columns
  and a legend; the bear-case shield is shown as `S+16%` so columns stay aligned
  (the 🛡 emoji is double-width in most terminals); money columns are tidied
  (`+$380`, not `$+380`); prints a hint when filters leave no companies.
- The module docstring no longer claims `--source mock` is fully offline (it still
  fetches live fundamentals unless you add `--no-live`).

### Exports
- **`--json` is now a complete, self-describing export** (schema v2): a top-level
  object with run metadata (contract source, live vs. mock fundamentals, lookback,
  fallback note, whether change tracking ran, filters, 10-yr yield) and one record
  per company with components, verdict, Signal Strength, action, position size and
  rationale, price/market cap/DoD %, DCF IVs/MoS/reverse-DCF/discount rate/stress IV,
  specialist tier, contract counts and red flags. ⚠️ *Breaking:* the file used to be
  a bare list of score records — read `doc["companies"]` now.
- `--json PATH` / `--csv PATH` choose the output path; **`--csv`** is new (one flat
  row per company, for spreadsheets).
- Signal Strength and position sizing are computed for the full universe before
  display filters, so `--top 5` shows the same sizes as the full report, and they
  are available to the console, exports and `--no-report` runs (previously they
  were only computed inside report generation).

### Report navigation
- **Linked table of contents** at the top of every full report, including a jump
  list to each company's deep dive.
- Section 11's data-completeness and score-stability tables rendered *above* the
  "## 11" heading (so they looked like part of Section 10); they now sit under it,
  with the limitations table as "Known Limitations".
- Section 10 was a second "Sector Peer Comparison"; renamed **Sector Valuation vs.
  Peer Median** so it's distinguishable from 1d.
- Sections 8 and 9 (up to 1,000 rows on live runs) collapse into a `<details>`
  block when longer than 25 rows; unmatched awards are now sorted by value.

### Scoring accuracy
- **Missing leverage data no longer scores as "no debt".** A missing Debt/EBITDA was
  read as 0.0× and earned the full 30/30 Balance Sheet points — yfinance leaves it
  empty when EBITDA ≤ 0, so a loss-making, heavily indebted company (e.g. BA) got the
  best possible leverage score. Now: net cash → 30, net debt with undefined
  Debt/EBITDA → 3 plus a red flag, nothing known → neutral 12. Missing net debt is
  neutral (8/20) instead of "minimal net debt" (16/20). Management's debt-discipline
  check uses only the ratios that are actually known (both missing → neutral).
- **Red flags the README documents now actually appear.** Section 3 is filtered by
  keyword, and single-customer concentration, negative interest coverage, current
  ratio < 1.0, IDIQ under-funding, very high Debt/EBITDA and high net debt never
  matched — they were computed and then dropped.
- **Live runs apply the curated overlay fields the README promised:**
  `revenue_cagr_3yr` and `revenue_growth_forward` (the 40% / 35% DCF growth anchors)
  fill in when yfinance lacks them, and a curated `shares_chg_1yr_pct` overrides
  yfinance's diluted-share delta. Previously only gov%/DoD%/backlog/moat/ROIC were
  overlaid.
- Contract duration parses the completion year instead of substring-matching
  `"203"` — 2040s contracts now count as long-duration in DoD Stability.

### DCF accuracy
- **Sensitivities are now exact re-runs of each company's DCF** (`dcf.revalue()`),
  replacing a single rule of thumb (terminal value = 70% of IV, "~10.8% per 1pp",
  terminal growth assumed to be 3% for everyone). On the mock universe a +1pp
  discount-rate move actually cuts IVs by ~17–21%, so the old figure understated
  rate risk by almost half. Affected: the Section 2c WACC and terminal-growth tables,
  rate-adjusted IVs in Macro Context, the macro IV-impact headline (now the median
  exact impact), the checklist's macro check, the brief-mode rates line, and the
  "rate spike" thesis-break scenario (now solves for the exact rate rise that erases
  the bear-case shield).
- The terminal-growth table shows each company's actual terminal rate (2.5–3.5%).
- **New stress scenario** in every DCF Detail table: bear-case growth *and* a 25%
  FCF-margin compression. The code previously defined bear/bull margin changes that
  were silently ignored for profitable companies (scenarios only ever varied growth);
  the dead code is gone, the behavior is documented, and the margin risk is now
  shown explicitly instead.
- **Reverse DCF bounds are flagged.** When the solver hits its −5% / 50% search
  bound the value is shown as `≤−5%/yr` / `≥50%/yr` with a caveat, instead of
  looking like a precise estimate.
- A DCF that throws now prints a warning instead of silently dropping valuation.

### Capital-deployment logic (tiers, sizing, actions)
- **PA+ names trading above base-case intrinsic value are no longer sized into
  positions.** They were labelled "Research Priority — positive base MoS" and given
  1.5–3% weights even with a *negative* base MoS (e.g. LMT at −17%). They now land
  in ⏳ *Wait for Entry* with 0% — matching the tier definitions in the README.
- **One source of truth.** Tier, size, action label and rationale are computed once
  (`report.apply_allocations()`) and stored on each `CompanyScore`. Previously the
  same rules were re-implemented in four places that had drifted (e.g. brief mode
  said BUY at bear MoS ≥ 0, the sizing table at > 0; one table said "25% only",
  another "Speculative 25%").
- **Cluster caps are enforced, not just reported.** Members of an over-cap cluster
  are scaled down proportionally, so the deployed total is what you'd actually hold.
  Clusters are now sector-based — the old hand-picked defense set included HII but
  not GD.
- "Watchlist buy triggers (price at which name enters PA+ territory)" were base-case
  IVs, which have nothing to do with the PA+ score threshold, and included Low
  Conviction/Ignore names. Renamed **Fair-value entry prices**, limited to
  Watchlist/expensive/wait names, and annotated when the stock is already below.
- **Executive summary fixes:** "base +-17%" and "(++0.03pp)" double signs; a yield
  *below* the DCF baseline was described as making IVs "optimistic" (it makes them
  conservative); rate impact now uses the computed IV impact rather than a separate
  `×10` approximation; "Actionable weight: 16.5% ()" empty parentheses.
- **Price-to-upgrade estimates** (Section 1c / "multiple expansion"): dividend yield
  now rescales with price, EV/EBITDA moves only the equity part of EV, names needing
  a *small* (<10%) drop were wrongly reported as "a price drop alone cannot push
  these to PA+", the "Est. Score at Target" column always printed ~68, and names
  held down by a hard score cap (e.g. ACN's DoD-concentration cap) are called out
  separately.
- The Pre-Deployment Checklist no longer says "✅ Ready to Deploy — execute at up to
  0.0%" for names with no allocation.
- PA+ threshold and component weights in report math now come from `config.py`
  instead of hard-coded 68 / 0.25 / 0.20 …
- Deep dives no longer crash when a DCF scenario has no growth figure.

### Run-history integrity
- **Mock/offline runs are no longer diffed against live history.** A `--source mock`
  or `--no-live` run used to load `data/last_scores.json` from the last live run and
  report large fake score moves, verdict flips and REDUCE signals. Change tracking now
  only runs live-vs-live; untracked runs say so in the report and show `—` in the
  console `Chg` column.
- A "live" run that **fell back to demo contracts** is no longer saved into history
  (it would have poisoned the next real comparison).
- Filtered runs (`--top`, `--min-score`, `--specialist-only`, …) now persist the
  **full** scored universe, so the next unfiltered run doesn't flag dozens of names
  as "new".
- `--watch` alerts use the same checker as the rest of the tool (adds the 7-day
  earnings alert the loop was missing) and are suppressed for untracked runs.
- Portfolio thesis checks (SELL / REDUCE / REVIEW / WATCH) are one shared function
  used by both the console review and the report section.
- Report timestamps were labelled "UTC" but were local time; they now show the real
  local timezone. The "Report saved" line is no longer printed twice, and the output
  directory is created if missing.
- History/snapshot write failures print a warning instead of failing silently.

### Data-source integrity
- **Fallback banner now actually fires.** `load_from_usaspending()` used to catch
  its own network errors and empty results and quietly return the bundled demo
  contracts, so the report's `🔶 DATA SOURCE FALLBACK` banner never appeared for
  the most common failure modes. It now raises `USAspendingUnavailable`, and
  `load_and_enrich()` performs the fallback *and* records the note for the report.
- `--source live` (defense.gov scrape) failures no longer crash the run; they fall
  back to demo data with the same banner.
- **`--days` works.** It was accepted but ignored (every run fetched the whole fiscal
  year). Default is still fiscal-year-to-date; `--days N` now fetches a rolling
  N-day window.
- **Award-type mapping fixed.** USAspending code `D` (definitive contract) was mapped
  to "Modification" and `C` (delivery order) to "Modification". Codes and their
  text labels (`DEFINITIVE CONTRACT`, `DELIVERY ORDER`, `BPA CALL`, …) now map to
  New Award / Delivery Order / Task Order. The Contract Catalyst score gives funded
  delivery/task orders +9 (previously they fell into the +4 "unknown type" bucket).
- A failure on a later results page keeps the awards already fetched instead of
  discarding them.
