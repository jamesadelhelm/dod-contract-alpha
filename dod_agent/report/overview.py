"""Report opening: header, macro context, executive summary, changes since last run, portfolio review."""

from __future__ import annotations

from typing import Dict, List, Optional

from dod_agent.config import SCORE_WEIGHTS, VERDICT_THRESHOLDS
from dod_agent.models import CompanyScore, Contract, MacroContext, Verdict
from dod_agent.report.formatting import fmt_pct, fmt_usd
from dod_agent.report.signals import _score_trend, assess_position
from dod_agent.report.sizing import _is_pa_plus, _iv_at


def _generate_changes_section(ranked_scores, last_scores, fundamentals_map, score_history=None,
                              enrichment: str = "none") -> List[str]:
    """Generate 'Changes Since Last Run' markdown lines from persisted last_scores.json."""
    if not last_scores:
        return ["*No prior run data — this is the first recorded run.*", ""]

    run_dates = [v.get("date") for v in last_scores.values() if v.get("date")]
    last_date = max(run_dates) if run_dates else "unknown"

    current_tickers = {s.ticker for s in ranked_scores}
    last_tickers = set(last_scores.keys())

    changes = []
    new_entries = []
    _COMP_LABELS = {"bq": "Buffett", "gv": "Graham", "ds": "DoD",
                    "mq": "Mgmt", "cc": "Catalyst", "bs": "BalSheet"}
    _COMP_WEIGHTS = {
        "bq": SCORE_WEIGHTS["buffett_quality"], "gv": SCORE_WEIGHTS["graham_value"],
        "ds": SCORE_WEIGHTS["dod_stability"], "mq": SCORE_WEIGHTS["management"],
        "cc": SCORE_WEIGHTS["contract_catalyst"], "bs": SCORE_WEIGHTS["balance_sheet"],
    }

    for s in ranked_scores:
        prev = last_scores.get(s.ticker)
        if prev is None:
            new_entries.append(s.ticker)
            continue
        score_delta = s.final_score - prev["score"]
        verdict_changed = s.verdict.value != prev.get("verdict")
        old_bear = prev.get("bear_mos")
        new_bear = s.dcf.bear_mos if s.dcf else None
        bear_flipped = (
            old_bear is not None and new_bear is not None
            and (old_bear > 0) != (new_bear > 0)
        )

        # Component attribution: compare stored component scores to current values
        attribution = None
        prev_comps = prev.get("components")
        if abs(score_delta) >= 3.0 and prev_comps:
            curr_comps = {
                "bq": s.buffett_quality.raw,
                "gv": s.graham_value.raw,
                "ds": s.dod_stability.raw,
                "mq": s.management.raw,
                "cc": s.contract_catalyst.raw,
                "bs": s.balance_sheet.raw,
            }
            deltas = []
            for k in _COMP_LABELS:
                old_c = prev_comps.get(k)
                new_c = curr_comps.get(k)
                if old_c is not None and new_c is not None:
                    weighted_delta = (new_c - old_c) * _COMP_WEIGHTS[k]
                    if abs(weighted_delta) >= 0.3:
                        deltas.append((k, weighted_delta))
            deltas.sort(key=lambda x: x[1])  # most negative first
            if deltas:
                top = deltas[:2] if score_delta < 0 else deltas[-2:]
                parts = []
                for k, wd in top:
                    direction = "↓" if wd < 0 else "↑"
                    parts.append(f"{_COMP_LABELS[k]} {direction}{abs(wd):.1f}pt")
                attribution = ", ".join(parts)

        if abs(score_delta) >= 0.5 or verdict_changed or bear_flipped:
            changes.append({
                "ticker": s.ticker,
                "score_delta": score_delta,
                "old_score": prev["score"],
                "new_score": s.final_score,
                "old_verdict": prev.get("verdict", "—"),
                "new_verdict": s.verdict.value,
                "verdict_changed": verdict_changed,
                "old_bear": old_bear,
                "new_bear": new_bear,
                "bear_flipped": bear_flipped,
                "attribution": attribution,
            })
    removed = [t for t in last_tickers if t not in current_tickers]

    if not changes and not new_entries and not removed:
        return [f"*No significant changes since {last_date}.*", ""]

    lines = [f"*Compared to run on {last_date}*", ""]
    prior = {v.get("enrichment", "none") for v in last_scores.values()}
    if prior and prior != {enrichment}:
        lines += [
            f"> ⚠️ The previous run used different SEC enrichment ({', '.join(sorted(prior))} vs. "
            f"{enrichment} now — `--xbrl` / `--edgar`), so part of each change below reflects data "
            "sources, not the company. Use the same flags run to run for clean comparisons.",
            "",
        ]

    if changes:
        changes.sort(key=lambda x: abs(x["score_delta"]), reverse=True)
        lines += [
            "| Ticker | Score Δ | Trend | Old → New Score | Verdict Change | Bear MoS Change |",
            "|--------|--------:|:-----:|----------------:|----------------|-----------------|",
        ]
        for ch in changes:
            delta_str = f"{ch['score_delta']:+.1f}" if abs(ch['score_delta']) >= 0.1 else "="
            trend = _score_trend(ch["ticker"], ch["new_score"], score_history)
            verdict_str = (
                f"{ch['old_verdict']} → **{ch['new_verdict']}**"
                if ch["verdict_changed"] else ch["new_verdict"]
            )
            if ch["bear_flipped"]:
                gained = ch["new_bear"] > 0
                bear_str = (f"**{ch['old_bear']:+.0f}% → {ch['new_bear']:+.0f}%** "
                            + ("🛡️ shield gained" if gained else "⚠️ shield lost"))
            elif ch["old_bear"] is not None and ch["new_bear"] is not None:
                bd = ch["new_bear"] - ch["old_bear"]
                bear_str = (
                    f"{ch['new_bear']:+.0f}% ({bd:+.0f})" if abs(bd) >= 1
                    else f"{ch['new_bear']:+.0f}%"
                )
            else:
                bear_str = "—"
            lines.append(
                f"| {ch['ticker']} | {delta_str} | {trend.strip() or '—'} | "
                f"{ch['old_score']:.1f} → {ch['new_score']:.1f} | "
                f"{verdict_str} | {bear_str} |"
            )
            # Inline attribution note for large moves
            if ch.get("attribution") and abs(ch["score_delta"]) >= 3.0:
                direction = "drivers" if ch["score_delta"] > 0 else "drags"
                lines.append(f"  *Score change {direction}: {ch['attribution']}*")
        lines.append("")

    if new_entries:
        lines.append(f"**New in this run:** {', '.join(new_entries)}")
        lines.append("")
    if removed:
        # History only ever holds full live runs, so a drop-off means those companies
        # had no qualifying awards in this run's contract window.
        lines.append(
            f"**No longer appearing ({len(removed)}):** {', '.join(sorted(removed))} — no qualifying "
            "awards in this run's contract window (a different --days window changes the universe)."
        )
        lines.append("")

    # ── Exit / position management signals ───────────────────────────────────
    # These fire when a previously PA+ name has deteriorated. Real capital
    # requires knowing when to exit — not just when to enter.
    _PA_PLUS_VERDICTS = {
        "Strong Candidate", "Research Further", "Potentially Attractive"
    }
    _WATCHLIST_OR_BELOW = {"Watchlist", "High Quality But Expensive", "Low Conviction", "Ignore"}
    exit_signals = []
    for ch in changes:
        was_pa_plus = ch["old_verdict"] in _PA_PLUS_VERDICTS
        now_ignore  = ch["new_verdict"] == "Ignore"
        now_below   = ch["new_verdict"] in _WATCHLIST_OR_BELOW
        bear_turned_negative = (
            ch["bear_flipped"] and ch["old_bear"] is not None and ch["old_bear"] > 0
            and ch["new_bear"] is not None and ch["new_bear"] < 0
        )
        if was_pa_plus and now_ignore:
            exit_signals.append(
                f"🔴 **SELL {ch['ticker']}** — was PA+ ({ch['old_verdict']}), "
                f"now Ignore (score {ch['old_score']:.0f} → {ch['new_score']:.0f}). "
                "Thesis has broken down. Exit position."
            )
        elif was_pa_plus and now_below:
            exit_signals.append(
                f"🟠 **REDUCE {ch['ticker']}** — downgraded from PA+ ({ch['old_verdict']}) "
                f"to {ch['new_verdict']} (score {ch['old_score']:.0f} → {ch['new_score']:.0f}). "
                "Trim position to half; re-evaluate next run."
            )
        elif bear_turned_negative and ch["old_verdict"] in _PA_PLUS_VERDICTS:
            exit_signals.append(
                f"⚠️ **REVIEW {ch['ticker']}** — bear MoS flipped negative "
                f"({ch['old_bear']:+.0f}% → {ch['new_bear']:+.0f}%). Downside protection lost; "
                "reduce to Research Priority sizing (75%) until bear case recovers."
            )

    if exit_signals:
        lines += [
            "**Position Management Signals:**",
            "",
        ]
        for sig in exit_signals:
            lines.append(f"> {sig}")
        lines.append("")

    return lines


