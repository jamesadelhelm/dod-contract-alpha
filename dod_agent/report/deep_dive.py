"""Section 7: per-company deep dives."""

from __future__ import annotations

from typing import Dict, List, Optional

from dod_agent.models import CompanyFundamentals, CompanyScore, MacroContext, Verdict
from dod_agent.report.formatting import (
    VERDICT_EMOJI,
    _bar,
    _fmt_implied_growth,
    _fmt_millions,
    _score_table_row,
    fmt_pct,
    fmt_usd,
)
from dod_agent.report.signals import _compute_conviction_score, _conviction_checklist, _what_would_change
from dod_agent.report.sizing import PA_PLUS


def _generate_deep_dives_section(
    ranked_scores: List[CompanyScore],
    fundamentals_map: Dict,
    score_history: Dict,
    macro_context: Optional[MacroContext],
    deep_dives: str,
) -> List[str]:
    """Section 7: per-company deep dives."""
    lines = []
    lines += [
        "## 7. Company Deep Dives",
        "",
        "Detailed score breakdown, recent contracts, and investment analysis for each company.",
        "Companies listed highest-to-lowest score.",
        "",
    ]

    _actionable = PA_PLUS | {Verdict.HIGH_QUALITY_BUT_EXPENSIVE, Verdict.WATCHLIST}
    if deep_dives == "none":
        dive_scores = []
    elif deep_dives == "actionable":
        dive_scores = [s for s in ranked_scores if s.verdict in _actionable]
    else:
        dive_scores = list(ranked_scores)
    skipped = [s.ticker for s in ranked_scores if s not in dive_scores]
    if skipped:
        lines += [
            f"*Deep dives omitted (`--deep-dives {deep_dives}`): {', '.join(skipped)}. "
            "Run with `--deep-dives all` to include them.*",
            "",
        ]

    for s in dive_scores:
        lines += _generate_company_deep_dive(s, fundamentals_map, score_history, macro_context)
    return lines


