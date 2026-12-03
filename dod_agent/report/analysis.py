"""Sections 2–6 and 8–11: valuation, red flags, market context, specialist tier, funding durability, coverage gap, contract awards, sector valuation and data quality."""

from __future__ import annotations

from typing import Dict, List, Optional

from dod_agent import __version__
from dod_agent.models import CompanyScore, Contract, Verdict
from dod_agent.report.formatting import (
    VERDICT_EMOJI,
    _close_collapsible,
    _fmt_implied_growth,
    _fmt_millions,
    _moat_label,
    _open_collapsible,
    fmt_pct,
    fmt_usd,
)
from dod_agent.report.signals import CURATED_STALE_DAYS, _data_confidence_grade, curated_age_days
from dod_agent.report.sizing import _is_pa_plus, _iv_at


def _generate_valuation_snapshot_section(
    ranked_scores: List[CompanyScore],
    live: bool,
    fundamentals_map: Dict,
) -> List[str]:
    """Section 2: multiples, DCF scenarios, reverse DCF and rate sensitivity."""
    lines = []
    lines += [
        "## 2. Valuation Snapshot",
        "",
        "### 2a. Market Multiples",
        "",
        "| Ticker | Price | P/E | Fwd P/E | EV/EBITDA | FCF Yield | Div Yld | Share Δ YoY | D/E | Graham |",
        "|--------|------:|----:|--------:|----------:|----------:|--------:|------------:|----:|-------:|",
    ]
    for s in ranked_scores:
        f = (fundamentals_map or {}).get(s.ticker)
        if f is None:
            from dod_agent.fundamentals import get_fundamentals_or_stub
            f = get_fundamentals_or_stub(s.ticker, live=live)
        price = f"${f.current_price:.2f}" if f.current_price else "—"
        pe    = f"{f.pe_ratio:.0f}x"    if f.pe_ratio             else "—"
        fpe   = f"{f.forward_pe:.0f}x"  if f.forward_pe           else "—"
        ev    = f"{f.ev_ebitda:.0f}x"   if f.ev_ebitda            else "—"
        fcfy  = f"{f.fcf_yield:.1f}%"   if f.fcf_yield            else "—"
        divy  = f"{f.dividend_yield:.1f}%" if f.dividend_yield is not None else "—"
        sc    = f"{f.shares_chg_1yr_pct:+.1f}%" if f.shares_chg_1yr_pct is not None else "—"
        if f.shares_chg_1yr_pct is not None:
            sc += " 🔺" if f.shares_chg_1yr_pct > 3 else (" ✅" if f.shares_chg_1yr_pct < -2 else "")
        de    = f"{f.debt_equity:.1f}x" if f.debt_equity is not None else "—"
        lines.append(
            f"| {s.ticker} | {price} | {pe} | {fpe} | {ev} | {fcfy} | {divy} | {sc} | {de} | {s.graham_value.raw:.0f} |"
        )

    lines += [
        "",
        "### 2b. DCF Intrinsic Value Estimates",
        "",
        "> 3-scenario owner-earnings DCF. **MoS** = (IV − Price) / Price. Positive = stock trades below intrinsic value.",
        "> **Bear MoS** = downside scenario margin of safety. 🛡️ = still positive in the bear case — highest conviction entry.",
        "> Reverse DCF shows what growth rate the current price is already pricing in.",
        "> **These are estimates, not predictions. Bear/Base/Bull range is the thinking framework; use Reverse DCF as the sanity check.**",
        "",
        "| Ticker | Price | Bear IV | Base IV | Bull IV | Bear MoS | MoS (Base) | Reverse DCF | Discount Rate | DCF Verdict |",
        "|--------|------:|--------:|--------:|--------:|---------:|-----------:|------------:|--------------:|-------------|",
    ]
    for s in ranked_scores:
        f_ctx = (fundamentals_map or {}).get(s.ticker)
        price_str = f"{fmt_usd(f_ctx.current_price)}" if f_ctx and f_ctx.current_price else "—"
        if s.dcf:
            d = s.dcf
            bear  = f"{fmt_usd(d.bear_iv)}"  if d.bear_iv  is not None else "—"
            base  = f"{fmt_usd(d.base_iv)}"  if d.base_iv  is not None else "—"
            bull  = f"{fmt_usd(d.bull_iv)}"  if d.bull_iv  is not None else "—"
            mos   = f"{fmt_pct(d.margin_of_safety_base)}" if d.margin_of_safety_base is not None else "—"
            shield = d.bear_mos is not None and d.bear_mos > 0 and s.verdict != Verdict.IGNORE
            bmos  = (f"🛡️ {fmt_pct(d.bear_mos)}" if shield else f"{fmt_pct(d.bear_mos)}") if d.bear_mos is not None else "—"
            impl  = _fmt_implied_growth(d)
            rate  = f"{d.discount_rate_base:.1f}%"
            verd  = d.verdict[:30] if d.verdict else "—"
        else:
            bear = base = bull = mos = bmos = impl = rate = verd = "—"
        lines.append(
            f"| {s.ticker} | {price_str} | {bear} | {base} | {bull} | {bmos} | {mos} | {impl} | {rate} | {verd} |"
        )

    # ── WACC / terminal-growth sensitivity for PA+ names ─────────────────────
    # Exact re-runs of each company's own DCF (dcf.revalue), not a rule of thumb.
    pa_plus_dcf = [
        s for s in ranked_scores
        if _is_pa_plus(s) and s.dcf and s.dcf.base_iv is not None and s.dcf.base_iv > 0
        and getattr(s.dcf, "params", None)
    ]
    if pa_plus_dcf:
        rows = []
        for s in pa_plus_dcf:
            d = s.dcf
            f_c = (fundamentals_map or {}).get(s.ticker)
            cur = f_c.current_price if f_c else None
            iv_05 = _iv_at(s, wacc_delta=0.5)
            iv_10 = _iv_at(s, wacc_delta=1.0)
            iv_15 = _iv_at(s, wacc_delta=1.5)
            bear_adj = _iv_at(s, "bear", wacc_delta=1.0)
            if bear_adj is not None and cur:
                shield_str = "✅" if bear_adj >= cur else "❌"
            else:
                shield_str = "—"
            rows.append((s.ticker, d.discount_rate_base, d.base_iv, iv_05, iv_10, iv_15, shield_str))

        drops = [(1 - r[4] / r[2]) * 100 for r in rows if r[4] is not None and r[2]]
        drop_range = f"~{min(drops):.0f}–{max(drops):.0f}%" if drops else "materially"
        _fmt_iv = fmt_usd
        lines += [
            "",
            "### 2c. Rate & Terminal-Growth Sensitivity — PA+ Names",
            "",
            f"> A +1pp rise in the discount rate cuts base-case intrinsic value by {drop_range} for these names "
            "(each row re-runs that company's DCF). Does the bear-case shield survive a +1pp rate spike?",
            "",
            "| Ticker | WACC | Base IV | +0.5pp | +1.0pp | +1.5pp | 🛡️ Bear ≥ price at +1pp? |",
            "|--------|:----:|--------:|-------:|-------:|-------:|:------------------------:|",
        ]
        for ticker, wacc, base_iv, iv05, iv10, iv15, shield in rows:
            lines.append(
                f"| {ticker} | {wacc:.1f}% | {fmt_usd(base_iv)} | {_fmt_iv(iv05)} | {_fmt_iv(iv10)} | {_fmt_iv(iv15)} | {shield} |"
            )
        lines.append("")

        lines += [
            "**Terminal Growth Sensitivity — PA+ Names**",
            "",
            "> Terminal value is typically 60–80% of intrinsic value in a 10-yr DCF.",
            "> Stress-test: how does base IV change if the long-run growth assumption is wrong?",
            "",
            "| Ticker | Term Rate | Base IV | −0.5pp TG | −1.0pp TG | +0.5pp TG |",
            "|--------|:---------:|--------:|----------:|----------:|----------:|",
        ]
        for s_tg in pa_plus_dcf:
            d = s_tg.dcf
            tg = d.terminal_growth if d.terminal_growth is not None else d.params.get("terminal_growth")
            lines.append(
                f"| {s_tg.ticker} | {tg:.1f}% | {fmt_usd(d.base_iv)} "
                f"| {_fmt_iv(_iv_at(s_tg, tg_delta=-0.5))} | {_fmt_iv(_iv_at(s_tg, tg_delta=-1.0))} "
                f"| {_fmt_iv(_iv_at(s_tg, tg_delta=0.5))} |"
            )
        lines.append("")
        lines.append(
            "> **Reading:** names whose discount rate sits close to their terminal growth rate are the most "
            "sensitive. Use the reverse DCF (Section 2b) to check what growth the current price already implies."
        )
        lines.append("")

    lines += ["", "---", ""]
    return lines