def _calibrate_macro_impact(macro: Optional[MacroContext], ranked_scores: List[CompanyScore]) -> None:
    """
    Replace MacroContext.iv_impact_pct (a one-size rule of thumb set at fetch time)
    with the median exact IV change across this run's companies, re-running each
    DCF at the live rate delta. Keeps the summary number consistent with the
    per-company rate-adjusted IVs shown in the report.
    """
    if macro is None or macro.rate_delta_pp is None:
        return
    import statistics
    impacts = []
    for s in ranked_scores:
        if s.dcf and s.dcf.base_iv and s.dcf.base_iv > 0:
            adj = _iv_at(s, wacc_delta=macro.rate_delta_pp)
            if adj is not None:
                impacts.append((adj / s.dcf.base_iv - 1) * 100)
    if impacts:
        macro.iv_impact_pct = round(statistics.median(impacts), 1)


def _generate_macro_context_section(
    macro: Optional[MacroContext],
    ranked_scores: List[CompanyScore],
    fundamentals_map: Dict,
) -> List[str]:
    """
    Render a Macro Context box showing the current interest rate environment
    and its impact on all DCF intrinsic values shown in this report.

    The DCF uses base WACC = 9%, which implies Rf ≈ 4.5% (beta~1, ERP~4.5%).
    When the 10-yr yield deviates from that baseline, each PA+ name's DCF is
    re-run with its discount rate shifted by the same amount (dcf.revalue).
    """
    lines = ["## Macro Context", ""]

    if macro is None or (macro.ten_year_yield is None and macro.fetch_error):
        err = getattr(macro, "fetch_error", "unavailable")
        lines += [
            f"> ⚠️ Rate data unavailable ({err}). "
            "DCF intrinsic values assume Rf = 4.5% (9% base WACC). "
            "Verify current 10-yr Treasury yield before deploying capital.",
            "",
        ]
    else:
        yield_str = f"{macro.ten_year_yield:.2f}%" if macro.ten_year_yield is not None else "—"
        tbill_str = f"{macro.three_month_yield:.2f}%" if macro.three_month_yield is not None else "—"
        delta_str = f"{macro.rate_delta_pp:+.2f}pp" if macro.rate_delta_pp is not None else "—"

        # Yield curve inversion signal
        curve_note = ""
        if macro.ten_year_yield is not None and macro.three_month_yield is not None:
            spread = macro.ten_year_yield - macro.three_month_yield
            if spread < -0.5:
                curve_note = f" ⚠️ Inverted yield curve (spread {spread:+.2f}pp) — historically precedes recession within 12–18 months."
            elif spread < 0:
                curve_note = f" Flat/slightly inverted (spread {spread:+.2f}pp)."
            else:
                curve_note = f" Normal curve (spread +{spread:.2f}pp)."

        lines += [
            "| Indicator | Live | DCF Baseline | Δ |",
            "|-----------|-----:|-------------:|--:|",
            f"| 10-yr Treasury Yield (Rf proxy) | **{yield_str}** | {macro.dcf_baseline_rf:.2f}% | {delta_str} |",
            f"| 3-mo T-Bill | {tbill_str} | — | — |",
            f"| DoD Budget FY2026 | ${macro.defense_budget_bn:.0f}B | — | +{macro.defense_budget_growth_pct:.1f}% YoY |",
            "",
        ]

        if macro.ten_year_yield is not None and macro.rate_delta_pp is not None:
            impact = macro.iv_impact_pct or 0.0
            if abs(impact) < 1.0:
                impact_msg = (
                    f"10-yr yield ({macro.ten_year_yield:.2f}%) is close to the DCF baseline "
                    f"({macro.dcf_baseline_rf:.2f}%) — rate-adjusted IVs are within ~1% of those shown. "
                    "No material adjustment needed."
                )
            elif impact > 0:
                impact_msg = (
                    f"10-yr yield ({macro.ten_year_yield:.2f}%) is **{macro.rate_delta_pp:.2f}pp below DCF baseline**. "
                    f"Lower rates → DCF intrinsic values are approximately **{impact:.1f}% higher** than they'd be "
                    f"at the baseline Rf. Favorable for IV but watch for rate normalization risk."
                )
            else:
                impact_msg = (
                    f"10-yr yield ({macro.ten_year_yield:.2f}%) is **{macro.rate_delta_pp:+.2f}pp above DCF baseline ({macro.dcf_baseline_rf:.2f}%)**. "
                    f"Higher rates → DCF intrinsic values are approximately **{abs(impact):.1f}% lower** than shown. "
                    f"Apply a mental haircut to IVs below."
                )

            lines.append(f"> 📊 **Rate environment:** {impact_msg}{curve_note}")
            lines.append("")

            # Show rate-adjusted IVs for each PA+ name
            pa_plus = [
                s for s in ranked_scores
                if s.verdict in (Verdict.STRONG_CANDIDATE, Verdict.POTENTIALLY_ATTRACTIVE, Verdict.RESEARCH_FURTHER)
                and s.dcf and s.dcf.base_iv is not None and s.dcf.base_iv > 0
            ]
            if pa_plus and abs(impact) >= 1.0:
                lines.append(
                    f"> **Rate-adjusted intrinsic values** (each DCF re-run with the discount rate "
                    f"{macro.rate_delta_pp:+.2f}pp; median impact {impact:+.1f}%):"
                )
                for s in pa_plus:
                    adj_base = _iv_at(s, wacc_delta=macro.rate_delta_pp) or s.dcf.base_iv * (1 + impact / 100)
                    adj_bear = _iv_at(s, "bear", wacc_delta=macro.rate_delta_pp) if s.dcf.bear_iv else None
                    f_m = (fundamentals_map or {}).get(s.ticker)
                    cur = f_m.current_price if f_m and f_m.current_price else None
                    cur_str = f" vs {fmt_usd(cur)} now" if cur else ""
                    bear_adj_str = f" | bear IV → {fmt_usd(adj_bear)}" if adj_bear else ""
                    lines.append(
                        f">   - **{s.ticker}**: base IV {fmt_usd(s.dcf.base_iv)} → **{fmt_usd(adj_base)}**{bear_adj_str}{cur_str}"
                    )
                lines.append("")
        else:
            lines += [
                "> Rate data unavailable. DCF intrinsic values assume Rf = 4.5% (9% base WACC).",
                "",
            ]

    # Defense budget note (always shown)
    lines += [
        "> 🏛️ **Defense budget:** FY2026 DoD topline $895B (+3.3% vs FY2025). "
        "Topline growth supports the bear-case revenue assumptions for defense primes. "
        "DOGE-driven efficiency initiatives remain a headwind for IT services and consulting revenue.",
        "",
    ]

    return lines