def _generate_company_deep_dive(s: CompanyScore, fundamentals_map: Dict, score_history: Dict, macro_context: Optional[MacroContext]) -> List[str]:
    """One company's Section 7 deep dive: thesis, scores, DCF detail, risks and checklist."""
    lines = []
    emoji = VERDICT_EMOJI.get(s.verdict, "⚪")
    f_ctx  = (fundamentals_map or {}).get(s.ticker)

    # Market context line
    ctx_parts = []
    if f_ctx:
        if f_ctx.current_price:
            ctx_parts.append(f"**${f_ctx.current_price:.2f}**")
        if f_ctx.price_52w_high and f_ctx.price_52w_low:
            ctx_parts.append(f"52W {fmt_usd(f_ctx.price_52w_low)}–{fmt_usd(f_ctx.price_52w_high)}")
            if f_ctx.pct_off_52w_high is not None:
                ctx_parts.append(f"({f_ctx.pct_off_52w_high:+.0f}% off high)")
        if f_ctx.return_1yr is not None:
            ctx_parts.append(f"1yr {f_ctx.return_1yr:+.1f}%")
        if f_ctx.analyst_target_price and f_ctx.upside_to_target is not None:
            ctx_parts.append(
                f"Street target {fmt_usd(f_ctx.analyst_target_price)} ({f_ctx.upside_to_target:+.0f}% upside)"
            )
        if f_ctx.analyst_recommendation and f_ctx.analyst_count:
            ctx_parts.append(
                f"Consensus **{f_ctx.analyst_recommendation}** ({f_ctx.analyst_count} analysts)"
            )
        if f_ctx.short_pct_of_float is not None and f_ctx.short_pct_of_float > 10:
            ctx_parts.append(f"Short {f_ctx.short_pct_of_float:.1f}% of float")
        if f_ctx.next_earnings_date:
            try:
                from datetime import datetime as _dt2
                days_out = (_dt2.strptime(f_ctx.next_earnings_date, "%Y-%m-%d") - _dt2.now()).days
                earn_tag = " ⚠️" if days_out <= 14 else ""
                ctx_parts.append(f"Earnings {f_ctx.next_earnings_date} ({days_out}d){earn_tag}")
            except Exception:
                ctx_parts.append(f"Earnings {f_ctx.next_earnings_date}")
    mkt_line = " | ".join(ctx_parts) if ctx_parts else "*Market data unavailable*"

    lines += [
        f"### {emoji} {s.ticker} — {s.company_name}",
        f"**Sector:** {s.sector.value} &nbsp;|&nbsp; **Score: {s.final_score:.1f}/100** &nbsp;|&nbsp; **Verdict: {s.verdict.value}**",
        "",
        f"> {mkt_line}",
        "",
    ]

    lines += _deep_dive_thesis(s, f_ctx)

    # ── Signal Strength (conviction score) — PA+ only ─────────────────────
    if s.verdict in (Verdict.STRONG_CANDIDATE, Verdict.POTENTIALLY_ATTRACTIVE, Verdict.RESEARCH_FURTHER):
        conv_pts, conv_label = _compute_conviction_score(s, f_ctx, score_history)
        filled = "●" * conv_pts
        empty  = "○" * (10 - conv_pts)
        lines.append(
            f"**Signal Strength: {conv_pts}/10** {filled}{empty}  "
            f"*{conv_label}*"
        )
        if s.signal_breakdown:
            lines.append(f"<sub>{s.signal_breakdown}</sub>")
        lines.append("")

    lines += [
        "#### Score Breakdown",
        "",
        "| Component | Score | Weight | Visual |",
        "|-----------|------:|-------:|--------|",
        _score_table_row("Buffett Quality", s.buffett_quality.raw, 25),
        _score_table_row("Graham Value",    s.graham_value.raw,    20),
        _score_table_row("DoD Stability",   s.dod_stability.raw,   20),
        _score_table_row("Management",      s.management.raw,      15),
        _score_table_row("Contract Catalyst", s.contract_catalyst.raw, 10),
        _score_table_row("Balance Sheet",   s.balance_sheet.raw,   10),
        f"| **FINAL (weighted)** | **{s.final_score:.1f}** | 100% | {_bar(s.final_score)} |",
        "",
        f"*{s.overall_explanation}*",
        "",
        "#### Component Details",
        "",
        f"- **Buffett ({s.buffett_quality.raw:.0f}):** {s.buffett_quality.explanation}",
        f"- **Graham ({s.graham_value.raw:.0f}):** {s.graham_value.explanation}",
        f"- **DoD ({s.dod_stability.raw:.0f}):** {s.dod_stability.explanation}",
        f"- **Management ({s.management.raw:.0f}):** {s.management.explanation}",
        f"- **Catalyst ({s.contract_catalyst.raw:.0f}):** {s.contract_catalyst.explanation}",
        f"- **Balance Sheet ({s.balance_sheet.raw:.0f}):** {s.balance_sheet.explanation}",
        "",
    ]

    lines += _deep_dive_management(s, f_ctx)

    lines += _deep_dive_dcf(s, f_ctx)

    lines += _deep_dive_key_signals(s, macro_context, fundamentals_map)

    lines += _deep_dive_contract_scorecard(s)

    # Recent contracts
    if s.recent_contracts:
        lines += ["#### Recent DoD Contracts", ""]
        for c in s.recent_contracts:
            funded_note = (
                f" (${c.funded_amount:.0f}M funded)"
                if c.funded_amount and c.funded_amount != c.contract_value else ""
            )
            ss_note   = " — **SOLE SOURCE**" if c.is_sole_source else ""
            idiq_note = " — *IDIQ ceiling*"  if c.is_idiq else ""
            lines += [
                f"- **{_fmt_millions(c.contract_value)}{funded_note}** — {c.contract_type.value}{ss_note}{idiq_note}",
                f"  *{(c.agency or 'Unknown agency')}*",
                f"  {c.description[:200]}{'...' if len(c.description) > 200 else ''}",
                f"  Completion: {c.completion_date or 'N/A'}",
                "",
            ]

    # Investment analysis
    lines += [
        "#### Investment Analysis",
        "",
        f"**Why it matters:** {s.why_it_matters}",
        "",
        f"**Why it might not matter:** {s.why_it_might_not_matter}",
        "",
        "**Key risks:**",
    ]
    for r in s.key_risks:
        lines.append(f"- {r}")
    lines += ["", "**Verify next:**"]
    for v in s.what_to_verify:
        lines.append(f"- {v}")

    if s.red_flags:
        lines += ["", "**⚠️ Red flags:**"]
        for f_item in s.red_flags:
            lines.append(f"- 🚩 {f_item}")

    if s.low_ticker_confidence:
        lines += ["", "**⚠️ LOW TICKER CONFIDENCE** — verify parent company mapping manually."]

    lines += ["", "---", ""]
    return lines


