"""
DoD Contract Intelligence Agent — command-line entry point.

Pipeline: fetch DoD contract awards → resolve awardees to public tickers →
fetch fundamentals → score (6 components + DCF) → size → report.

Quick examples (run `python main.py --help` for every option):
  python main.py                              # live contracts + live fundamentals
  python main.py --source mock --no-live      # fully offline demo
  python main.py --brief --top 10             # one-page summary of the top 10
  python main.py --tickers GD,HII --json      # focus on two names, export JSON
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from dod_agent import __version__
from dod_agent.config import DATA_DIR, REPORTS_DIR, TICKER_SECTOR_OVERRIDES
from dod_agent.console import configure_logging
from dod_agent.export import write_csv, write_json
from dod_agent.fundamentals import get_fundamentals_or_stub, get_macro_context
from dod_agent.models import CompanyFundamentals, CompanyScore, Sector, Verdict
from dod_agent.parse_contracts import load_and_enrich
from dod_agent.report import ReportInputs, annotate_scores, assess_position, fmt_usd, generate_report, save_report
from dod_agent.scoring import score_company

log = logging.getLogger(__name__)

_EPILOG = """\
examples:
  python main.py                                  live run (USAspending last 12 months + yfinance)
  python main.py --source mock --no-live          fully offline demo, no network
  python main.py --days 60                        only awards from the last 60 days
  python main.py --specialist-only --top 10       mid-cap, high-DoD names only
  python main.py --tickers GD,HII,LDOS            focus the report on specific tickers
  python main.py --brief                          one-page executive summary
  python main.py --json --csv                     also write JSON + CSV exports to reports/
  python main.py --portfolio-size 100000          add $ amounts and share counts to sizing
  python main.py --watch --alert-email me@x.com   re-run daily, email on material changes

