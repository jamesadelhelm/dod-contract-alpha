"""
Signal track record — the tool's own out-of-sample record.

The scoring weights have never been backtested. This module builds the evidence
going forward: every tracked (live) run logs when a company first receives an
allocation (BUY / Start N%) and when it loses it, with the price at each point,
in data/signal_log.json. The report then shows realized returns for closed
signals and mark-to-market returns for open ones.

Log format: {ticker: [{"opened", "open_price", "open_score", "action",
                       "closed", "close_price", "close_reason"}, ...]}
"""

from __future__ import annotations

import statistics
from datetime import date
from typing import Dict, List, Optional


def update_signal_log(log: Dict[str, list], scores, fundamentals_map: Dict, run_date: str) -> Dict[str, list]:
    """
    Open a signal for each newly allocated company and close open signals whose
    allocation went to zero. Companies absent from this run (no contracts in the
    window) keep their signal open — there's no price to close it at.
    """
    fmap = fundamentals_map or {}
    for s in scores:
        f = fmap.get(s.ticker)
        price = f.current_price if f and f.current_price else None
        entries = log.setdefault(s.ticker, [])
        open_sig = entries[-1] if entries and entries[-1].get("closed") is None else None
        allocated = (s.position_size_pct or 0) > 0
        if allocated and open_sig is None and price:
            entries.append({
                "opened": run_date, "open_price": round(price, 2), "open_score": round(s.final_score, 1),
                "action": s.action, "closed": None, "close_price": None, "close_reason": None,
            })
        elif not allocated and open_sig is not None and price:
            open_sig.update({"closed": run_date, "close_price": round(price, 2),
                             "close_reason": f"{s.action} ({s.verdict.value})"})
        if not entries:
            del log[s.ticker]
    return log


def _ret(entry: dict, current_price: Optional[float]) -> Optional[float]:
    end = entry["close_price"] if entry.get("closed") else current_price
    if not end or not entry.get("open_price"):
        return None
    return (end / entry["open_price"] - 1) * 100


def track_record_lines(log: Dict[str, list], fundamentals_map: Dict, today: Optional[date] = None) -> List[str]:
    """Markdown section summarizing every logged signal. Empty list when there are none."""
    if not log:
        return []
    today = today or date.today()
    fmap = fundamentals_map or {}
    rows = []
    for ticker, entries in log.items():
        f = fmap.get(ticker)
        cur = f.current_price if f and f.current_price else None
        for e in entries:
            r = _ret(e, cur)
            end_date = date.fromisoformat(e["closed"]) if e.get("closed") else today
            days = (end_date - date.fromisoformat(e["opened"])).days
            rows.append((ticker, e, r, days))
    if not rows:
        return []

    closed = [r for _, e, r, _ in rows if e.get("closed") and r is not None]
    opened = [r for _, e, r, _ in rows if not e.get("closed") and r is not None]

    def _summary(label, rets):
        if not rets:
            return f"- **{label}:** none yet"
        hit = sum(1 for x in rets if x > 0) / len(rets) * 100
        return (f"- **{label}:** {len(rets)} · mean {statistics.mean(rets):+.1f}% · "
                f"median {statistics.median(rets):+.1f}% · {hit:.0f}% positive")

    lines = [
        "### Signal Track Record (live runs)",
        "",
        "> Every company that received an allocation (BUY / Start N%) in a live run, with the price "
        "when the signal opened and when it closed (allocation went to 0). This is the tool's own "
        "out-of-sample record — the weights have never been backtested. Returns are price-only, not "
        "risk-adjusted, and should be compared with a defense benchmark (e.g. ITA) over the same dates. "
        "Small samples prove nothing either way.",
        "",
        _summary("Closed signals (realized)", closed),
        _summary("Open signals (marked to today's price)", opened),
        "",
        "| Ticker | Opened | Open Price | Action | Status | Days | Return |",
        "|--------|--------|-----------:|--------|--------|-----:|-------:|",
    ]
    for ticker, e, r, days in sorted(rows, key=lambda x: x[1]["opened"], reverse=True):
        status = f"closed {e['closed']} @ ${e['close_price']:.2f}" if e.get("closed") else "open"
        ret_str = f"{r:+.1f}%" if r is not None else "— (no price this run)"
        lines.append(f"| {ticker} | {e['opened']} | ${e['open_price']:.2f} | {e['action']} | {status} | {days} | {ret_str} |")
    lines.append("")
    return lines