def _deep_dive_thesis(s: CompanyScore, f_ctx: Optional[CompanyFundamentals]) -> List[str]:
    """One-line thesis with entry/exit prices (PA+ only)."""
    lines = []
    PA_PLUS_V2 = {Verdict.STRONG_CANDIDATE, Verdict.POTENTIALLY_ATTRACTIVE, Verdict.RESEARCH_FURTHER}
    if s.verdict in PA_PLUS_V2 and f_ctx and f_ctx.current_price and s.dcf:
        d = s.dcf
        cur = f_ctx.current_price
        moat = (getattr(f_ctx, "moat_rating", None) or "").strip()
        moat_str = f"{moat}-moat" if moat and moat != "None" else "No-moat"
        dod_pct  = f_ctx.dod_revenue_pct
        bl       = f_ctx.backlog_to_revenue
        base_mos = d.margin_of_safety_base
        bear_mos = d.bear_mos
        base_iv  = d.base_iv

        # Build thesis components
        parts = []
        if base_iv and base_mos is not None:
            parts.append(f"{fmt_usd(cur)} → base IV {fmt_usd(base_iv)} ({fmt_pct(base_mos)} {'upside' if base_mos >= 0 else 'downside'})")
        if moat_str and dod_pct is not None:
            bl_str = f", {bl:.1f}× backlog" if bl else ""
            parts.append(f"{moat_str}, {dod_pct:.0f}% DoD revenue{bl_str}")
        if bear_mos is not None:
            if bear_mos > 0:
                parts.append(f"🛡️ Bear case confirms MoS (+{bear_mos:.0f}%)")
            elif bear_mos >= -15:
                parts.append(f"Bear risk modest ({bear_mos:.0f}%)")
            else:
                parts.append(f"Bear downside {bear_mos:.0f}% — size carefully")

        # Return range (3-yr annualized)
        def _ann3(iv):
            # iv <= 0 must be excluded, not just `iv` truthy — a negative
            # bear-case intrinsic value is a real, reachable DCF outcome
            # (see dcf.py's EV-to-equity adjustment), and a fractional
            # power of a negative base produces a Python complex number
            # that formats silently instead of raising (e.g. "-69+54j%").
            if iv is not None and iv > 0 and cur > 0:
                div = (f_ctx.dividend_yield or 0.0) / 100.0
                return ((iv / cur) ** (1/3) - 1 + div) * 100
            return None
        ann_bear = _ann3(d.bear_iv)
        ann_bull = _ann3(d.bull_iv)
        if ann_bear is not None and ann_bull is not None:
            parts.append(f"3-yr return: {ann_bear:+.0f}% to {ann_bull:+.0f}%/yr")

        if parts:
            lines.append(f"**Thesis:** {' | '.join(parts)}.")
            lines.append("")

        # Revenue visibility from backlog
        bl = f_ctx.backlog_to_revenue if f_ctx else None
        if bl is not None and bl > 0:
            if bl >= 3.0:
                vis_label = f"✅ {bl:.1f}× backlog — {bl:.1f}+ years of forward revenue locked in. Exceptional visibility."
            elif bl >= 2.0:
                vis_label = f"✅ {bl:.1f}× backlog — ~{bl:.1f} years of revenue visibility. Strong."
            elif bl >= 1.0:
                vis_label = f"🟡 {bl:.1f}× backlog — roughly one year of revenue in the pipeline."
            else:
                vis_label = f"⚠️ {bl:.1f}× backlog — sub-1× coverage. Monitor book-to-bill for pipeline erosion."
            lines.append(f"> **Revenue Visibility:** {vis_label}")
            lines.append("")
    return lines