Reports are written to reports/report_YYYYMMDD_HHMM.md. Research tool only — not investment advice.
"""


def _positive_int(value: str) -> int:
    n = int(value)
    if n <= 0:
        raise argparse.ArgumentTypeError(f"must be a positive integer (got {value})")
    return n


def _non_negative_float(value: str) -> float:
    x = float(value)
    if x < 0:
        raise argparse.ArgumentTypeError(f"must be ≥ 0 (got {value})")
    return x


def _ticker_list(value: str) -> list[str]:
    tickers = [t.strip().upper() for t in value.split(",") if t.strip()]
    if not tickers:
        raise argparse.ArgumentTypeError("expected a comma-separated list, e.g. GD,HII")
    return tickers


def _prog_name() -> str:
    """How the user invoked the CLI, for --help and --version."""
    invoked = os.path.basename(sys.argv[0])
    if invoked == "dod-agent":
        return "dod-agent"
    if invoked == "__main__.py":
        return "python -m dod_agent"
    return "main.py"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=_prog_name(),
        description="DoD Contract Intelligence Agent — ranks public companies winning DoD contracts "
                    "through a Buffett/Graham quality-and-value framework with a 3-scenario DCF.",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    src = p.add_argument_group("data sources")
    src.add_argument("--source", choices=["mock", "live", "usaspending"], default="usaspending",
                     help="contract source: usaspending (default, structured API) | live (war.gov / defense.gov "
                          "daily-announcements scrape) | mock (bundled sample contracts)")
    src.add_argument("--no-live", action="store_true", dest="no_live", default=False,
                     help="use the curated offline fundamentals instead of yfinance "
                          "(combine with --source mock for a fully offline run)")
    src.add_argument("--days", type=_positive_int, default=None, metavar="N",
                     help="USAspending lookback: obligations from the last N days (default 365). DoD contract "
                          "data is published ~90 days late, so windows under ~120 days come back thin.")
    src.add_argument("--edgar", action="store_true",
                     help="fetch each company's 10-K from SEC EDGAR for gov revenue %% and backlog (slow)")
    src.add_argument("--xbrl", action="store_true",
                     help="fetch EDGAR XBRL data: 3-yr normalized FCF margin + backlog for capital-intensive sectors")

    flt = p.add_argument_group("filters (display only — sizing and history use the full universe)")
    flt.add_argument("--tickers", type=_ticker_list, default=None, metavar="LIST",
                     help="only show these tickers, comma-separated (e.g. GD,HII,LDOS)")
    flt.add_argument("--top", type=_positive_int, default=None, metavar="N",
                     help="only show the top N companies by score")
    flt.add_argument("--min-score", type=_non_negative_float, default=0.0, metavar="SCORE",
                     help="only show companies scoring ≥ SCORE (0–100)")
    flt.add_argument("--specialist-only", action="store_true",
                     help="only show mid-cap, high-DoD-concentration companies (specialist sweet spot)")
    flt.add_argument("--min-market-cap", type=_non_negative_float, default=0.0, dest="min_market_cap", metavar="M",
                     help="drop companies with market cap below M million dollars (e.g. 500 = $500M)")
    flt.add_argument("--min-liquidity", type=_non_negative_float, default=0.0, dest="min_liquidity", metavar="M",
                     help="drop companies trading less than M million dollars per day (e.g. 2 = $2M/day)")

    out = p.add_argument_group("output")
    out.add_argument("--output", default=None, metavar="PATH",
                     help="markdown report path (default: reports/report_YYYYMMDD_HHMM.md)")
    out.add_argument("--brief", action="store_true",
                     help="write a condensed one-page executive summary instead of the full report")
    out.add_argument("--deep-dives", choices=["all", "actionable", "none"], default="all", dest="deep_dives",
                     help="which companies get a Section 7 deep dive: all (default), actionable "
                          "(PA+, expensive-quality and Watchlist), or none — shortens long live reports")
    out.add_argument("--quiet", "-q", action="store_true",
                     help="suppress progress output and the full ranking; print only actionable names, "
                          "material changes, data warnings and output paths (for cron / --watch)")
    out.add_argument("--no-report", action="store_true",
                     help="skip the markdown report; print the ranking only")
    out.add_argument("--json", nargs="?", const="", default=None, metavar="PATH",
                     help="also save a JSON export (scores, DCF, sizing, run metadata); "
                          "default path reports/scores_YYYYMMDD_HHMM.json")
    out.add_argument("--audit-curated", action="store_true", dest="audit_curated",
                     help="compare the curated overlay (gov %%, DoD %%, backlog) with each company's latest "
                          "10-K from SEC EDGAR and print discrepancies with the source sentence, then exit "
                          "(all curated tickers, or --tickers LIST)")
    out.add_argument("--history", type=str.upper, default=None, metavar="TICKER",
                     help="print a ticker's saved score history and allocation signals (from live runs) and exit")
    out.add_argument("--compare", nargs=2, default=None, metavar=("OLD.json", "NEW.json"),
                     help="diff two --json exports (scores, verdicts, actions, sizes) and exit — "
                          "e.g. before/after editing config.py weights or the curated overlay")
    out.add_argument("--csv", nargs="?", const="", default=None, metavar="PATH",
                     help="also save a CSV ranking (one row per company) for spreadsheets; "
                          "default path reports/scores_YYYYMMDD_HHMM.csv")

    pf = p.add_argument_group("portfolio")
    pf.add_argument("--portfolio", nargs="?", const="", default=None, metavar="PATH",
                    help="review held positions (P&L + thesis check) from PATH; data/portfolio.json is "
                         "reviewed automatically when it exists. Format: data/portfolio_template.json")
    pf.add_argument("--portfolio-size", type=float, default=None, dest="portfolio_size", metavar="DOLLARS",
                    help="investable equity in dollars (e.g. 100000); adds $ amounts, share counts and "
                         "scenario P&L to the sizing table")

    mon = p.add_argument_group("monitoring")
    mon.add_argument("--watch", action="store_true",
                     help="re-run on an interval and print only material changes (SELL / REDUCE / REVIEW / NEW BUY)")
    mon.add_argument("--watch-interval", type=int, default=86400, dest="watch_interval", metavar="SECONDS",
                     help="seconds between --watch runs (default 86400 = 24h; minimum 60)")
    mon.add_argument("--alert-email", default=None, dest="alert_email", metavar="ADDRESS",
                     help="email material-change alerts in --watch mode; needs DOD_AGENT_SMTP_PASSWORD "
                          "in the environment (e.g. a Gmail app password)")
    mon.add_argument("--smtp-server", default="smtp.gmail.com", dest="smtp_server", metavar="HOST",
                     help="SMTP server for alert emails (default: smtp.gmail.com, port 587 STARTTLS)")
    mon.add_argument("--smtp-from", default=None, dest="smtp_from", metavar="ADDRESS",
                     help="sender / SMTP login address (default: same as --alert-email)")
    return p


def parse_args(argv=None):
    p = build_parser()
    args = p.parse_args(argv)
    if args.watch and args.watch_interval < 60:
        p.error("--watch-interval must be at least 60 seconds")
    if args.portfolio_size is not None and args.portfolio_size <= 0:
        p.error("--portfolio-size must be a positive dollar amount")
    if args.brief and args.no_report:
        p.error("--brief and --no-report are mutually exclusive (--brief is a report format)")
    if args.alert_email and not args.watch:
        print("Note: --alert-email only sends mail in --watch mode; ignoring it for this single run.")
    if args.days is not None and args.source != "usaspending":
        print(f"Note: --days only applies to --source usaspending; ignoring it for --source {args.source}.")
    elif args.days is not None and args.days < 120:
        print(f"Note: DoD contract data is published ~90 days late, so a {args.days}-day window will hold little "
              "or no data. Use --days 180+ (default 365), or --source live for same-day announcements.")
    return args


_LAST_SCORES_PATH    = DATA_DIR / "last_scores.json"
_SCORE_HISTORY_PATH  = DATA_DIR / "score_history.json"
_SIGNAL_LOG_PATH     = DATA_DIR / "signal_log.json"
_PORTFOLIO_PATH      = DATA_DIR / "portfolio.json"
_HISTORY_MAX_ENTRIES = 30


def _fetch_meta() -> dict:
    """Window of the last USAspending fetch, with the span that actually has data."""
    from dod_agent.fetch_usaspending import LAST_FETCH_META
    m = dict(LAST_FETCH_META)
    if m.get("start"):
        m["window_label"] = f"{m['start']} → {m['end']}"
        try:
            start = datetime.strptime(m["start"], "%Y-%m-%d")
            through = datetime.strptime(m.get("data_through") or m["end"], "%Y-%m-%d")
            m["effective_days"] = max((through - start).days, 1)
        except ValueError:
            pass
    return m


def _tracking_status(args, live: bool, data_source_fallback) -> tuple[bool, str | None]:
    """
    Decide whether this run participates in run-to-run tracking.
    Returns (tracking_enabled, reason_if_disabled).
    """
    if not live:
        return False, "fundamentals are offline mock data (--no-live)"
    if args.source == "mock":
        return False, "contracts are the bundled sample data (--source mock)"
    if args.source == "live":
        # One day's announcements is a different universe from the 12-month USAspending
        # history; diffing them would report most names as dropped and fire false REDUCEs.
        return False, "defense.gov daily announcements (--source live) aren't comparable with the USAspending history"
    if data_source_fallback:
        return False, "the live contract fetch failed and demo contracts were used"
    return True, None


def _load_score_history() -> dict:
    """Load rolling score history (up to _HISTORY_MAX_ENTRIES per ticker)."""
    try:
        if _SCORE_HISTORY_PATH.exists():
            return json.loads(_SCORE_HISTORY_PATH.read_text())
    except Exception:
        pass
    return {}


def _update_score_history(scores: list, fundamentals_map: dict) -> None:
    """Append current run to the rolling history file."""
    try:
        history = _load_score_history()
        run_date = datetime.now().strftime("%Y-%m-%d")
        for s in scores:
            entry = {
                "score": round(s.final_score, 1),
                "verdict": s.verdict.value,
                "bear_mos": round(s.dcf.bear_mos, 1) if s.dcf and s.dcf.bear_mos is not None else None,
                "date": run_date,
                "price": round(fundamentals_map[s.ticker].current_price, 2)
                         if fundamentals_map.get(s.ticker) and fundamentals_map[s.ticker].current_price else None,
                "action": s.action or None,
            }
            ticker_history = history.get(s.ticker, [])
            # Avoid duplicate entries for the same calendar date
            if ticker_history and ticker_history[-1].get("date") == run_date:
                ticker_history[-1] = entry  # overwrite same-day entry
            else:
                ticker_history.append(entry)
            history[s.ticker] = ticker_history[-_HISTORY_MAX_ENTRIES:]
        _SCORE_HISTORY_PATH.write_text(json.dumps(history, indent=2))
    except Exception as e:
        log.warning(f"  ⚠️  Could not update score history ({_SCORE_HISTORY_PATH.name}): {e}")


def _load_signal_log() -> dict:
    try:
        if _SIGNAL_LOG_PATH.exists():
            return json.loads(_SIGNAL_LOG_PATH.read_text())
    except Exception as e:
        log.warning(f"  ⚠️  Could not read {_SIGNAL_LOG_PATH.name}: {e}")
    return {}


def _update_signal_log(scores: list, fundamentals_map: dict) -> dict:
    """Open/close allocation signals for the track record (live runs only)."""
    from dod_agent.track_record import update_signal_log
    log = update_signal_log(_load_signal_log(), scores, fundamentals_map,
                            datetime.now().strftime("%Y-%m-%d"))
    try:
        _SIGNAL_LOG_PATH.write_text(json.dumps(log, indent=2))
    except Exception as e:
        log.warning(f"  ⚠️  Could not save {_SIGNAL_LOG_PATH.name}: {e}")
    return log


def _load_last_scores() -> dict:
    """Load previous run scores for delta comparison."""
    try:
        if _LAST_SCORES_PATH.exists():
            return json.loads(_LAST_SCORES_PATH.read_text())
    except Exception:
        pass
    return {}


def _earnings_within(f, days: int) -> bool:
    """True when the company reports earnings in 1..days days."""
    if not f or not getattr(f, "next_earnings_date", None):
        return False
    try:
        return 0 < (datetime.strptime(f.next_earnings_date, "%Y-%m-%d") - datetime.now()).days <= days
    except ValueError:
        return False


def _enrichment_label(args) -> str:
    """Which SEC enrichment a run used — recorded so runs on different data sources aren't diffed silently."""
    parts = [name for name, on in (("xbrl", getattr(args, "xbrl", False)), ("edgar", getattr(args, "edgar", False))) if on]
    return "+".join(parts) or "none"