def _generate_red_flags_section(ranked_scores: List[CompanyScore]) -> List[str]:
    """Section 3: red flags per company."""
    lines = []
    lines += ["## 3. Red Flags", ""]
    has_flags = False
    for s in ranked_scores:
        if s.red_flags:
            has_flags = True
            emoji = VERDICT_EMOJI.get(s.verdict, "⚪")
            lines.append(f"**{emoji} {s.ticker} — {s.company_name} ({s.final_score:.1f})**")
            for flag in s.red_flags:
                lines.append(f"- 🚩 {flag}")
            lines.append("")
    if not has_flags:
        lines.append("No major red flags identified in this batch.")
    lines += ["", "---", ""]
    return lines


def _generate_market_context_section(ranked_scores: List[CompanyScore], fundamentals_map: Dict) -> List[str]:
    """Section 4: analyst consensus, price targets and momentum."""
    lines = []
    lines += [
        "## 4. Market Context",
        "",
        "> **Short interest** > 15% flags informed bearish positioning against our thesis.",
        "> **Off-high** and **1yr return** distinguish temporary dislocation from structural decline.",
        "> ⚠️ symbols mark divergence between our score and the Street consensus.",
        "",
        "| Ticker | Price | 52W Low–High | Off High | 1Yr Rtn | Short % | Target | Upside | Analysts | Consensus | Next Earnings |",
        "|--------|------:|--------------|:--------:|:-------:|:-------:|-------:|-------:|:--------:|:---------:|:-------------:|",
    ]
    for s in ranked_scores:
        f_a = (fundamentals_map or {}).get(s.ticker)
        if not f_a:
            lines.append(f"| {s.ticker} | — | — | — | — | — | — | — | — | — | — |")
            continue
        price_str = f"${f_a.current_price:.2f}" if f_a.current_price else "—"
        range_str = (
            f"{fmt_usd(f_a.price_52w_low)}–{fmt_usd(f_a.price_52w_high)}"
            if f_a.price_52w_low and f_a.price_52w_high else "—"
        )
        off_str  = f"{f_a.pct_off_52w_high:+.0f}%" if f_a.pct_off_52w_high is not None else "—"
        ret_str  = f"{f_a.return_1yr:+.1f}%" if f_a.return_1yr is not None else "—"
        short_str= f"{f_a.short_pct_of_float:.1f}%" if f_a.short_pct_of_float is not None else "—"
        if f_a.short_pct_of_float is not None and f_a.short_pct_of_float > 15 and s.final_score >= 58:
            short_str = f"⚠️{short_str}"
        tgt_str  = f"{fmt_usd(f_a.analyst_target_price)}" if f_a.analyst_target_price else "—"
        up_str   = f"{f_a.upside_to_target:+.0f}%" if f_a.upside_to_target is not None else "—"
        n_str    = str(f_a.analyst_count) if f_a.analyst_count else "—"
        rec_str  = f_a.analyst_recommendation or "—"
        if f_a.analyst_recommendation in ("sell", "underperform") and s.final_score >= 58:
            rec_str = f"⚠️{rec_str}"
        earn_str = "—"
        if f_a.next_earnings_date:
            try:
                from datetime import datetime as _dt3
                days_out = (_dt3.strptime(f_a.next_earnings_date, "%Y-%m-%d") - _dt3.now()).days
                earn_str = f"{f_a.next_earnings_date} ({days_out}d)"
                if days_out <= 14:
                    earn_str = f"⚠️{earn_str}"
            except Exception:
                earn_str = f_a.next_earnings_date
        lines.append(
            f"| {s.ticker} | {price_str} | {range_str} | {off_str} | {ret_str} "
            f"| {short_str} | {tgt_str} | {up_str} | {n_str} | {rec_str} | {earn_str} |"
        )
    lines += ["", "---", ""]
    return lines