def _generate_portfolio_section(
    portfolio: dict,
    ranked_scores: List[CompanyScore],
    fundamentals_map: Dict,
) -> List[str]:
    """
    Generate a Portfolio Review section for the markdown report.
    Reads held positions from data/portfolio.json and compares against current scores.
    """
    if not portfolio:
        return []

    score_map = {s.ticker: s for s in ranked_scores}

    lines = [
        "## Portfolio Review",
        "",
        "> *Held positions (your portfolio file) compared against current scores.*",
        "> *Thesis-intact check: ✅ = verdict unchanged; ⚠️ = watch; 🟠 = REDUCE; 🔴 = SELL.*",
        "",
        "| Ticker | Shares | Cost | Now | P&L $ | P&L % | Score | Bear MoS | Thesis Status |",
        "|--------|-------:|-----:|----:|------:|------:|------:|---------:|---------------|",
    ]

    alerts = []
    total_cost = 0.0
    total_mkt  = 0.0

    for ticker, pos in portfolio.items():
        cost   = pos.get("cost_basis", 0.0)
        shares = pos.get("shares", 0)

        s = score_map.get(ticker)
        f = (fundamentals_map or {}).get(ticker)
        cur_price = f.current_price if f and f.current_price else None

        price_str = f"${cur_price:.2f}" if cur_price else "—"
        cost_str  = f"${cost:.2f}"

        if cur_price and shares:
            mkt  = cur_price * shares
            cv   = cost * shares
            pnl  = mkt - cv
            pnlp = (cur_price - cost) / cost * 100 if cost else 0
            total_cost += cv
            total_mkt  += mkt
            pnl_str  = f"{'-' if pnl < 0 else '+'}${abs(pnl):,.0f}"
            pnlp_str = f"{pnlp:+.1f}%"
        else:
            pnl_str = pnlp_str = "—"

        status, alert = assess_position(pos, s)
        if alert:
            alerts.append(f"{status.split(' ', 1)[0]} **{ticker}** — {alert}")
        if s:
            cur_bear = s.dcf.bear_mos if s.dcf else None
            scr_str  = f"{s.final_score:.1f}"
            bear_str = (
                f"🛡️ +{cur_bear:.0f}%" if cur_bear and cur_bear > 0
                else (f"{cur_bear:.0f}%" if cur_bear is not None else "—")
            )
        else:
            scr_str = bear_str = "—"

        lines.append(
            f"| **{ticker}** | {shares} | {cost_str} | {price_str} | {pnl_str} | {pnlp_str} | {scr_str} | {bear_str} | {status} |"
        )

    lines.append("")

    if total_cost > 0:
        total_pnl  = total_mkt - total_cost
        total_pnlp = total_pnl / total_cost * 100
        lines.append(
            f"**Portfolio totals:** Cost ${total_cost:,.0f} | "
            f"Market value ${total_mkt:,.0f} | "
            f"P&L {'-' if total_pnl < 0 else '+'}${abs(total_pnl):,.0f} ({total_pnlp:+.1f}%)"
        )
        lines.append("")

    if alerts:
        lines += ["**⚠️ Action required:**", ""]
        for a in alerts:
            lines.append(f"> {a}")
        lines.append("")
    else:
        lines.append("✅ **All positions: thesis intact** — no action required this run.")
        lines.append("")

    lines += [
        "> To update positions, edit `data/portfolio.json`. "
        "See `data/portfolio_template.json` for format.",
        "",
        "---", "",
    ]
    return lines