def _save_last_scores(scores: list, fundamentals_map: dict, enrichment: str = "none") -> None:
    """Persist current run scores for next-run delta comparison."""
    try:
        data = {}
        for s in scores:
            f = fundamentals_map.get(s.ticker)
            data[s.ticker] = {
                "enrichment": enrichment,
                "score": round(s.final_score, 1),
                "verdict": s.verdict.value,
                "price": round(f.current_price, 2) if f and f.current_price else None,
                "base_mos": round(s.dcf.margin_of_safety_base, 1) if s.dcf and s.dcf.margin_of_safety_base is not None else None,
                "bear_mos": round(s.dcf.bear_mos, 1) if s.dcf and s.dcf.bear_mos is not None else None,
                "date": datetime.now().strftime("%Y-%m-%d"),
                "next_earnings_date": f.next_earnings_date if f else None,
                "earnings_alerted": _earnings_within(f, 7),
                # Component scores — enables attribution analysis when score changes materially
                "components": {
                    "bq": round(s.buffett_quality.raw, 1),
                    "gv": round(s.graham_value.raw, 1),
                    "ds": round(s.dod_stability.raw, 1),
                    "mq": round(s.management.raw, 1),
                    "cc": round(s.contract_catalyst.raw, 1),
                    "bs": round(s.balance_sheet.raw, 1),
                },
            }
        _LAST_SCORES_PATH.write_text(json.dumps(data, indent=2))
    except Exception as e:
        log.warning(f"  ⚠️  Could not save run snapshot ({_LAST_SCORES_PATH.name}): {e}")


def _load_portfolio(path: Path = None, explicit: bool = False) -> dict:
    """
    Load held positions ({ticker: {shares, cost_basis, thesis_*}}). A missing default
    file is normal (no portfolio); a missing or malformed file the user asked for
    by path is reported.
    """
    path = path or _PORTFOLIO_PATH
    if not path.exists():
        if explicit:
            log.warning(f"  ⚠️  Portfolio file not found: {path} (see data/portfolio_template.json)")
        return {}
    try:
        raw = json.loads(path.read_text())
    except Exception as e:
        log.warning(f"  ⚠️  Could not read portfolio file {path}: {e}")
        return {}
    # Strip comment keys used in the template; normalize tickers
    return {k.upper(): v for k, v in raw.items() if not k.startswith("_comment") and isinstance(v, dict)}


def _fill_portfolio_prices(portfolio: dict, fundamentals_map: dict, live: bool) -> None:
    """
    Held positions that won no contracts in this window still need a price for
    P&L. Fetch fundamentals for them (live or offline, matching the run) without
    scoring them — a company with no contracts would score artificially low.
    """
    for ticker in portfolio:
        if ticker not in fundamentals_map:
            f = get_fundamentals_or_stub(ticker, live=live)
            if f.current_price:
                fundamentals_map[ticker] = f


_VERDICT_EMOJI = {
    Verdict.STRONG_CANDIDATE: "🟢",
    Verdict.RESEARCH_FURTHER: "🟡",
    Verdict.POTENTIALLY_ATTRACTIVE: "🟡",
    Verdict.HIGH_QUALITY_BUT_EXPENSIVE: "🟠",
    Verdict.WATCHLIST: "🔵",
    Verdict.LOW_CONVICTION: "⚪",
    Verdict.IGNORE: "🔴",
}


def _print_ranking(scores: list, fundamentals_map: dict, last_scores: dict, tracking: bool) -> None:
    """Console ranking table. Plain ASCII markers in numeric columns keep them aligned."""
    log.info(f"{'#':<3} {'Ticker':<7} {'Score':>5} {'Chg':>5} {'Price':>7} {'Data':>5} {'MoS':>5} "
          f"{'Bear':>6} {'Sig':>5}  {'Action':<15} {'Verdict':<29} Sector")
    log.info("-" * 125)
    for i, s in enumerate(scores, 1):
        emoji = _VERDICT_EMOJI.get(s.verdict, " ")
        data_str = f"{s.data_completeness_pct:.0f}%" + ("!" if s.data_completeness_pct < 50 else "")
        is_ignore = s.verdict == Verdict.IGNORE
        mos_str = "N/A"
        if s.dcf and s.dcf.margin_of_safety_base is not None:
            mv = s.dcf.margin_of_safety_base
            # Suppress: positive MoS on an Ignore-rated name is a commercial DCF artifact
            mos_str = "-+" if is_ignore and mv > 0 else ("+0%" if abs(mv) < 0.5 else f"{mv:+.0f}%")
        bear_str = "N/A"
        if s.dcf and s.dcf.bear_mos is not None:
            bm = s.dcf.bear_mos
            if is_ignore and bm > 0:
                bear_str = "-+"
            elif bm >= 0 and s.deployment_tier == "tier1":
                bear_str = f"S{bm:+.0f}%"  # S = shield: positive even in the bear case
            else:
                bear_str = "+0%" if abs(bm) < 0.5 else f"{bm:+.0f}%"
        f_row = fundamentals_map.get(s.ticker)
        price_str = fmt_usd(f_row.current_price) if f_row and f_row.current_price else "—"
        prev = last_scores.get(s.ticker)
        if not tracking:
            chg_str = "—"
        elif prev:
            delta = s.final_score - prev["score"]
            chg_str = f"{delta:+.1f}" if abs(delta) >= 0.1 else "="
        else:
            chg_str = "new"
        action = s.action + (f" {s.position_size_pct:.1f}%" if s.position_size_pct > 0 else "")
        log.info(f"{i:<3} {s.ticker:<7} {s.final_score:>5.1f} {chg_str:>5} {price_str:>7} {data_str:>5} "
              f"{mos_str:>5} {bear_str:>6} {s.signal_strength:>2}/10  {action:<15} "
              f"{emoji} {s.verdict.value:<26} {s.sector.value}")
    if scores:
        log.info("\nMoS/Bear = base/bear-case DCF margin of safety · S = bear-case shield (Tier 1) · "
              "-+ = suppressed for Ignore-rated · Sig = Signal Strength · Data ! = <50% complete")