def _generate_specialist_tier_section(ranked_scores: List[CompanyScore]) -> List[str]:
    """Section 5: specialist-tier status per company."""
    lines = []
    lines += [
        "## 5. Specialist Tier",
        "",
        "Mid-cap ($400M–$15B), high-DoD-concentration (≥35%) companies where contract",
        "signals are most actionable — sell-side coverage is thin (3–8 analysts vs. 25+",
        "for large primes) so material contracts may not yet be in consensus models.",
        "",
    ]
    in_tier    = [s for s in ranked_scores if s.specialist and s.specialist.status.value == "In Tier"]
    near_tier  = [s for s in ranked_scores if s.specialist and s.specialist.status.value == "Near Tier"]
    large_prime= [s for s in ranked_scores if s.specialist and s.specialist.status.value == "Large Prime"]

    if in_tier:
        lines += [
            "### 🎯 In-Tier (Sweet Spot)",
            "",
            "| Ticker | Score | Mkt Cap | DoD Rev% | Contract/Rev% | Sole Source | Bonus |",
            "|--------|------:|--------:|:--------:|:-------------:|:-----------:|------:|",
        ]
        for s in in_tier:
            sp = s.specialist
            mc_str  = f"${sp.market_cap_millions:.0f}M" if sp.market_cap_millions else "—"
            dod_str = f"{sp.dod_revenue_pct:.0f}%"      if sp.dod_revenue_pct is not None else "—"
            cvr_str = f"{sp.contract_to_revenue_pct:.1f}%" if sp.contract_to_revenue_pct is not None else "—"
            ss_str  = "✅" if sp.is_sole_source else "—"
            bonus_str = f"+{sp.score_adjustment:.1f}"   if sp.score_adjustment > 0 else "0"
            lines.append(
                f"| **{s.ticker}** | {s.final_score:.1f} | {mc_str} | {dod_str} | {cvr_str} | {ss_str} | {bonus_str} |"
            )
        lines.append("")
        for s in in_tier:
            sp = s.specialist
            lines += [
                f"**{s.ticker}** — {s.company_name}",
                f"*{sp.rationale}*",
                f"*Coverage: {sp.analyst_coverage_note}*",
                "",
            ]

    if near_tier:
        lines += [
            "### 🔍 Near-Tier",
            "",
            "| Ticker | Score | Mkt Cap | DoD Rev% | Contract/Rev% | Bonus |",
            "|--------|------:|--------:|:--------:|:-------------:|------:|",
        ]
        for s in near_tier:
            sp = s.specialist
            mc_str  = f"${sp.market_cap_millions:.0f}M" if sp.market_cap_millions else "—"
            dod_str = f"{sp.dod_revenue_pct:.0f}%"      if sp.dod_revenue_pct is not None else "—"
            cvr_str = f"{sp.contract_to_revenue_pct:.1f}%" if sp.contract_to_revenue_pct is not None else "—"
            bonus_str = f"+{sp.score_adjustment:.1f}"   if sp.score_adjustment > 0 else "0"
            lines.append(f"| {s.ticker} | {s.final_score:.1f} | {mc_str} | {dod_str} | {cvr_str} | {bonus_str} |")
        lines.append("")

    if large_prime:
        primes_str = ", ".join(s.ticker for s in large_prime)
        lines += [
            "### 🏭 Large-Cap Primes (No Specialist Bonus)",
            "",
            f"Contract news for **{primes_str}** is typically priced in by institutional desks",
            "within hours. They appear in the main rankings but receive no specialist bonus.",
            "",
        ]

    lines += ["---", ""]
    return lines


