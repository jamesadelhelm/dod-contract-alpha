"""The one-page `--brief` report."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from dod_agent.models import CompanyScore, Contract, Verdict
from dod_agent.report.formatting import _shorten, fmt_pct, fmt_usd
from dod_agent.report.overview import _executive_summary_lines
from dod_agent.report.sizing import PA_PLUS, _is_pa_plus


def _generate_brief_report(
    ranked_scores: List[CompanyScore],
    all_contracts: List[Contract],
    run_date: str,
    fundamentals_map: Dict = None,
    macro_context = None,
    score_history: Dict = None,
    data_source_note: Optional[str] = None,
    live: bool = True,
) -> str:
    """
    Condensed executive summary — 1-page PM-ready format.
    Includes: provenance, situation summary, actionable-names table, one-line thesis
    + top risks for each PA+ name. Omits DCF detail, Sections 3–11, contract tables.
    """
    run_date = run_date or datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")
    n_scored = len(ranked_scores)
    lines = [
        "# DoD Contract Intelligence — Executive Summary",
        f"*{run_date} · {len(all_contracts)} contracts · {n_scored} public companies scored · "
        f"fundamentals: {'live (yfinance)' if live else 'offline mock data'}*",
        "",
    ]
    if data_source_note:
        lines += [f"> 🔶 **DATA SOURCE FALLBACK:** {data_source_note}", ""]

    # Macro context (compact)
    if macro_context and macro_context.ten_year_yield is not None and macro_context.rate_delta_pp is not None:
        rf = macro_context.ten_year_yield
        delta = macro_context.rate_delta_pp
        impact = macro_context.iv_impact_pct or 0.0
        lines += [
            f"> **Rates:** 10-yr {rf:.2f}% ({delta:+.2f}pp vs {macro_context.dcf_baseline_rf:.2f}% DCF baseline) — "
            f"intrinsic values are ~{abs(impact):.1f}% {'lower' if delta > 0 else 'higher'} at today's rates.",
            "",
        ]

    lines += ["## Situation", ""]
    for part in _executive_summary_lines(ranked_scores, macro_context):
        if not part.startswith("⚡") and not part.startswith("✅ **Rate"):  # rates already shown above
            lines += [f"- {part.strip()}"]
    lines.append("")

    # Names worth a PM's attention: PA+, expensive-quality and Watchlist.
    shown_verdicts = PA_PLUS | {Verdict.HIGH_QUALITY_BUT_EXPENSIVE, Verdict.WATCHLIST}
    shown = [s for s in ranked_scores if s.verdict in shown_verdicts]
    rest = [s for s in ranked_scores if s.verdict not in shown_verdicts]
    lines += [
        "## Actionable Names",
        "",
        "| Ticker | Score | Price | Base MoS | Bear MoS | Signal | Action |",
        "|--------|------:|------:|---------:|---------:|:------:|--------|",
    ]
    for s in shown:
        f_ctx = (fundamentals_map or {}).get(s.ticker)
        price_str = f"{fmt_usd(f_ctx.current_price)}" if f_ctx and f_ctx.current_price else "—"
        d = s.dcf
        base_str = f"{fmt_pct(d.margin_of_safety_base)}" if d and d.margin_of_safety_base is not None else "—"
        if d and d.bear_mos is not None:
            bear_str = f"🛡️ {fmt_pct(d.bear_mos)}" if s.deployment_tier == "tier1" else f"{fmt_pct(d.bear_mos)}"
        else:
            bear_str = "—"
        action = f"**{s.action}**" if s.action == "BUY" else s.action
        if s.position_size_pct > 0:
            action += f" ({s.position_size_pct:.1f}%)"
        lines.append(
            f"| {s.ticker} | {s.final_score:.1f} | {price_str} | {base_str} | {bear_str} "
            f"| {s.signal_strength}/10 | {action} |"
        )
    if not shown:
        lines.append("| — | | | | | | No PA+, expensive-quality or Watchlist names this run |")
    lines.append("")
    lines += [
        "*Base/Bear MoS = DCF margin of safety in the base/bear case · 🛡️ = protected even in the bear "
        "case · Signal = 0–10 conviction · sizes are % of an equity portfolio.*",
        "",
    ]
    if rest:
        lines += [f"*Not shown — Low Conviction / Ignore ({len(rest)}): {', '.join(s.ticker for s in rest)}.*", ""]

    # One-line thesis per PA+ name
    pa_plus = [s for s in ranked_scores if _is_pa_plus(s)]
    if pa_plus:
        lines += ["## Investment Thesis (PA+ names)", ""]
        for s in pa_plus:
            f_ctx = (fundamentals_map or {}).get(s.ticker)
            parts = []
            if f_ctx and f_ctx.current_price and s.dcf and s.dcf.base_iv:
                parts.append(f"{fmt_usd(f_ctx.current_price)} → base IV {fmt_usd(s.dcf.base_iv)} "
                             f"({fmt_pct(s.dcf.margin_of_safety_base)})")
            if f_ctx:
                moat = (getattr(f_ctx, "moat_rating", None) or "").strip()
                dod = f_ctx.dod_revenue_pct
                bl = f_ctx.backlog_to_revenue
                if moat and moat != "None" and dod:
                    bl_str = f", {bl:.1f}× backlog" if bl else ""
                    parts.append(f"{moat} moat, {dod:.0f}% DoD{bl_str}")
            if s.dcf and s.dcf.bear_mos is not None:
                bm = s.dcf.bear_mos
                parts.append(f"🛡️ bear {fmt_pct(bm)}" if bm >= 0 else f"bear {fmt_pct(bm)}")
            parts.append(f"→ **{s.action}**" + (f" {s.position_size_pct:.1f}%" if s.position_size_pct > 0 else ""))
            lines.append(f"**{s.ticker}** ({s.company_name}): {' | '.join(parts)}")
            for flag in (s.red_flags or [])[:2]:
                lines.append(f"  - ⚠️ *{_shorten(flag)}*")
            lines.append("")

    lines += [
        "---",
        "*Full report (DCF detail, red flags, deep dives, contract tables): run without `--brief`.*",
        "*Not investment advice. Verify all figures against source filings before acting.*",
    ]
    return "\n".join(lines)