FUNDAMENTALS_WORKERS = 4  # concurrent yfinance lookups; more invites Yahoo rate limiting


def _prefetch_fundamentals(names: dict, live: bool) -> dict:
    """
    Fetch fundamentals for {ticker: company_name}, preserving order. Live lookups
    run on a small thread pool — each is several HTTP round-trips and they
    dominated live-run time when done one by one. Offline lookups are instant.
    """
    if not live or len(names) <= 1:
        return {t: get_fundamentals_or_stub(t, n, live=live) for t, n in names.items()}
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=FUNDAMENTALS_WORKERS) as pool:
        futures = {t: pool.submit(get_fundamentals_or_stub, t, n, live) for t, n in names.items()}
        return {t: fut.result() for t, fut in futures.items()}


def _signed_dollars(x: float) -> str:
    """+$1,234 / -$1,234"""
    return f"{'-' if x < 0 else '+'}${abs(x):,.0f}"


def _print_portfolio_review(portfolio: dict, scores: list, fundamentals_map: dict) -> None:
    """
    Print a portfolio review table comparing held positions against current scores.
    Detects thesis changes (verdict downgrade, bear MoS sign flip, score decay).
    """
    if not portfolio:
        return

    score_map = {s.ticker: s for s in scores}
    total_market_value = 0.0
    total_cost_value   = 0.0
    total_pnl          = 0.0
    any_alert          = False

    log.info("\n" + "=" * 70)
    log.info("  PORTFOLIO REVIEW")
    log.info("=" * 70)
    log.info(f"{'Ticker':<7} {'Shares':>6} {'Cost':>9} {'Now':>8} {'P&L $':>9} {'P&L%':>6} "
          f"{'Score':>6} {'Bear':>6}  {'Thesis Status'}")
    log.info("-" * 80)

    review_rows = []
    for ticker, pos in portfolio.items():
        cost    = pos.get("cost_basis", 0.0)
        shares  = pos.get("shares", 0)

        s = score_map.get(ticker)
        f = fundamentals_map.get(ticker)
        cur_price = (f.current_price if f and f.current_price else None)

        # P&L
        if cur_price and shares:
            market_val = cur_price * shares
            cost_val   = cost * shares
            pnl_abs    = market_val - cost_val
            pnl_pct    = (cur_price - cost) / cost * 100 if cost else 0
            total_market_value += market_val
            total_cost_value   += cost_val
            total_pnl          += pnl_abs
            now_str  = f"${cur_price:.2f}"
            pnl_str  = _signed_dollars(pnl_abs)
            pnlp_str = f"{pnl_pct:+.1f}%"
        else:
            now_str = pnl_str = pnlp_str = "—"

        # Thesis status
        status, alert = assess_position(pos, s)
        any_alert = any_alert or alert is not None
        if s:
            cur_bear  = s.dcf.bear_mos if s.dcf else None
            score_str = f"{s.final_score:.1f}"
            bear_str = (
                f"🛡+{cur_bear:.0f}%" if cur_bear and cur_bear > 0
                else (f"{cur_bear:.0f}%" if cur_bear is not None else "—")
            )
        else:
            score_str = "—"
            bear_str  = "—"

        review_rows.append((ticker, shares, cost, now_str, pnl_str, pnlp_str,
                             score_str, bear_str, status))

    for ticker, shares, cost, now_str, pnl_str, pnlp_str, score_str, bear_str, status in review_rows:
        cost_str = f"${cost:,.2f}"
        log.info(f"{ticker:<7} {shares:>6} {cost_str:>9} {now_str:>8} {pnl_str:>9} {pnlp_str:>6} "
              f"{score_str:>6} {bear_str:>6}  {status}")

    log.info("-" * 80)
    if total_cost_value > 0:
        total_pnl_pct = total_pnl / total_cost_value * 100
        log.info(f"  Total cost: ${total_cost_value:,.0f} | "
              f"Market value: ${total_market_value:,.0f} | "
              f"P&L: {_signed_dollars(total_pnl)} ({total_pnl_pct:+.1f}%)")
    if any_alert:
        log.info("\n  ⚠️  ACTION REQUIRED: Position management signals above. See Changes Since Last Run in report.")
    else:
        log.info("  ✅ All positions: thesis intact")
    log.info("=" * 70 + "\n")


class RunResult:
    """What one pipeline run produced — consumed by the CLI and by --watch."""

    def __init__(self, scores, fundamentals_map, tracking: bool, alerts=None,
                 report_path=None, fallback_note=None, exports=None):
        self.scores = scores
        self.fundamentals_map = fundamentals_map
        self.tracking = tracking
        self.alerts = alerts or []  # material changes vs. the previous live run
        self.report_path = report_path
        self.fallback_note = fallback_note
        self.exports = exports or []