def _generate_funding_durability_section(
    ranked_scores: List[CompanyScore],
    live: bool,
    fundamentals_map: Dict,
    lookback_days: Optional[int],
    dod_obligations: Optional[Dict[str, float]],
) -> List[str]:
    """Section 6: DoD/government revenue share, backlog, moat and contract velocity."""
    lines = []
    if lookback_days:
        # Live USAspending run: annualize over the span that actually has published
        # data (DoD data lags ~90 days, so a 365-day window holds ~9 months).
        _days_elapsed = max(lookback_days, 1)
        _velocity_note = (
            f"> **Contract velocity** (obligations over {_days_elapsed} days of published data): total DoD "
            "contract obligations to each company's units in the window (all awards, from USAspending "
            "recipient totals), annualized, ÷ historical DoD revenue. Prime contracts never cover all DoD "
            "revenue — subcontract work, FMS and classified programs don't appear — so read the marker "
            "*relative to peers*, not against 1.0×. Lumpy multi-year obligations (e.g. a submarine block) "
            "can overstate a single year; subsidiaries missing from the curated map are not counted."
        )
    else:
        # Sample / scraped contracts: values are announced award amounts, not obligations.
        _days_elapsed = 365
        _velocity_note = (
            "> **Contract velocity** (sample or announced awards): award values vs. the historical DoD "
            "revenue run-rate, treated as one year of awards. Announced values often span several years "
            "of work, so read a large ratio as a prompt to check, not a forecast."
        )
    _annualize = 365.0 / _days_elapsed  # scale window obligations to an annual run rate

    lines += [
        "## 6. Government Funding Durability",
        "",
        _velocity_note,
        "",
        "| Ticker | DoD Rev% | Gov Rev% | Backlog/Rev | Moat | Sole Source | Window Value | Velocity (vs peers) | DoD Stability |",
        "|--------|:--------:|:--------:|:-----------:|:----:|:-----------:|:-------------:|:--------:|:-------------:|",
    ]
    velocity_rows = []
    for s in ranked_scores:
        f = (fundamentals_map or {}).get(s.ticker)
        if f is None:
            from dod_agent.fundamentals import get_fundamentals_or_stub
            f = get_fundamentals_or_stub(s.ticker, live=live)
        ss       = "Yes" if any(c.is_sole_source for c in s.recent_contracts) else "No"
        dod_pct  = f"{f.dod_revenue_pct:.0f}%"       if f.dod_revenue_pct is not None else "—"
        gov_pct  = f"{f.government_revenue_pct:.0f}%" if f.government_revenue_pct is not None else "—"
        bl       = f"{f.backlog_to_revenue:.1f}x"     if f.backlog_to_revenue else "—"

        # Contract velocity over the fetch window — contract_value is already in millions
        # Prefer total DoD obligations across ALL the company's awards (recipient totals);
        # the contract sample only holds the largest awards.
        if dod_obligations and s.ticker in dod_obligations:
            ytd_total_m = dod_obligations[s.ticker]
        else:
            ytd_total_m = sum(getattr(c, "contract_value", 0) or 0 for c in s.recent_contracts)
        ytd_str = _fmt_millions(ytd_total_m) if ytd_total_m > 0 else "—"

        ratio = None
        if (ytd_total_m > 0
                and f.annual_revenue_millions is not None and f.annual_revenue_millions > 0
                and f.dod_revenue_pct):
            historical_dod_rev_m = f.annual_revenue_millions * f.dod_revenue_pct / 100.0
            ratio = ytd_total_m * _annualize / historical_dod_rev_m
        velocity_rows.append((s, f, dod_pct, gov_pct, bl, ss, ytd_str, ratio))

    # Prime-contract obligations never cover all DoD revenue (subcontract work, FMS and
    # classified programs don't appear), so ratios are biased low for everyone. Mark
    # each company against the peer median instead of an absolute 1.0× line.
    import statistics as _vstats
    _ratios = [r[-1] for r in velocity_rows if r[-1] is not None]
    _med = _vstats.median(_ratios) if len(_ratios) >= 3 else None
    for s, f, dod_pct, gov_pct, bl, ss, ytd_str, ratio in velocity_rows:
        if ratio is None:
            velocity_str = "—"
        elif _med:
            rel = ratio / _med
            mark = "📈" if rel >= 1.3 else ("📉" if rel <= 0.7 else "➡️")
            velocity_str = f"{mark} {ratio:.1f}×"
        else:
            velocity_str = f"{ratio:.1f}×"
        lines.append(
            f"| {s.ticker} | {dod_pct} | {gov_pct} | {bl} | {_moat_label(f.moat_rating)} "
            f"| {ss} | {ytd_str} | {velocity_str} | {s.dod_stability.raw:.0f} |"
        )
    if _med:
        lines += ["", f"*Peer median: {_med:.2f}× — 📈 ≥ 1.3× the median, 📉 ≤ 0.7× the median.*"]
    lines += ["", "---", ""]
    return lines