def _deep_dive_management(s: CompanyScore, f_ctx: Optional[CompanyFundamentals]) -> List[str]:
    """Management capital-allocation summary (PA+ with enough data)."""
    lines = []
    _PA_PLUS_VERDICTS = {Verdict.STRONG_CANDIDATE, Verdict.POTENTIALLY_ATTRACTIVE, Verdict.RESEARCH_FURTHER}
    if s.verdict in _PA_PLUS_VERDICTS and f_ctx:
        mgmt_lines = []
        sc = getattr(f_ctx, "shares_chg_1yr_pct", None)
        ins = getattr(f_ctx, "insider_ownership_pct", None)
        roic = getattr(f_ctx, "roic", None)
        if sc is not None:
            if sc <= -3:
                mgmt_lines.append(f"**Share count:** {sc:+.1f}%/yr — active buyback program, returning capital to shareholders ✅")
            elif sc <= -1:
                mgmt_lines.append(f"**Share count:** {sc:+.1f}%/yr — modest buyback pace")
            elif sc >= 5:
                mgmt_lines.append(f"**Share count:** {sc:+.1f}%/yr — significant dilution ⚠️ (equity offerings or SBC)")
            elif sc >= 2:
                mgmt_lines.append(f"**Share count:** {sc:+.1f}%/yr — mild dilution (SBC)")
            else:
                mgmt_lines.append(f"**Share count:** {sc:+.1f}%/yr — roughly stable")
        if ins is not None:
            if ins >= 10:
                mgmt_lines.append(f"**Insider ownership:** {ins:.1f}% — founder/key executive alignment is high ✅")
            elif ins >= 3:
                mgmt_lines.append(f"**Insider ownership:** {ins:.1f}% — meaningful skin in the game")
            else:
                mgmt_lines.append(f"**Insider ownership:** {ins:.1f}% — low; management incentive is primarily option/bonus-based")
        if roic is not None:
            if roic >= 20:
                mgmt_lines.append(f"**ROIC:** {roic:.1f}% — exceptional capital allocation; reinvestment generates strong returns ✅")
            elif roic >= 15:
                mgmt_lines.append(f"**ROIC:** {roic:.1f}% — above cost of capital; management creates value when reinvesting")
            elif roic >= 10:
                mgmt_lines.append(f"**ROIC:** {roic:.1f}% — adequate but not exceptional")
            else:
                mgmt_lines.append(f"**ROIC:** {roic:.1f}% — below typical cost of capital; growth may not add value ⚠️")
        if mgmt_lines:
            lines.append("**Capital Allocation Quality:**")
            for ml in mgmt_lines:
                lines.append(f"- {ml}")
            lines.append("")
    return lines