def run_pipeline(args) -> RunResult:
    """Fetch → resolve → score → print → persist → report, for one set of CLI args."""
    live = not args.no_live  # True by default; --no-live disables yfinance

    log.info("=" * 60)
    log.info("  DoD Contract Intelligence Agent")
    log.info("=" * 60)
    fundamentals_mode = "yfinance (live)" if live else "mock (offline)"
    log.info(f"  Contracts: {args.source} | Fundamentals: {fundamentals_mode}")

    # ── Step 1: Load and enrich contracts ────────────────────────────────────
    log.info(f"\n[1/4] Loading contracts (source={args.source})...")
    contracts, data_source_fallback = load_and_enrich(source=args.source, days_back=args.days)
    log.info(f"      Loaded {len(contracts)} contracts.")
    if data_source_fallback:
        log.info(f"      ⚠️  {data_source_fallback}")

    # ── Step 2: Group by ticker ───────────────────────────────────────────────
    log.info("[2/4] Grouping contracts by company...")
    ticker_groups: dict[str, list] = defaultdict(list)
    private_contracts = []

    for c in contracts:
        if c.ticker:
            ticker_groups[c.ticker].append(c)
        else:
            private_contracts.append(c)

    log.info(f"      Public tickers: {len(ticker_groups)} | Private/unknown: {len(private_contracts)}")

    # ── Step 3: Score companies ───────────────────────────────────────────────
    log.info(f"[3/4] Scoring {len(ticker_groups)} companies...")
    scores: list[CompanyScore] = []
    names = {t: (cs[0].parent_company or t) for t, cs in ticker_groups.items()}
    fundamentals_map: dict[str, CompanyFundamentals] = _prefetch_fundamentals(names, live)

    for ticker, ticker_contracts in ticker_groups.items():
        # Use sector weighted by contract value, not count.
        # A company with one $200M energy contract and ten $5M logistics
        # contracts should be classified as Energy, not Logistics.
        sector_votes = defaultdict(float)
        for c in ticker_contracts:
            sector_votes[c.sector] += (c.contract_value or 0)
        dominant_sector = max(sector_votes, key=lambda k: sector_votes[k])

        # Apply ticker-level sector override for companies whose USAspending
        # contract descriptions systematically mislabel their primary sector
        # (e.g. BAH intelligence contracts → Space; RTX IDIQ with vague text → Unclear).
        if ticker.upper() in TICKER_SECTOR_OVERRIDES:
            try:
                dominant_sector = Sector(TICKER_SECTOR_OVERRIDES[ticker.upper()])
            except ValueError:
                # Keep the voted sector, but say so — a silent typo here quietly
                # changes the company's DCF growth and terminal assumptions.
                log.warning(f"  ⚠️  config.TICKER_SECTOR_OVERRIDES[{ticker.upper()!r}] = "
                      f"{TICKER_SECTOR_OVERRIDES[ticker.upper()]!r} is not a valid sector; "
                      f"using the keyword vote ({dominant_sector.value})")

        # Get fundamentals
        company_name = names[ticker]
        f = fundamentals_map[ticker]

        # EDGAR overlay — fetch 10-K and update fundamentals with primary-source data
        if args.edgar:
            try:
                from dod_agent.edgar import fetch_edgar_data, overlay_edgar_into_fundamentals
                edgar_line = f"  [EDGAR] Fetching 10-K for {ticker}..."
                edgar_result = fetch_edgar_data(ticker)
                overlay_edgar_into_fundamentals(f, edgar_result)
                conf = edgar_result.extraction_confidence
                gov = f"{edgar_result.us_government_revenue_pct:.0f}%" if edgar_result.us_government_revenue_pct else "n/a"
                dod = f"{edgar_result.dod_revenue_pct:.0f}%" if edgar_result.dod_revenue_pct else "n/a"
                backlog = f"{edgar_result.backlog_to_revenue:.1f}x" if edgar_result.backlog_to_revenue else "n/a"
                log.info(f"{edgar_line} conf={conf} | gov={gov} | dod={dod} | backlog={backlog}")
            except Exception as e:
                log.warning(f"{edgar_line} EDGAR failed: {e}")

        # XBRL overlay — structured EDGAR data: 3yr normalized FCF + backlog for capital-intensive sectors
        if args.xbrl:
            try:
                from dod_agent.edgar import fetch_xbrl_financials, overlay_xbrl_into_fundamentals
                from dod_agent.models import Sector as _Sector
                xbrl_line = f"  [XBRL] {ticker}..."
                xbrl = fetch_xbrl_financials(ticker)
                if xbrl:
                    # Only use XBRL backlog for capital-intensive sectors where
                    # RevenueRemainingPerformanceObligation ≈ management backlog.
                    # For IT services (BAH, LDOS, SAIC), RPO is much smaller than
                    # management-reported backlog (which includes unfunded orders).
                    _SERVICES_SECTORS = {
                        _Sector.AI_DATA_SOFTWARE, _Sector.CLOUD_IT_SERVICES, _Sector.CONSULTING_SERVICES
                    }
                    xbrl_for_overlay = dict(xbrl)
                    if dominant_sector in _SERVICES_SECTORS:
                        xbrl_for_overlay.pop("backlog_to_rev", None)  # keep FCF, drop backlog
                    overlay_xbrl_into_fundamentals(f, xbrl_for_overlay)
                    b2r = f"{xbrl.get('backlog_to_rev'):.2f}x" if xbrl.get('backlog_to_rev') is not None else "n/a"
                    fcf3 = f"{xbrl.get('fcf_margin_3yr'):.1f}%" if xbrl.get('fcf_margin_3yr') is not None else "n/a"
                    cagr = f"{xbrl.get('rev_cagr_3yr'):.1f}%" if xbrl.get('rev_cagr_3yr') is not None else "n/a"
                    svc_note = " (backlog suppressed for services)" if dominant_sector in _SERVICES_SECTORS else ""
                    raw_cagr = xbrl.get("rev_cagr_3yr")
                    cagr_note = " ⚠ spinoff/divestiture artifact — suppressed" if raw_cagr is not None and raw_cagr < -12 else ""
                    log.info(f"{xbrl_line} backlog={b2r} fcf3yr={fcf3} cagr3yr={cagr}{svc_note}{cagr_note}")
                else:
                    log.info(f"{xbrl_line} no data")
            except Exception as e:
                log.warning(f"{xbrl_line} XBRL failed: {e}")

        score = score_company(
            ticker=ticker,
            company_name=company_name,
            contracts=ticker_contracts,
            f=f,
            sector=dominant_sector,
            live=live,
        )
        scores.append(score)

    # ── Macro context ─────────────────────────────────────────────────────────
    log.info("[3b/4] Fetching macro context (10-yr yield)...")
    macro_ctx = get_macro_context(live=live)
    if macro_ctx.ten_year_yield is not None:
        delta_str = f"{macro_ctx.rate_delta_pp:+.2f}pp vs DCF baseline" if macro_ctx.rate_delta_pp is not None else ""
        log.info(f"       10-yr yield: {macro_ctx.ten_year_yield:.2f}% {delta_str}")
    elif macro_ctx.fetch_error:
        log.info(f"       10-yr yield: unavailable ({macro_ctx.fetch_error})")
    else:
        log.info("       10-yr yield: unavailable (offline mode)")

    # Sort by final score descending
    scores.sort(key=lambda s: s.final_score, reverse=True)
    all_scores = list(scores)  # unfiltered — what gets persisted for run-to-run tracking

    # Run-to-run tracking (score deltas, trends, SELL/REDUCE signals) only compares
    # live runs with live runs. A mock/offline run, or a "live" run that fell back
    # to demo contracts, would otherwise be diffed against real history — producing
    # bogus downgrades — and, if saved, would corrupt that history for the next run.
    tracking, tracking_note = _tracking_status(args, live, data_source_fallback)
    last_scores   = _load_last_scores() if tracking else {}
    score_history = _load_score_history() if tracking else {}

    # Signal Strength + position sizing for the whole universe, before display
    # filters — a --top 5 view shows the same sizes as the full report.
    annotate_scores(all_scores, fundamentals_map, score_history)

    # Apply filters
    if args.min_score > 0:
        scores = [s for s in scores if s.final_score >= args.min_score]
    if args.min_market_cap > 0:
        before = len(scores)
        def _above_cap_floor(s):
            f = fundamentals_map.get(s.ticker)
            if f is None or f.market_cap_millions is None:
                return True  # no data — pass through rather than silently drop
            return f.market_cap_millions >= args.min_market_cap
        scores = [s for s in scores if _above_cap_floor(s)]
        dropped = before - len(scores)
        if dropped:
            log.info(f'Market cap filter (>=${args.min_market_cap:.0f}M) dropped {dropped} company/companies.')
    if args.min_liquidity > 0:
        before = len(scores)
        def _above_liquidity_floor(s):
            f = fundamentals_map.get(s.ticker)
            if f is None or f.avg_daily_volume is None or f.current_price is None:
                return True  # no volume data — pass through
            dollar_vol_m = f.avg_daily_volume * f.current_price / 1_000_000
            return dollar_vol_m >= args.min_liquidity
        scores = [s for s in scores if _above_liquidity_floor(s)]
        dropped = before - len(scores)
        if dropped:
            log.info(f'Liquidity filter (>${args.min_liquidity:.0f}M/day) dropped {dropped} company/companies.')
    if args.specialist_only:
        scores = [s for s in scores
                  if s.specialist and s.specialist.status.value in ('In Tier', 'Near Tier')]
        log.info(f'Specialist filter applied — {len(scores)} companies remain.')

    if args.tickers:
        wanted = set(args.tickers)
        scores = [s for s in scores if s.ticker in wanted]
        missing = sorted(wanted - {s.ticker for s in all_scores})
        if missing:
            log.info(f"Note: no contracts in this run for {', '.join(missing)} — nothing to score for them.")

    if args.top:
        scores = scores[:args.top]

    # ── Step 4: Print summary ─────────────────────────────────────────────────
    log.info("\n[4/4] Results\n")
    _print_ranking(scores, fundamentals_map, last_scores, tracking)
    if not scores:
        log.info("  (no companies matched — loosen the filters, or check the contract source above)")

    # Material changes vs. the previous live run (computed before this run's
    # snapshot overwrites data/last_scores.json below).
    alerts = _check_material_changes(all_scores, last_scores, fundamentals_map) if tracking else []
    if alerts:
        log.info("\n" + "=" * 60)
        log.info("  MATERIAL CHANGES SINCE LAST RUN")
        log.info("=" * 60)
        for a in alerts:
            log.info(f"  {a}")
        log.info("=" * 60)

    if not tracking:
        log.info(f"\n(Chg column off — change tracking is disabled because {tracking_note}.)")

    # Portfolio review — data/portfolio.json is picked up automatically; --portfolio PATH
    # points at another file. Checked against the full universe, not the display filter.
    portfolio_path = Path(args.portfolio) if args.portfolio else _PORTFOLIO_PATH
    portfolio = _load_portfolio(portfolio_path, explicit=bool(args.portfolio))
    if portfolio:
        _fill_portfolio_prices(portfolio, fundamentals_map, live)
        _print_portfolio_review(portfolio, all_scores, fundamentals_map)

    # Save scores for next-run delta comparison. Persist the unfiltered universe so
    # a --top/--min-score run doesn't make every other name look "new" next time.
    signal_log = {}
    if tracking:
        _save_last_scores(all_scores, fundamentals_map, _enrichment_label(args))
        _update_score_history(all_scores, fundamentals_map)
        signal_log = _update_signal_log(all_scores, fundamentals_map)

    unmatched_value = sum(c.contract_value for c in private_contracts if c.contract_value)
    n_priv = len(private_contracts)
    log.info(f"\nPrivate/unmatched: {n_priv} contract{'s' if n_priv != 1 else ''} (${unmatched_value:,.0f}M unresolved)")

    # ── JSON / CSV exports ────────────────────────────────────────────────────
    stamp = datetime.now().strftime('%Y%m%d_%H%M')
    json_path = csv_path = output_path = None
    if args.json is not None:
        json_path = args.json or str(REPORTS_DIR / f"scores_{stamp}.json")
        run_meta = {
            "contracts_source": args.source,
            "fundamentals": "yfinance (live)" if live else "mock (offline)",
            "lookback": _fetch_meta().get("window_label"),
            "data_through": _fetch_meta().get("data_through"),
            "data_source_fallback": data_source_fallback,
            "change_tracking": tracking,
            "enrichment": {"xbrl": bool(args.xbrl), "edgar": bool(args.edgar)},
            "contracts_analyzed": len(contracts),
            "private_contracts": len(private_contracts),
            "ten_year_yield_pct": macro_ctx.ten_year_yield,
            "filters": {k: getattr(args, k) for k in
                        ("min_score", "top", "tickers", "specialist_only", "min_market_cap", "min_liquidity")},
        }
        write_json(json_path, scores, fundamentals_map, run_meta)
        log.info(f"\nJSON scores saved → {json_path}")
    if args.csv is not None:
        csv_path = args.csv or str(REPORTS_DIR / f"scores_{stamp}.csv")
        write_csv(csv_path, scores, fundamentals_map)
        log.info(f"CSV ranking saved → {csv_path}")

    # ── Markdown report ───────────────────────────────────────────────────────
    if not args.no_report:
        output_path = args.output or str(
            REPORTS_DIR / f"report_{datetime.now().strftime('%Y%m%d_%H%M')}.md"
        )
        run_date = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")
        report_content = generate_report(ReportInputs(
            ranked_scores=scores,
            private_contracts=private_contracts,
            all_contracts=contracts,
            run_date=run_date,
            live=live,
            fundamentals_map=fundamentals_map,
            last_scores=last_scores,
            score_history=score_history,
            macro_context=macro_ctx,
            portfolio=portfolio,
            portfolio_size=args.portfolio_size,
            brief=getattr(args, "brief", False),
            data_source_note=data_source_fallback,
            tracking_note=tracking_note,
            universe_scores=all_scores,
            deep_dives=args.deep_dives,
            enrichment=_enrichment_label(args),
            signal_log=signal_log,
            lookback_days=_fetch_meta().get("effective_days") if args.source == "usaspending" and not data_source_fallback else None,
            dod_obligations=_fetch_meta().get("obligations_by_ticker") if not data_source_fallback else None,
        ))
        save_report(report_content, output_path)
        log.info(f"\nReport → {output_path}")

    log.info("\nDone.\n")
    return RunResult(scores, fundamentals_map, tracking, alerts,
                     report_path=output_path if not args.no_report else None,
                     fallback_note=data_source_fallback,
                     exports=[p for p in (json_path, csv_path) if p])