def _generate_coverage_gap_section(private_contracts: List[Contract]) -> List[str]:
    """Section 8: awards that couldn't be matched to a public ticker."""
    lines = []
    unmatched_value = sum(c.contract_value for c in private_contracts if c.contract_value)
    unmatched_str = f"${unmatched_value:.0f}M" if unmatched_value else "$0M"

    lines += [
        "## 8. Private Companies / Coverage Gap",
        "",
        f"> **{len(private_contracts)} contracts totaling {unmatched_str} could not be matched to a public ticker.**",
        "> Review below — some may be resolvable by adding entries to `data/ticker_map.yaml`.",
        "",
    ]
    private_sorted = sorted(private_contracts, key=lambda c: c.contract_value or 0, reverse=True)
    lines += _open_collapsible(len(private_sorted), "unmatched awards")
    lines += [
        "| Awardee | Parent (if known) | Value | Sector |",
        "|---------|-------------------|------:|--------|",
    ]
    for c in private_sorted:
        parent = c.parent_company or "—"
        lines.append(
            f"| {c.awardee_name[:40]} | {parent[:30]} | {_fmt_millions(c.contract_value)} | {c.sector.value} |"
        )
    lines += _close_collapsible(len(private_sorted))
    lines += ["", "---", ""]
    return lines


