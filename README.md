# DoD Contract Intelligence Agent

[![tests](https://github.com/jamesadelhelm/dod-contract-alpha/actions/workflows/tests.yml/badge.svg)](https://github.com/jamesadelhelm/dod-contract-alpha/actions/workflows/tests.yml)
![Python 3.10–3.14](https://img.shields.io/badge/python-3.10%E2%80%933.14-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Lint: ruff](https://img.shields.io/badge/lint-ruff-informational)](https://github.com/astral-sh/ruff)

**An equity-research pipeline that turns U.S. Department of Defense contract awards into a
ranked, position-sized watchlist of public companies.**

DoD contracts go to legal entities (`ELECTRIC BOAT CORPORATION`, `VERTEX AEROSPACE LLC`),
not stock tickers. This tool pulls twelve months of DoD obligations from USAspending.gov,
maps each awardee to its public parent, adds market data and SEC filings, and scores every
company on quality, value and a three-scenario DCF. The result is a report that says, for
each name, whether to **buy, start a partial position, wait for a better price, monitor, or
pass**, and how much to allocate.

![Terminal ranking from a live run](docs/images/terminal-ranking.svg)

**See the output:** [one-page brief](docs/examples/sample_brief.md) ·
[full report](docs/examples/sample_report.md) (both from a live run on 2026-12-03)

> **Research tool only. Not investment advice.** The scoring weights have not been
> backtested. See [Limitations](#limitations).

## Highlights

- **Four live data sources:** the USAspending API, SEC EDGAR (10-K text and XBRL), Yahoo
  Finance, and war.gov's daily contract announcements, with retries, on-disk caching and
  a visible fallback when a source is down.
- **Entity resolution:** subsidiaries are matched to public parents through a curated
  map of 250+ entries, whole-word fuzzy matching, and an SEC company-index fallback.
- **Valuation engine:** a six-part quality-and-value score, a bear/base/bull/stress DCF
  and a reverse DCF. Rate sensitivities are exact re-runs, not approximations.
- **Portfolio construction:** position sizes from DCF margins of safety, caps on correlated
  holdings, SELL / REDUCE / REVIEW signals between runs, and a log of the tool's own
  track record.
- **Built to be trusted:** missing data never scores as best case, and `--audit-curated`
  checks hand-maintained data against each company's latest 10-K.
- **Tested:** nearly 500 offline tests on Python 3.10–3.14 in CI, including end-to-end
  runs and fixtures from real filings and announcements.

**Stack:** Python · requests · BeautifulSoup · curl_cffi · yfinance · PyYAML · pytest · ruff ·
GitHub Actions

## How it works

1. **Fetch.** Pull the last 12 months of DoD contract obligations from USAspending.gov.
2. **Resolve.** Match each awardee to its public parent company, e.g.
   `ELECTRIC BOAT CORPORATION` → General Dynamics (GD).
3. **Enrich.** Add prices and financials from Yahoo Finance, filings from SEC EDGAR, and
   curated DoD revenue share, backlog and moat ratings.
4. **Score.** Rate each company on six quality and value components, and value it with a
   bear / base / bull discounted-cash-flow model.
5. **Size.** Turn scores and margins of safety into an action (buy, start, wait, monitor,
   pass) and a position size.
6. **Report.** Print a ranking and write a markdown report or one-page brief, with optional
   JSON / CSV exports and email alerts.

The [usage guide](docs/USAGE.md#how-it-works) has the details of each step, and the
[methodology](docs/METHODOLOGY.md) has every formula.

## Quick start

Requires Python 3.10+.

```bash
git clone https://github.com/jamesadelhelm/dod-contract-alpha.git
cd dod-contract-alpha
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

python3 main.py --source mock --no-live   # offline demo, about a second
python3 main.py                           # live run, about 30 seconds
```

`python3 -m dod_agent` works the same way, and `pip install -e .` adds a `dod-agent` command.

Each run prints a ranking and writes a markdown report to `reports/`. If live data can't be
fetched, the run falls back to bundled sample data and says so in a `🔶 DATA SOURCE FALLBACK`
banner. Don't act on a report that has one.

## Common commands

```bash
python3 main.py --brief                       # one-page summary instead of the full report
python3 main.py --tickers GD,HII,LDOS         # only the companies you follow
python3 main.py --specialist-only --top 10    # mid-cap names with high DoD concentration
python3 main.py --xbrl --json --csv           # add SEC financial data; export JSON and CSV
python3 main.py --portfolio-size 250000       # dollar amounts and share counts
python3 main.py --watch --alert-email you@example.com   # re-run daily, email material changes
python3 main.py --audit-curated               # check curated data against the latest 10-Ks
```

Every flag is in the [command-line reference](docs/USAGE.md#command-line-reference), or run
`python3 main.py --help`.

## Documentation

| Guide | What's in it |
|-------|--------------|
| [Usage guide](docs/USAGE.md) | All flags, reading the results, customization, monitoring, full limitations |
| [Report guide](docs/REPORT_GUIDE.md) | What each report section shows and what to do with it |
| [Methodology](docs/METHODOLOGY.md) | Exact scoring, DCF and position-sizing rules |
| [Example output](docs/examples/) | A real brief and full report |
| [Keeping the data current](docs/README.md#keeping-the-data-current) | Maintaining the ticker map and curated data |
| [Changelog](CHANGELOG.md) | What changed in each version |

## Limitations

- **Not backtested.** Weights come from first principles. Each live run logs its signals
  so a track record builds over time.
- **DoD data lags about 90 days**, so the most recent quarter of the window is thin.
- **Prime contracts only.** Subcontracts, foreign military sales and classified work don't
  appear in USAspending.
- **Curated data is hand-maintained.** DoD %, backlog and moat need periodic review against
  10-Ks; reports flag entries older than 180 days.

The [full list](docs/USAGE.md#limitations) covers data accuracy, DCF sensitivity and more.

## Development

```bash
pip install -e ".[dev]"      # installs pytest and ruff, plus a `dod-agent` command
python3 -m pytest            # full suite, offline, a few seconds
ruff check .                 # lint
```

```
dod_agent/
  cli.py                 command line and pipeline orchestration
  config.py              weights, thresholds, caps, sector rules
  fetch_usaspending.py   DoD contract data from USAspending
  parse_contracts.py     contract loading, war.gov scraper, fallback
  entity_resolution.py   awardee → public ticker
  edgar.py               10-K text and XBRL extraction
  fundamentals.py        market data and the curated overlay
  scoring.py, dcf.py     scores and valuation
  report/                one module per report part, plus sizing and formatting
data/                    ticker map, curated fundamentals, sample contracts
docs/                    usage guide, report guide, methodology, examples
tests/                   offline test suite
```

## License

[MIT](LICENSE). Contract data is public domain (USAspending.gov); market data comes from
yfinance and is subject to Yahoo's terms of service.