def _provenance_line(ranked_scores, fundamentals_map, live: bool) -> str:
    """One-line summary of where each company's fundamentals came from."""
    fmap = fundamentals_map or {}
    counts = {"curated": 0, "live": 0, "none": 0}
    for s in ranked_scores:
        f = fmap.get(s.ticker)
        src = (getattr(f, "data_source", "") or "") if f else ""
        if src in ("yfinance+overlay", "mock"):
            counts["curated"] += 1
        elif src == "yfinance":
            counts["live"] += 1
        else:
            counts["none"] += 1
    if not ranked_scores:
        return ""
    if live:
        parts = [f"{counts['curated']} live + curated overlay", f"{counts['live']} live only (no DoD %/backlog/moat curation)"]
    else:
        parts = [f"{counts['curated']} curated offline data"]
    parts.append(f"{counts['none']} no fundamentals")
    note = " — treat live-only and no-data scores as directional." if counts["live"] or counts["none"] else ""
    return f"**Fundamentals coverage:** {' · '.join(parts)}{note}"


def _executive_summary_lines(ranked_scores: List[CompanyScore], macro_context: Optional[MacroContext]) -> List[str]:
    """Situation-summary bullets shared by the full report and --brief."""
    # Pre-compute tiers for executive summary (from apply_allocations above)
    _pa_plus    = [s for s in ranked_scores if _is_pa_plus(s)]
    _tier1_ex   = [s for s in _pa_plus if s.deployment_tier == "tier1"]
    _tier2_ex   = [s for s in _pa_plus if s.deployment_tier == "tier2"]
    _blocked_ex = [s for s in _pa_plus if s.deployment_tier == "wait"]
    _unvalued_ex = [s for s in _pa_plus if s.deployment_tier == "unvalued"]

    _total_pct_ex = sum(s.position_size_pct for s in ranked_scores)
    _cash_pct_ex  = 100.0 - _total_pct_ex

    # ── Build enhanced executive summary ─────────────────────────────────────
    exec_lines = []

    # Macro environment note
    if macro_context and macro_context.ten_year_yield is not None and macro_context.rate_delta_pp is not None:
        delta  = macro_context.rate_delta_pp
        impact = macro_context.iv_impact_pct or 0.0
        base_rf = macro_context.dcf_baseline_rf
        if abs(delta) > 0.5:
            direction = "above" if delta > 0 else "below"
            consequence = (
                f"intrinsic values are ~{abs(impact):.0f}% lower at today's rates than stated."
                if delta > 0 else
                f"stated intrinsic values are conservative — ~{abs(impact):.0f}% higher at today's rates."
            )
            exec_lines.append(
                f"⚡ **Rate environment:** 10-yr yield {macro_context.ten_year_yield:.2f}% "
                f"is {abs(delta):.2f}pp {direction} the DCF baseline ({base_rf:.2f}%) — {consequence}"
            )
        else:
            exec_lines.append(
                f"✅ **Rate environment:** 10-yr yield {macro_context.ten_year_yield:.2f}% "
                f"≈ DCF baseline ({delta:+.2f}pp) — intrinsic values are valid as stated."
            )

    # PA+ landscape
    if _tier1_ex:
        shield_names = ", ".join(
            f"**{s.ticker}** ({fmt_pct(s.dcf.bear_mos)} bear MoS)" for s in _tier1_ex
        )
        top = _tier1_ex[0]
        exec_lines.append(
            f"🛡️ **Highest conviction ({len(_tier1_ex)} name{'s' if len(_tier1_ex)>1 else ''}):** "
            f"{shield_names} — downside protection confirmed at current prices."
        )
        if top.dcf and top.dcf.implied_growth_rate is not None and top.dcf.base_growth is not None:
            pessimism_pp = top.dcf.implied_growth_rate - top.dcf.base_growth
            if pessimism_pp < -2:
                exec_lines.append(
                    f"  Market pricing in {top.dcf.implied_growth_rate:.0f}%/yr for **{top.ticker}** "
                    f"vs. our base case of {top.dcf.base_growth:.0f}%/yr — "
                    f"{abs(pessimism_pp):.0f}pp pessimism premium embedded in the price."
                )

    if _tier2_ex:
        def _t2_desc(s):
            d = s.dcf
            if d and d.margin_of_safety_base is not None and d.bear_mos is not None:
                return (f"**{s.ticker}** (score {s.final_score:.0f}, base "
                        f"{fmt_pct(d.margin_of_safety_base)}, bear {fmt_pct(d.bear_mos)})")
            return f"**{s.ticker}** (score {s.final_score:.0f})"
        exec_lines.append(
            f"🟡 **Starter positions ({len(_tier2_ex)} name{'s' if len(_tier2_ex)>1 else ''}):** "
            f"{', '.join(_t2_desc(s) for s in _tier2_ex)} — good quality, size to bear-case risk."
        )

    if _blocked_ex:
        def _blocked_desc(s):
            mos = s.dcf.margin_of_safety_base if s.dcf else None
            return f"**{s.ticker}** ({fmt_pct(mos)} vs base IV)" if mos is not None else f"**{s.ticker}**"
        verbs = ("scores", "trades") if len(_blocked_ex) == 1 else ("score", "trade")
        exec_lines.append(
            f"⏳ **Quality above price:** {', '.join(_blocked_desc(s) for s in _blocked_ex)} {verbs[0]} PA+ "
            f"but {verbs[1]} at or above base-case intrinsic value — no allocation until the price offers a margin "
            "of safety."
        )

    if _unvalued_ex:
        exec_lines.append(
            f"🔍 **PA+ but not valued:** {', '.join(f'**{s.ticker}**' for s in _unvalued_ex)} — the DCF lacks "
            "inputs (usually the FCF margin), so no margin of safety exists to size against. Fill the curated "
            "overlay or run with `--xbrl`, then re-run."
        )

    if not _pa_plus:
        exec_lines.append("**No Potentially Attractive names in this batch — hold cash and wait.**")

    # Near-threshold watchlist note
    _pa_floor = VERDICT_THRESHOLDS["potentially_attractive"]
    _near_wl = [s for s in ranked_scores if s.verdict == Verdict.WATCHLIST and s.final_score >= _pa_floor - 5]
    if _near_wl:
        near_str = ", ".join(f"**{s.ticker}** ({s.final_score:.0f})" for s in _near_wl)
        exec_lines.append(
            f"🔵 **Near-threshold Watchlist:** {near_str} — within 5 pts of PA+; "
            "monitor for contract wins or multiple compression."
        )

    # Deployable capital summary
    exec_lines.append(
        f"📊 **Deployable: {_total_pct_ex:.1f}% of portfolio** | "
        f"**Cash held: {_cash_pct_ex:.1f}%** — "
        + ("High cash is correct discipline with limited conviction names."
           if _cash_pct_ex > 80 else
           "Diversified deployment across conviction names." if _cash_pct_ex < 50 else
           "Moderate deployment; reserve cash for watchlist upgrades.")
    )

    return exec_lines