def _deep_dive_dcf(s: CompanyScore, f_ctx: Optional[CompanyFundamentals]) -> List[str]:
    """DCF detail: scenarios, stress case, reverse DCF and expected returns."""
    lines = []
    if s.dcf:
        d = s.dcf
        # EVA spread — only when ROIC is available
        eva_line = ""
        if f_ctx:
            roic = getattr(f_ctx, "roic", None)
            if roic is not None and roic != 0 and d.discount_rate_base is not None:
                eva_spread = roic - d.discount_rate_base
                if eva_spread > 5:
                    eva_line = f"✅ EVA spread: ROIC {roic:.1f}% − WACC {d.discount_rate_base:.1f}% = **+{eva_spread:.1f}pp** — company creates significant economic value when it reinvests."
                elif eva_spread > 0:
                    eva_line = f"✅ EVA spread: ROIC {roic:.1f}% − WACC {d.discount_rate_base:.1f}% = **+{eva_spread:.1f}pp** — reinvestment creates value (positive spread)."
                elif eva_spread > -3:
                    eva_line = f"⚠️ EVA spread: ROIC {roic:.1f}% − WACC {d.discount_rate_base:.1f}% = **{eva_spread:.1f}pp** — near breakeven; growth adds modest value."
                else:
                    eva_line = f"❌ EVA spread: ROIC {roic:.1f}% − WACC {d.discount_rate_base:.1f}% = **{eva_spread:.1f}pp** — growth destroys value at current returns; watch for ROIC improvement."

        lines += [
            "#### DCF Detail",
            "",
            f"*Discount rate: **{d.discount_rate_base:.1f}%***",
        ]
        if eva_line:
            lines.append(f"*{eva_line}*")
            lines.append("")
        for adj in d.discount_rate_adjustments:
            lines.append(f"- {adj}")
        lines += [
            "",
            "| Scenario | Rev Growth Yr1–5 | IV/Share | MoS vs Price |",
            "|----------|:----------------:|:--------:|:------------:|",
        ]
        cur_dd = f_ctx.current_price if f_ctx and f_ctx.current_price else None
        stress = getattr(d, "stress_iv", None)
        stress_mos = ((stress - cur_dd) / cur_dd * 100) if stress is not None and stress >= 0 and cur_dd else None
        for label, g, iv, mos in [
            ("🐻 Bear", d.bear_growth, d.bear_iv, d.bear_mos),
            ("📊 Base", d.base_growth, d.base_iv, d.margin_of_safety_base),
            ("🐂 Bull", d.bull_growth, d.bull_iv, d.bull_mos),
            ("🧯 Stress (bear + margin −25%)", d.bear_growth, stress, stress_mos),
        ]:
            g_str  = f"{g:.0f}%/yr" if g  is not None else "—"
            iv_str = (f"-${abs(iv):,.2f}" if iv < 0 else f"${iv:,.2f}") if iv is not None else "—"
            mos_str= f"{mos:+.1f}%" if mos is not None else "—"
            lines.append(f"| {label} | {g_str} | {iv_str} | {mos_str} |")
        lines.append("")
        lines.append(
            "*Scenarios vary revenue growth at the normalized FCF margin; the stress row also "
            "compresses that margin by 25% — what happens if growth AND margins disappoint.*"
        )
        lines.append("")
        if d.implied_growth_rate is not None:
            lines.append(
                f"*Reverse DCF: current price implies **{_fmt_implied_growth(d, 1)}** growth "
                f"for 10 years at {d.discount_rate_base:.1f}% discount rate.*"
            )
            lines.append("")
        if d.valuation_note:
            lines.append(f"*{d.valuation_note}*")
            lines.append("")
        if d.caveats:
            lines.append("**DCF caveats:**")
            for c in d.caveats:
                lines.append(f"- {c}")
            lines.append("")

        # ── Expected Return analysis (PA+ names only) ─────────────────────
        PA_PLUS_V = {Verdict.STRONG_CANDIDATE, Verdict.POTENTIALLY_ATTRACTIVE, Verdict.RESEARCH_FURTHER}
        if s.verdict in PA_PLUS_V and f_ctx and f_ctx.current_price and f_ctx.current_price > 0:
            cur = f_ctx.current_price
            div_yield = (f_ctx.dividend_yield or 0.0) / 100.0

            def _ann_return(iv, yrs=3):
                if iv is None or iv <= 0 or cur <= 0:
                    return None
                price_return = (iv / cur) ** (1.0 / yrs) - 1.0
                return (price_return + div_yield) * 100.0

            ann_bear = _ann_return(d.bear_iv)
            ann_base = _ann_return(d.base_iv)
            ann_bull = _ann_return(d.bull_iv)

            lines += ["#### Expected Return (3-Year Horizon)", ""]
            lines.append(
                "> Assumes price converges to DCF intrinsic value over 3 years. "
                "Includes dividend yield. **Not a return guarantee — just the implied "
                "math if our DCF is right.**"
            )
            lines.append("")
            lines += [
                "| Scenario | Target IV | 3-Yr Ann. Return | Verdict |",
                "|----------|----------:|:----------------:|---------|",
            ]
            for label, iv, ann in [
                ("🐻 Bear", d.bear_iv, ann_bear),
                ("📊 Base", d.base_iv, ann_base),
                ("🐂 Bull", d.bull_iv, ann_bull),
            ]:
                iv_str  = f"{fmt_usd(iv)}" if iv is not None else "—"
                ann_str = f"{ann:+.1f}%/yr" if ann is not None else "—"
                if ann is None:
                    verdict_str = "—"
                elif ann >= 15:
                    verdict_str = "Exceptional"
                elif ann >= 10:
                    verdict_str = "Attractive"
                elif ann >= 5:
                    verdict_str = "Adequate"
                elif ann >= 0:
                    verdict_str = "Thin"
                else:
                    verdict_str = "⚠️ Negative — thesis must hold"
                lines.append(f"| {label} | {iv_str} | {ann_str} | {verdict_str} |")

            lines.append("")

            # Break-even note for names where bear case is negative return
            if ann_bear is not None and ann_bear < 0 and d.bear_iv is not None:
                # How many years to break even in bear case?
                if d.bear_iv > 0 and cur > 0 and d.bear_iv < cur:
                    # price_return × yrs ≈ ann years; solve (bear_iv/cur)^(1/yrs) × (1+div)^yrs = 1
                    # Simplified: just find yrs where (bear_iv/cur)^(1/yrs) + div_yield ≥ 0
                    for yrs in range(4, 16):
                        if _ann_return(d.bear_iv, yrs) is not None and _ann_return(d.bear_iv, yrs) >= 0:
                            lines.append(
                                f"> ⚠️ Bear case break-even: ~{yrs} years to recover cost "
                                f"(bear IV {fmt_usd(d.bear_iv)} vs. current {fmt_usd(cur)}). "
                                "Sizing discipline critical — avoid full position in bear scenario."
                            )
                            lines.append("")
                            break

            # ── Risk/Reward ratio ──────────────────────────────────────────
            if d.margin_of_safety_base is not None and d.bear_mos is not None:
                base_up = d.margin_of_safety_base
                bear_dn = d.bear_mos
                if base_up > 0:
                    if bear_dn >= 0:
                        rr_str   = "∞"
                        rr_label = "★★★ Asymmetric — even the pessimistic scenario pays you"
                    else:
                        rr = base_up / abs(bear_dn)
                        rr_str   = f"{rr:.1f}:1"
                        if rr >= 3.0:
                            rr_label = "★★★ Excellent — upside dwarfs tail risk"
                        elif rr >= 2.0:
                            rr_label = "★★ Good — base upside well in excess of bear risk"
                        elif rr >= 1.5:
                            rr_label = "★ Adequate — manageable downside"
                        else:
                            rr_label = "⚠️ Unfavorable — bear risk rivals base upside; size conservatively"
                    lines.append(
                        f"> **Risk/Reward:** Base upside **+{base_up:.0f}%** vs. bear downside"
                        f" **{fmt_pct(bear_dn)}** → R/R **{rr_str}** — {rr_label}"
                    )
                    lines.append("")
    return lines