def main(argv=None):
    return run_pipeline(parse_args(argv)).scores


def _send_alert_email(
    alerts: list,
    to_email: str,
    from_email: str = None,
    smtp_server: str = "smtp.gmail.com",
    smtp_port: int = 587,
) -> bool:
    """Send a material-change alert email via SMTP.

    Credentials: set DOD_AGENT_SMTP_PASSWORD in your environment.
    For Gmail: generate an App Password at myaccount.google.com/apppasswords
    and export DOD_AGENT_SMTP_PASSWORD=<16-char app password>.
    """
    import smtplib
    from email.mime.text import MIMEText

    password = os.environ.get("DOD_AGENT_SMTP_PASSWORD")
    if not password:
        print("  ⚠️  DOD_AGENT_SMTP_PASSWORD not set — email alert skipped")
        return False

    from_email = from_email or to_email
    run_date = datetime.now().strftime("%Y-%m-%d %H:%M")

    body = (
        f"DoD Contract Intelligence Agent — Material Changes Detected\n"
        f"{run_date}\n"
        f"{'─' * 60}\n\n"
        + "\n".join(alerts)
        + "\n\n"
        + "─" * 60
        + "\nThis is an automated alert from your DoD Contract Intelligence Agent.\n"
        + "Run `python main.py` to see the full report.\n"
    )

    msg = MIMEText(body)
    msg["Subject"] = f"[DoD Agent] Material Changes — {run_date}"
    msg["From"] = from_email
    msg["To"] = to_email

    try:
        with smtplib.SMTP(smtp_server, smtp_port) as server:
            server.ehlo()
            server.starttls()
            server.login(from_email, password)
            server.send_message(msg)
        print(f"  📧 Alert email sent → {to_email}")
        return True
    except Exception as e:
        print(f"  ⚠️  Email alert failed: {e}")
        return False