def _generate_contract_awards_section(all_contracts: List[Contract]) -> List[str]:
    """Section 9: every contract analyzed."""
    lines = []
    lines += [
        "## 9. Contract Awards",
        "",
        "All contracts analyzed, sorted by value.",
        "",
    ]
    lines += _open_collapsible(len(all_contracts), "contract awards")
    lines += [
        "| Awardee | Ticker | Value | Type | Branch | Sector |",
        "|---------|--------|------:|------|--------|--------|",
    ]
    for c in sorted(all_contracts, key=lambda x: x.contract_value or 0, reverse=True):
        ticker_str = c.ticker or ("*private*" if c.parent_company else "*unknown*")
        lines.append(
            f"| {c.awardee_name[:35]} | {ticker_str} | {_fmt_millions(c.contract_value)} "
            f"| {c.contract_type.value} | {(c.branch or c.agency or '')[:25]} | {c.sector.value} |"
        )
    lines += _close_collapsible(len(all_contracts))
    lines += ["", "---", ""]
    return lines


def _generate_sector_valuation_section(
    ranked_scores: List[CompanyScore],
    fundamentals_map: Dict,
) -> List[str]:
    """Section 10: valuation premium/discount vs. sector peer medians."""
    lines = []
    lines += [
        "## 10. Sector Valuation vs. Peer Median",
        "",
        "> Premium/discount vs. the median of peers in the same sector appearing in this analysis.",
        "> Only sectors with ≥2 companies are shown.",
        "",
    ]
    import statistics as _stats
    from collections import defaultdict as _dd

    sector_buckets: dict = _dd(list)
    for s in ranked_scores:
        f_s = (fundamentals_map or {}).get(s.ticker)
        sector_buckets[s.sector.value].append((s, f_s))

    peer_written = False
    for sector_name, members in sorted(sector_buckets.items()):
        if len(members) < 2:
            continue
        peer_written = True
        pes   = [f_s.pe_ratio  for _, f_s in members if f_s and f_s.pe_ratio  is not None]
        evs   = [f_s.ev_ebitda for _, f_s in members if f_s and f_s.ev_ebitda is not None]
        fcfys = [f_s.fcf_yield for _, f_s in members if f_s and f_s.fcf_yield is not None]
        med_pe   = round(_stats.median(pes),   1) if len(pes)   >= 2 else None
        med_ev   = round(_stats.median(evs),   1) if len(evs)   >= 2 else None
        med_fcfy = round(_stats.median(fcfys), 1) if len(fcfys) >= 2 else None
        med_str  = " | ".join(filter(None, [
            f"P/E median {med_pe:.1f}x"     if med_pe   is not None else None,
            f"EV/EBITDA median {med_ev:.1f}x" if med_ev is not None else None,
            f"FCF yield median {med_fcfy:.1f}%" if med_fcfy is not None else None,
        ]))
        lines += [
            f"#### {sector_name}",
            f"*{med_str or 'Insufficient data'}*",
            "",
            "| Ticker | P/E | vs Med | EV/EBITDA | vs Med | FCF Yield | vs Med | Score |",
            "|--------|----:|-------:|----------:|-------:|----------:|-------:|------:|",
        ]
        def _vs(val, med, pct=False):
            if val is None or med is None:
                return "—"
            delta = val - med
            sign  = "+" if delta >= 0 else ""
            return f"{sign}{delta:.1f}%" if pct else f"{sign}{delta:.1f}x"
        for s, f_s in sorted(members, key=lambda x: x[0].final_score, reverse=True):
            pe_str = f"{f_s.pe_ratio:.0f}x"  if f_s and f_s.pe_ratio  is not None else "—"
            ev_str = f"{f_s.ev_ebitda:.0f}x" if f_s and f_s.ev_ebitda is not None else "—"
            fy_str = f"{f_s.fcf_yield:.1f}%" if f_s and f_s.fcf_yield is not None else "—"
            lines.append(
                f"| {s.ticker} | {pe_str} | {_vs(f_s.pe_ratio if f_s else None, med_pe)} "
                f"| {ev_str} | {_vs(f_s.ev_ebitda if f_s else None, med_ev)} "
                f"| {fy_str} | {_vs(f_s.fcf_yield if f_s else None, med_fcfy, pct=True)} "
                f"| {s.final_score:.1f} |"
            )
        lines.append("")

    if not peer_written:
        lines.append("*No sectors with multiple companies in this analysis.*")
        lines.append("")
    lines += ["---", ""]
    return lines