def _deep_dive_key_signals(s: CompanyScore, macro_context: Optional[MacroContext], fundamentals_map: Dict) -> List[str]:
    """Key-signals callout, checklist and what would change the view (PA+)."""
    lines = []
    is_pa_plus = s.verdict in (
        Verdict.STRONG_CANDIDATE, Verdict.POTENTIALLY_ATTRACTIVE, Verdict.RESEARCH_FURTHER
    )
    if is_pa_plus and s.dcf:
        d = s.dcf
        key_sigs = []
        if d.implied_growth_rate is not None and d.base_growth is not None:
            actual_growth = None
            f_ksc = (fundamentals_map or {}).get(s.ticker)
            if f_ksc and hasattr(f_ksc, "revenue_growth_1yr") and f_ksc.revenue_growth_1yr is not None:
                actual_growth = f_ksc.revenue_growth_1yr  # already in % form (e.g. 3.7 = 3.7%)
            implied = d.implied_growth_rate
            base_g  = d.base_growth
            if actual_growth is not None and implied < actual_growth - 3:
                key_sigs.append(
                    f"Market prices in only **{implied:.0f}%/yr growth**; "
                    f"actual YoY revenue growth is {actual_growth:+.1f}%. "
                    f"The stock prices in near-stagnation — if the business merely sustains "
                    f"at {base_g:.0f}%/yr (base case), intrinsic value is "
                    f"{fmt_usd(d.base_iv)}/share ({fmt_pct(d.margin_of_safety_base)} MoS)."
                )
            elif implied < base_g - 2:
                key_sigs.append(
                    f"Market prices in {implied:.0f}%/yr growth vs. base-case assumption of "
                    f"{base_g:.0f}%/yr — the current price embeds a meaningful pessimism premium."
                )
        if d.bear_mos is not None:
            if d.bear_mos > 0:
                key_sigs.append(
                    "🛡️ **Bear-case downside protection confirmed**: even in the downside scenario"
                    + (f" ({d.bear_growth:.0f}%/yr growth)" if d.bear_growth is not None else "")
                    + ", intrinsic value exceeds the current price "
                    f"by {d.bear_mos:.0f}%. This is the strongest class of entry signal."
                )
            elif d.bear_mos > -20:
                key_sigs.append(
                    f"Bear-case MoS {d.bear_mos:.0f}% — modest tail risk. Base case remains "
                    f"attractive; size position to absorb a {abs(d.bear_mos):.0f}% drawdown."
                )
            else:
                key_sigs.append(
                    f"Bear-case MoS {d.bear_mos:.0f}% — significant tail risk if thesis disappoints. "
                    "The scenario where the thesis is wrong loses more than one-third of capital; "
                    "keep position small enough to survive that outcome (see Capital Deployment)."
                )
        # Insider buying as a confirming or contradicting signal
        f_ins = (fundamentals_map or {}).get(s.ticker)
        if f_ins and hasattr(f_ins, "insider_net_pct_6m") and f_ins.insider_net_pct_6m is not None:
            ins_pct = f_ins.insider_net_pct_6m * 100
            if ins_pct >= 15:
                key_sigs.append(
                    f"Insider signal: net buying of **+{ins_pct:.0f}%** of held shares over the "
                    "past 6 months — management putting capital behind the thesis."
                )
            elif ins_pct <= -15:
                key_sigs.append(
                    f"Insider signal: net selling of **{ins_pct:.0f}%** of held shares over the "
                    "past 6 months — management reducing exposure; warrants scrutiny."
                )

        if s.position_size_pct > 0:
            key_sigs.append(
                f"Recommended weight: **{s.position_size_pct:.1f}%** of portfolio — {s.position_rationale}."
            )
        elif s.deployment_tier == "unvalued":
            key_sigs.append(
                "🔍 **No allocation** — no DCF valuation (missing inputs), so there is no margin of "
                "safety to size against. Research before deploying."
            )
        elif s.deployment_tier == "wait":
            key_sigs.append(
                "⏳ **No allocation** — the price is at or above base-case intrinsic value. "
                f"Fair-value entry: {fmt_usd(s.dcf.base_iv)} (base IV)." if s.dcf.base_iv
                else "⏳ **No allocation** — the price is at or above base-case intrinsic value."
            )
        if key_sigs:
            lines += ["#### Key Signals", ""]
            for sig in key_sigs:
                lines.append(f"> {sig}")
            lines.append("")

        # Pre-deployment conviction checklist — only for PA+ names
        f_chk = (fundamentals_map or {}).get(s.ticker)
        lines += _conviction_checklist(s, f_chk, s.position_size_pct, macro=macro_context)

        # What would change my mind — thesis-break scenario analysis
        lines += _what_would_change(s, f_chk, macro=macro_context)
    return lines