def _check_material_changes(scores: list, last_scores: dict, fundamentals_map: dict) -> list[str]:
    """Return a list of alert strings for conditions that warrant immediate attention."""
    _PA_PLUS = {"Strong Candidate", "Research Further", "Potentially Attractive"}
    alerts = []
    for s in scores:
        prev = last_scores.get(s.ticker)
        is_pa_plus_now = s.verdict.value in _PA_PLUS
        was_pa_plus    = prev and prev.get("verdict") in _PA_PLUS

        # Exit signals
        if was_pa_plus and s.verdict.value == "Ignore":
            alerts.append(f"🔴 SELL {s.ticker} — verdict collapsed PA+ → Ignore (score {prev['score']:.0f} → {s.final_score:.0f})")
        elif was_pa_plus and not is_pa_plus_now:
            alerts.append(f"🟠 REDUCE {s.ticker} — downgraded PA+ → {s.verdict.value} (score {prev['score']:.0f} → {s.final_score:.0f})")

        # Bear MoS sign flip on a PA+ name
        if is_pa_plus_now and prev and s.dcf and s.dcf.bear_mos is not None:
            old_bear = prev.get("bear_mos")
            if old_bear is not None and old_bear > 0 and s.dcf.bear_mos < 0:
                alerts.append(f"⚠️  REVIEW {s.ticker} — bear MoS flipped {old_bear:+.0f}% → {s.dcf.bear_mos:+.0f}%: downside protection lost")

        # Earnings imminent for PA+ names
        if is_pa_plus_now:
            f_w = fundamentals_map.get(s.ticker)
            if f_w and f_w.next_earnings_date:
                try:
                    days_out = (datetime.strptime(f_w.next_earnings_date, "%Y-%m-%d") - datetime.now()).days
                    # Once per earnings event — the snapshot remembers which date was announced,
                    # so a 24h --watch doesn't repeat (and re-email) the same alert every cycle.
                    already = prev and prev.get("next_earnings_date") == f_w.next_earnings_date \
                        and prev.get("earnings_alerted")
                    if 0 < days_out <= 7 and not already:
                        alerts.append(f"📅 EARNINGS {s.ticker} in {days_out} day(s) — position automatically halved until post-report")
                except Exception:
                    pass

        # New highest-conviction entry
        if is_pa_plus_now and not was_pa_plus and s.dcf and s.dcf.bear_mos is not None and s.dcf.bear_mos > 0:
            alerts.append(f"🟢 NEW BUY {s.ticker} — entered Highest Conviction tier (score {s.final_score:.0f}, bear MoS 🛡 {s.dcf.bear_mos:+.0f}%)")

    return alerts


def _run_watch_loop(args) -> None:
    """Continuous monitoring: re-run every watch_interval seconds, print only material alerts."""
    import time
    print(f"Watch mode active — polling every {args.watch_interval // 3600}h {(args.watch_interval % 3600) // 60}m. Ctrl-C to stop.\n")
    iteration = 0
    while True:
        iteration += 1
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        quiet = getattr(args, "quiet", False)
        print(f"[{now_str}] Run #{iteration}...", end="\n" if quiet else "", flush=True)
        try:
            # The pipeline computes alerts against the previous run's snapshot
            # before overwriting it (and only for tracked live runs).
            result = _run_quiet(args) if getattr(args, "quiet", False) else run_pipeline(args)
            scores = result.scores
            if scores:
                if not quiet:
                    print(f" {len(scores)} companies scored.")
                alerts_txt = [f"  {a}" for a in result.alerts]
                if alerts_txt:
                    # The pipeline already printed the alert block above.
                    print(f"  ⚠️  {len(alerts_txt)} material change(s) this run.")
                    if getattr(args, "alert_email", None):
                        _send_alert_email(
                            alerts_txt,
                            to_email=args.alert_email,
                            from_email=getattr(args, "smtp_from", None),
                            smtp_server=getattr(args, "smtp_server", "smtp.gmail.com"),
                        )
                elif not result.tracking:
                    print("  Change tracking off for this run (offline/demo data) — no comparison made.")
                else:
                    print("  No material changes.")
            else:
                print(" no scores returned.")
        except KeyboardInterrupt:
            print("\nWatch mode stopped.")
            return
        except Exception as e:
            print(f" ERROR: {e}")
        try:
            time.sleep(args.watch_interval)
        except KeyboardInterrupt:
            print("\nWatch mode stopped.")
            return