def _generate_data_quality_section(
    ranked_scores: List[CompanyScore],
    run_date: str,
    live: bool,
    fundamentals_map: Dict,
    score_history: Dict,
    signal_log: Optional[Dict],
) -> List[str]:
    """Section 11: data completeness, score stability, track record and caveats."""
    lines = []
    if live:
        fund_caveat = [
            "**Fundamentals:** Live from yfinance. Gov revenue %, DoD %, backlog, and moat rating",
            "come from the curated overlay (`data/mock_fundamentals.json`) — verify against",
            "the latest 10-K before acting. P/E, EV/EBITDA, FCF yield may diverge from",
            "Bloomberg/FactSet; treat as directional.",
        ]
    else:
        fund_caveat = [
            "**Fundamentals:** Offline mock mode — all figures are static estimates.",
            "Run `python main.py` (without `--no-live`) to fetch real-time data from yfinance.",
        ]

    lines += ["## 11. Data Quality & Limitations", ""]

    # ── Per-company data completeness breakdown ───────────────────────────────
    # Helps users prioritize which entries to improve in mock_fundamentals.json.
    _KEY_FIELDS = [
        ("roic",                   "ROIC"),
        ("free_cash_flow_margin",  "FCF margin"),
        ("operating_margin",       "Op margin"),
        ("pe_ratio",               "P/E"),
        ("ev_ebitda",              "EV/EBITDA"),
        ("fcf_yield",              "FCF yield"),
        ("dod_revenue_pct",        "DoD rev %"),
        ("backlog_to_revenue",     "Backlog/Rev"),
        ("current_ratio",          "Current ratio"),
        ("earnings_stability_years", "Earn stability"),
    ]
    if ranked_scores and fundamentals_map:
        completeness_rows = []
        for s in ranked_scores:
            f_q = (fundamentals_map or {}).get(s.ticker)
            if f_q is None:
                continue
            missing = [label for field, label in _KEY_FIELDS if getattr(f_q, field, None) is None]
            grade, grade_emoji = _data_confidence_grade(s.data_completeness_pct)
            age = curated_age_days(f_q)
            if age is None:
                curated_str = "— (no curated entry)"
            else:
                curated_str = f"{f_q.curated_as_of} ({age}d)" + (" ⚠️" if age > CURATED_STALE_DAYS else "")
            completeness_rows.append((s.ticker, s.data_completeness_pct, grade, grade_emoji, missing, curated_str))

        completeness_rows.sort(key=lambda r: r[1])  # worst first

        comp_lines = [
            "### Data Completeness by Company",
            "",
            "> Companies with grade D or F should have fundamentals added to `data/mock_fundamentals.json`",
            "> before deploying capital based on their scores. **Curated as of** is when the hand-maintained",
            f"> overlay (DoD %, backlog, moat, normalized FCF) was last reviewed; ⚠️ = older than {CURATED_STALE_DAYS} days.",
            "",
            "| Ticker | Completeness | Grade | Missing Key Fields | Curated as of |",
            "|--------|:------------:|:-----:|-------------------|---------------|",
        ]
        for ticker, pct, grade, emoji, missing, curated_str in completeness_rows:
            missing_str = ", ".join(missing) if missing else "—"
            comp_lines.append(f"| {ticker} | {pct:.0f}% | {emoji} {grade} | {missing_str} | {curated_str} |")
        comp_lines.append("")
        lines += comp_lines

    # ── Score stability across runs ───────────────────────────────────────────
    # Multi-run consistency is the most under-rated signal for fund conviction.
    # A company that scores 71 every run is much more investable than one that
    # swings 58–79. Stability = score range ≤ 4 pts over ≥ 3 runs.
    if score_history:
        stability_rows = []
        for s in ranked_scores:
            hist = score_history.get(s.ticker, [])
            if len(hist) < 2:
                continue
            scores_h = [h["score"] for h in hist if "score" in h]
            if len(scores_h) < 2:
                continue
            score_min = min(scores_h)
            score_max = max(scores_h)
            spread    = score_max - score_min
            n_runs    = len(scores_h)
            trend_scores = scores_h[-3:]  # last 3 runs
            if len(trend_scores) >= 2:
                trend_delta = trend_scores[-1] - trend_scores[0]
                if trend_delta >= 1.5:
                    trend_str = f"▲ +{trend_delta:.1f}"
                elif trend_delta <= -1.5:
                    trend_str = f"▼ {trend_delta:.1f}"
                else:
                    trend_str = "→ Stable"
            else:
                trend_str = "—"
            if spread <= 2:
                stability = "✅ High"
            elif spread <= 5:
                stability = "🟡 Moderate"
            elif spread <= 10:
                stability = "⚠️ Low"
            else:
                stability = "❌ Very Low"
            stability_rows.append((s.ticker, n_runs, score_min, score_max, spread, trend_str, stability))

        if stability_rows:
            stability_rows.sort(key=lambda r: r[4], reverse=True)
            lines += [
                "### Score Stability (Multi-Run History)",
                "",
                "> Score consistency across runs builds fund conviction. A narrow range"
                " (≤2 pts) means the signal is robust to data timing. A wide range (>10 pts)"
                " means data gaps or contract timing cause score volatility — treat with caution.",
                "",
                "| Ticker | Runs | Score Range | Spread | Trend (last 3) | Stability |",
                "|--------|:----:|:-----------:|:------:|:--------------:|-----------|",
            ]
            for ticker, n, lo, hi, spread, trend, stab in stability_rows:
                lines.append(
                    f"| {ticker} | {n} | {lo:.1f}–{hi:.1f} | {spread:.1f} pts | {trend} | {stab} |"
                )
            lines.append("")

    from dod_agent.track_record import track_record_lines
    lines += track_record_lines(signal_log or {}, fundamentals_map)

    lines += [
        "### Known Limitations",
        "",
        "| Issue | Detail |",
        "|-------|--------|",
        "| USAspending data lag | 30–90 days. Contracts from the last ~6 weeks may be missing. |",
        "| yfinance accuracy | P/E, EV/EBITDA, FCF yield are directional — not Bloomberg precision. |",
        "| Overlay staleness | DoD%, backlog, moat are manually maintained. Verify vs. latest 10-K. |",
        "| IDIQ ceilings | USAspending shows obligated amounts, not ceiling. Ceiling ≠ guaranteed revenue. |",
        "| Sector classification | Keyword-based on short descriptions. Ticker overrides applied for common misclassifications. |",
        "| Earnings stability | yfinance caps at 4 years. Established primes need `earnings_stability_years` set in overlay. |",
        "| No backtesting | Scoring weights are constructed from first principles — not empirically validated on returns. |",
        "| Graham calibration | Brackets calibrated for defense universe (18–30x P/E = fair). Verdict thresholds adjusted accordingly. |",
        "| DCF sensitivity | Terminal value is 60–80% of total. Use reverse DCF (implied growth) as the primary sanity check. |",
        "",
        "### Methodology Transparency",
        "",
        "> **How the scoring weights were determined:**",
        "> The 25/20/20/15/10/10 weights are judgment-calibrated, not regression-fitted.",
        "> Buffett Quality (25%) and DoD Stability (20%) are co-equal dominant signals because",
        "> defense investing is fundamentally about durable business quality married to government",
        "> contract durability — neither alone is sufficient. Graham Value (20%) is third because",
        "> we are value-investors: quality at a fair price beats quality at any price.",
        "> Management (15%) reflects the importance of capital allocation over full cycles.",
        "> Catalyst (10%) and Balance Sheet (10%) are tiebreakers — important but secondary.",
        "",
        "> **What this means for investment decisions:**",
        "> Treat scores as a *relative ranking* within the defense universe, not an absolute signal.",
        "> A score of 72 vs. 68 is not a precise statement; it means the 72 name has stronger",
        "> fundamentals across these six dimensions. The DCF margin of safety is the primary",
        "> sizing signal — scores determine which names to model; MoS determines position size.",
        "",
        "> **Known calibration gaps:**",
        "> (1) Weights have not been backtested against realized returns. In a universe of ~35",
        "> liquid defense names, statistically valid backtesting requires >10 years of data",
        "> and careful control for market beta — this has not been done.",
        "> (2) The Buffett Quality component borrows from consumer/tech compounder frameworks",
        "> (ROIC, FCF margin). Defense companies structurally have lower ROIC than consumer",
        "> compounders (cost-plus contracts cap returns by regulation). The brackets have been",
        "> adjusted down 3–5 pts, but the calibration is subjective.",
        "> (3) Black swan risk (program cancellation, sequestration, geopolitical pivot) is not",
        "> quantified in any score component. The bear-case DCF is the closest proxy.",
        "",
        "> **How to improve confidence before fund deployment:**",
        "> (1) Run ≥5 live runs and verify score stability (Section 11 table). Names with spread",
        "> ≤2 pts have robust signals; names with >5 pts spread need more data.",
        "> (2) Verify all PA+ names' DoD%, backlog, and moat rating against the latest 10-K.",
        "> (3) For any position >2% of fund NAV, supplement with a full bottoms-up model.",
        "> (4) Apply the Pre-Deployment Conviction Checklist (Section 7) before executing.",
        "",
    ] + fund_caveat + [
        "",
        "**This report is NOT investment advice.**",
        "All figures require independent verification. Consult a licensed financial advisor.",
        "",
        "---",
        "",
        f"*DoD Contract Intelligence Agent v{__version__} | {run_date}*",
    ]
    return lines