def _generate_header_section(
    ranked_scores: List[CompanyScore],
    private_contracts: List[Contract],
    all_contracts: List[Contract],
    run_date: str,
    live: bool,
    fundamentals_map: Dict,
    data_source_note: Optional[str],
) -> List[str]:
    """Title block: run stats, disclaimer, fallback banner, provenance."""
    lines = []
    unmatched_value = sum(c.contract_value for c in private_contracts if c.contract_value)
    unmatched_str = f"${unmatched_value:.0f}M" if unmatched_value else "$0M"

    lines += [
        "# DoD Contract Intelligence Report",
        "",
        f"> **Generated:** {run_date}  ",
        f"> **Contracts analyzed:** {len(all_contracts)} &nbsp;|&nbsp; "
        f"**Public companies scored:** {len(ranked_scores)} &nbsp;|&nbsp; "
        f"**Private/unresolved:** {len(private_contracts)} ({unmatched_str}) — see Section 8",
        "",
        "> ⚠️ **DISCLAIMER:** Research tool only. Not investment advice. All scores require",
        "> independent verification. Consult a licensed financial advisor before any investment decision.",
        "",
    ]
    if data_source_note:
        lines += [
            f"> 🔶 **DATA SOURCE FALLBACK:** {data_source_note}",
            "",
        ]
    prov = _provenance_line(ranked_scores, fundamentals_map, live)
    if prov:
        lines += [f"> {prov}", ""]
    lines += [
        "---",
        "",
    ]
    return lines


def _generate_change_tracking_section(
    ranked_scores: List[CompanyScore],
    fundamentals_map: Dict,
    last_scores: Dict,
    score_history: Dict,
    tracking_note: Optional[str],
    enrichment: str,
) -> List[str]:
    """Changes Since Last Run, or why change tracking is off."""
    lines = []
    lines += [
        "## Changes Since Last Run",
        "",
    ]
    if tracking_note:
        lines += [
            f"*Change tracking is off for this run — {tracking_note}. Score deltas, trends and "
            "SELL/REDUCE signals only compare live runs with earlier live runs, and this run "
            "was not saved to history.*",
            "",
        ]
    else:
        lines += _generate_changes_section(ranked_scores, last_scores, fundamentals_map, score_history,
                                           enrichment=enrichment)
    lines += ["---", ""]
    return lines