def _run_compare(paths) -> int:
    from dod_agent.export import compare_exports, load_export
    try:
        old, new = (load_export(p) for p in paths)
    except (OSError, ValueError) as e:
        print(f"Cannot compare: {e}")
        return 2
    print(compare_exports(old, new))
    return 0


def _run_quiet(args) -> RunResult:
    """Run the pipeline with progress hidden (warnings still show); print a compact summary."""
    logger = logging.getLogger("dod_agent")
    previous = logger.level
    logger.setLevel(logging.WARNING)
    try:
        result = run_pipeline(args)
    finally:
        logger.setLevel(previous)
    if result.fallback_note:
        print(f"⚠️  DATA SOURCE FALLBACK: {result.fallback_note}")
    actionable = [s for s in result.scores if s.position_size_pct > 0 or s.deployment_tier in ("wait", "unvalued")]
    deployed = sum(s.position_size_pct for s in result.scores)
    print(f"{len(result.scores)} companies scored · {deployed:.1f}% deployable")
    for s in actionable:
        size = f" {s.position_size_pct:.1f}%" if s.position_size_pct > 0 else ""
        print(f"  {s.ticker:<6} {s.final_score:5.1f}  {s.action}{size}")
    for a in result.alerts:
        print(f"  {a}")
    for path in [result.report_path, *result.exports]:
        if path:
            print(f"→ {path}")
    return result


def _run_audit_curated(tickers=None, threshold_pp: float = 10.0) -> int:
    """Curated overlay vs. latest 10-K disclosures. Network: SEC EDGAR (~2s per company)."""
    import json as _json

    from dod_agent.config import MOCK_FUNDAMENTALS_PATH
    from dod_agent.edgar import fetch_edgar_data, fetch_xbrl_financials
    curated = _json.loads(MOCK_FUNDAMENTALS_PATH.read_text())
    tickers = tickers or sorted(curated)
    flagged = 0
    print(f"Auditing {len(tickers)} curated entries against their latest 10-K (flag ≥ {threshold_pp:.0f}pp)…\n")
    print(f"{'Ticker':<7} {'Field':<15} {'Curated':>8} {'10-K':>8}  {'As of':<11} Source")
    print("-" * 110)
    for t in tickers:
        entry = curated.get(t, {})
        r = fetch_edgar_data(t)
        rev = entry.get("annual_revenue_millions")
        if r.total_backlog_millions:
            # Divide by the filing's own revenue (XBRL), not the curated figure, which can
            # be years old: CACI's curated $7.7B vs $9.6B filed turned 3.3x into a false 4.2x.
            try:
                filed_rev = fetch_xbrl_financials(t).get("latest_rev")
            except Exception:  # fall back to the curated revenue
                filed_rev = None
            rev = filed_rev / 1e6 if filed_rev else rev
        b2r = (round(r.total_backlog_millions / rev, 2) if r.total_backlog_millions and rev
               else r.backlog_to_revenue)
        gov_src = r.raw_snippets.get("gov_revenue_pct") or (
            "(derived: government $ ÷ total revenue $ — verify)" if r.us_government_revenue_pct else None)
        rows = [("gov revenue %", entry.get("government_revenue_pct"), r.us_government_revenue_pct, gov_src),
                ("DoD revenue %", entry.get("dod_revenue_pct"), r.dod_revenue_pct, r.raw_snippets.get("dod_revenue_pct")),
                ("backlog/revenue", entry.get("backlog_to_revenue"), b2r, r.raw_snippets.get("backlog"))]
        for field, cur, filed, snippet in rows:
            if filed is None:
                continue
            if field == "backlog/revenue":
                differs = cur is None or not cur or abs(filed / cur - 1) >= 0.25   # ±25% relative
            else:
                differs = cur is None or abs(filed - cur) >= threshold_pp
            mark = "⚠️ " if differs else "  "
            flagged += mark != "  "
            src = (snippet or "")[:70].replace("\n", " ")
            print(f"{mark}{t:<5} {field:<15} {('—' if cur is None else f'{cur:g}'):>8} {filed:>8g}  "
                  f"{entry.get('curated_as_of', '—'):<11} {src}")
    print(f"\n{flagged} discrepanc{'y' if flagged == 1 else 'ies'} flagged. Review each against the filing and "
          "update data/mock_fundamentals.json (and its curated_as_of) where the 10-K is right. Definitions can "
          "differ — e.g. a 10-K's government % may count only direct sales, not work through primes.")
    return 0


def _run_history(ticker: str) -> int:
    """Print saved score history and signal-log entries for one ticker."""
    history = _load_score_history().get(ticker, [])
    signals = _load_signal_log().get(ticker, [])
    if not history and not signals:
        print(f"No saved history for {ticker}. History accumulates from live runs "
              "(not --source mock / --no-live).")
        return 1
    print(f"{ticker} — score history ({len(history)} live run{'s' if len(history) != 1 else ''})")
    print(f"{'Date':<11} {'Score':>6} {'Price':>9} {'Bear MoS':>9}  {'Verdict':<27} Action")
    for h in history:
        price = f"${h['price']:.2f}" if h.get("price") else "—"
        bm = h.get("bear_mos")
        bear = "—" if bm is None else ("+0%" if abs(bm) < 0.5 else f"{bm:+.0f}%")
        print(f"{h.get('date', '?'):<11} {h.get('score', 0):>6.1f} {price:>9} {bear:>9}  "
              f"{h.get('verdict', '—'):<27} {h.get('action') or '—'}")
    if signals:
        print(f"\nAllocation signals ({len(signals)})")
        for e in signals:
            status = (f"closed {e['closed']} @ ${e['close_price']:.2f} ({e.get('close_reason') or ''})"
                      if e.get("closed") else "open")
            print(f"  opened {e['opened']} @ ${e['open_price']:.2f} — {e['action']} — {status}")
    return 0


def cli(argv=None) -> int:
    """Console entry point (`python main.py …` or the installed `dod-agent …`)."""
    cli_args = parse_args(argv)
    configure_logging()
    if cli_args.audit_curated:
        return _run_audit_curated(cli_args.tickers)
    if cli_args.history:
        return _run_history(cli_args.history)
    if cli_args.compare:
        return _run_compare(cli_args.compare)
    if cli_args.watch:
        _run_watch_loop(cli_args)
    elif cli_args.quiet:
        _run_quiet(cli_args)
    else:
        run_pipeline(cli_args)
    return 0


if __name__ == "__main__":
    sys.exit(cli())