def _deep_dive_contract_scorecard(s: CompanyScore) -> List[str]:
    """Contract quality scorecard for this run's awards."""
    lines = []
    if s.recent_contracts:
        n = len(s.recent_contracts)
        # Sole-source rate over awards whose competition status was actually looked
        # up (live runs enrich each company's largest awards); the rest are unknown,
        # not "competed".
        known = [c for c in s.recent_contracts if c.competition_known] or s.recent_contracts
        n_known_comp = len(known) or n
        n_ss    = sum(1 for c in known if c.is_sole_source)
        n_idiq  = sum(1 for c in s.recent_contracts if c.is_idiq)
        avg_val = (sum(c.contract_value for c in s.recent_contracts) / n) if n else 0
        ss_pct  = n_ss / n_known_comp * 100 if n_known_comp else 0

        # Pricing type breakdown (uses new pricing_type field from USAspending codes)
        n_fp  = sum(1 for c in s.recent_contracts if c.pricing_type == "Fixed-Price")
        n_cp  = sum(1 for c in s.recent_contracts if c.pricing_type == "Cost-Plus")
        n_tm  = sum(1 for c in s.recent_contracts if c.pricing_type == "T&M")
        n_known = n_fp + n_cp + n_tm

        ss_basis = f"{n_ss}/{n_known_comp}" + (f" checked of {n}" if n_known_comp < n else "")
        ss_note = (
            f"**{ss_pct:.0f}% sole-source** ({ss_basis})" if ss_pct >= 50
            else f"{ss_pct:.0f}% sole-source ({ss_basis})"
        )
        if n_known > 0:
            fp_pct = n_fp / n_known * 100
            cp_pct = n_cp / n_known * 100
            pricing_note = f"pricing mix: {fp_pct:.0f}% fixed-price / {cp_pct:.0f}% cost-plus"
            if n_tm > 0:
                pricing_note += f" / {n_tm/n_known*100:.0f}% T&M"
        else:
            pricing_note = "pricing type: not available in this sample"
        idiq_note = f"{n_idiq}/{n} IDIQ" if n_idiq > 0 else ""
        avg_note = f"avg {_fmt_millions(avg_val)} per award"

        quality_parts = [ss_note, pricing_note, avg_note]
        if idiq_note:
            quality_parts.append(idiq_note)

        lines += [
            "#### Contract Quality Scorecard",
            "",
            f"> {n} contract{'s' if n != 1 else ''} in sample — {' | '.join(quality_parts)}",
        ]
        if ss_pct >= 60:
            lines.append(
                "> ✅ High sole-source rate — strong competitive moat in this customer relationship."
            )
        elif ss_pct < 20 and n >= 3:
            lines.append(
                "> ⚠️ Low sole-source rate — mostly competitive awards; contract renewal is not guaranteed."
            )
        if n_known > 0:
            fp_pct = n_fp / n_known * 100
            cp_pct = n_cp / n_known * 100
            if cp_pct >= 70:
                lines.append(
                    f"> ✅ High cost-plus rate ({cp_pct:.0f}%) — government reimburses costs plus fixed fee. "
                    "Revenue and margin are highly predictable; company bears minimal execution risk."
                )
            elif fp_pct >= 70:
                lines.append(
                    f"> ⚠️ High fixed-price rate ({fp_pct:.0f}%) — company bears cost overrun risk. "
                    "Strong margin when execution is on-track; verify no active cost-overrun programs "
                    "in the latest 10-K (see Section 3 Red Flags for program concentration signals)."
                )
            elif fp_pct >= 40:
                lines.append(
                    f"> Revenue quality: mixed pricing — {fp_pct:.0f}% fixed-price, {cp_pct:.0f}% cost-plus. "
                    "Balanced margin predictability. Review which programs are fixed-price before sizing."
                )
        if n_idiq > 0:
            idiq_pct = n_idiq / n * 100
            lines.append(
                f"> ⚠️ {idiq_pct:.0f}% of contracts are IDIQ (ceiling only) — "
                "actual funded value may be significantly lower than headline amounts."
            )
        lines.append("")
    return lines
