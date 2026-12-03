"""Section 1 (Action Summary): ranking, warnings, tiers, sizing table and subsections 1b–1e."""

from __future__ import annotations

from typing import Dict, List, Optional

from dod_agent.config import VERDICT_THRESHOLDS
from dod_agent.models import CompanyScore, MacroContext, Sector, Verdict
from dod_agent.report.formatting import VERDICT_EMOJI, fmt_pct, fmt_usd
from dod_agent.report.signals import _estimate_graham_upgrade_price, _score_cap_applied
from dod_agent.report.sizing import PA_PLUS, RISK_CLUSTERS, _is_overvalued, risk_cluster


def _generate_watchlist_upgrade_targets(
    ranked_scores: List[CompanyScore],
    fundamentals_map: Dict,
) -> List[str]:
    """
    For Watchlist names with score 58–67, estimate the stock price (via Graham Value
    sensitivity) at which their score would cross the PA+ threshold of 68.
    Answers: 'If LMT drops to $X, would it become a PA+ name?'
    Only renders when price-only upgrades are achievable; shows a note otherwise.
    """
    threshold = VERDICT_THRESHOLDS["potentially_attractive"]
    near_threshold = [
        s for s in ranked_scores
        if s.verdict == Verdict.WATCHLIST and VERDICT_THRESHOLDS["watchlist"] <= s.final_score < threshold
    ]
    if not near_threshold:
        return []

    candidates = []
    quality_bottleneck = []
    capped = []
    for s in near_threshold:
        f = (fundamentals_map or {}).get(s.ticker)
        if f is None or f.current_price is None:
            continue
        if _score_cap_applied(s):
            capped.append(s.ticker)
            continue

        est = _estimate_graham_upgrade_price(s, f)
        if est is None:
            quality_bottleneck.append(s.ticker)
            continue
        upgrade_price, projected = est
        gap_pct = (upgrade_price / f.current_price - 1) * 100  # negative = needs to fall
        base_iv = s.dcf.base_iv if s.dcf else None
        candidates.append((s, f, upgrade_price, gap_pct, base_iv, projected))

    lines = [
        "### 1c. Watchlist — Price-to-Upgrade Targets",
        "",
        f"> At what price would these Watchlist names cross the PA+ threshold (score ≥ {threshold:.0f})?",
        "> Estimate uses Graham Value sensitivity to price (P/E, FCF yield, P/B, EV/EBITDA).",
        "> Quality components (Buffett, DoD Stability, Management) are assumed unchanged.",
        "",
    ]

    if candidates:
        lines += [
            "| Ticker | Now | Upgrade Price | Drop Needed | Base IV | Score Now | Est. Score at Target |",
            "|--------|----:|--------------:|:-----------:|--------:|----------:|---------------------:|",
        ]
        for s, f, upgrade_price, gap_pct, base_iv, projected in sorted(candidates, key=lambda x: -x[3]):
            price_str   = f"{fmt_usd(f.current_price)}"
            upgrade_str = f"{fmt_usd(upgrade_price)}"
            gap_str     = f"{gap_pct:.0f}%" + (" (close)" if gap_pct > -10 else "")
            biv_str     = f"{fmt_usd(base_iv)}" if base_iv else "—"
            est_score   = f"~{projected:.1f}"
            lines.append(
                f"| {s.ticker} | {price_str} | {upgrade_str} | {gap_str} | {biv_str} "
                f"| {s.final_score:.1f} | {est_score} |"
            )
        lines += [
            "",
            "> A name crossing PA+ requires a re-run to confirm — the upgrade price is an *estimate*, "
            "not a guaranteed trigger. Catalyst events (contract wins, earnings beats) can also promote "
            "a name via Buffett Quality or DoD Stability improvement independent of price.",
        ]

    if quality_bottleneck:
        lines.append(
            f"> **{', '.join(quality_bottleneck)}**: Watchlist due to quality/stability gaps — "
            "even a 50% price drop would not push these to PA+. Requires DoD revenue expansion, "
            "FCF margin improvement, or a material contract win to improve non-Graham components."
        )
    if capped:
        lines.append(
            f"> **{', '.join(capped)}**: score is held down by a hard cap (DoD revenue concentration "
            "or balance-sheet rule — see Red Flags). No price makes these PA+ until the capped "
            "condition changes."
        )

    lines.append("")
    return lines


def _generate_sector_allocation(
    ranked_scores: List[CompanyScore],
    fundamentals_map: Dict,
) -> List[str]:
    """
    Summarise the implied sector weights from the Capital Deployment PA+ sizing table.
    Flags over-concentration (>30% in one sector) and PA+ names with sizing blocked by
    overvaluation flags (size = 0% despite PA+ verdict).
    """
    from collections import defaultdict as _dd

    sector_weights: dict = _dd(float)
    sector_tickers: dict = _dd(list)
    blocked: list = []
    total_deployed = 0.0

    for s in ranked_scores:
        if s.verdict not in PA_PLUS:
            continue
        size_pct = s.position_size_pct
        if size_pct == 0:
            blocked.append(s.ticker)
            continue
        sector_weights[s.sector.value] += size_pct
        sector_tickers[s.sector.value].append(s.ticker)
        total_deployed += size_pct

    if not sector_weights or total_deployed == 0:
        return []

    lines = [
        "**Implied Sector Allocation (PA+ names only):**",
        "",
        "| Sector | Weight | % of Deployed | Tickers | Note |",
        "|--------|-------:|:-------------:|---------|------|",
    ]

    for sector_name, weight in sorted(sector_weights.items(), key=lambda x: -x[1]):
        tickers_str = ", ".join(sector_tickers[sector_name])
        pct_of_deployed = weight / total_deployed * 100
        if pct_of_deployed > 30:
            note = "⚠️ concentrated"
        elif pct_of_deployed > 20:
            note = "🟡 moderate"
        else:
            note = "✅"
        lines.append(f"| {sector_name} | {weight:.1f}% | {pct_of_deployed:.0f}% | {tickers_str} | {note} |")

    if blocked:
        lines.append("")
        lines.append(f"> ⚠️ No allocation: **{', '.join(blocked)}** — "
                     "score qualifies but the price is at or above base-case intrinsic value. Wait for a pullback.")

    lines += ["", ""]
    return lines


def _generate_pa_buy_priority(
    ranked_scores: List[CompanyScore],
    fundamentals_map: Dict,
    macro: Optional[MacroContext] = None,
) -> List[str]:
    """
    Side-by-side ranking of PA+ names: 'Which do I buy first today?'

    Priority: bear MoS > 0 first (downside protection confirmed), then composite score.
    Shows current price vs. bear IV entry target, market pessimism premium, action label.
    Only rendered when 2+ PA+ names are present (single-name screen doesn't need comparison).
    """
    pa_names = [s for s in ranked_scores if s.deployment_tier in ("tier1", "tier2")]

    if len(pa_names) < 2:
        return []

    def _priority_key(s):
        return (0 if s.deployment_tier == "tier1" else 1, -s.final_score)

    sorted_pa = sorted(pa_names, key=_priority_key)

    lines = [
        "### 1b. Buy Priority — Which PA+ Name Do I Buy First?",
        "",
        "> **Priority order:** names with bear-case downside protection (🛡 bear MoS ≥ 0) ranked first, then by score.",
        "> **Gap to entry:** how far current price must fall to reach bear IV. +ve (🟢) = bear IV above price — no pullback needed.",
        "> **Mkt vs Base:** reverse-DCF implied growth minus our base-case growth. Negative = market more pessimistic than us.",
        "",
        "| # | Ticker | Score | Bear MoS | Price | Bear IV | Gap to Entry | Mkt vs Base | Size | Action |",
        "|---|--------|------:|:--------:|------:|--------:|:------------:|:-----------:|-----:|:------:|",
    ]

    rank_labels = ["🥇", "🥈", "🥉"] + [f"#{i}" for i in range(4, 12)]

    for i, s in enumerate(sorted_pa):
        f = (fundamentals_map or {}).get(s.ticker)
        sz = s.position_size_pct

        bear_mos  = s.dcf.bear_mos if s.dcf else None
        bear_iv   = s.dcf.bear_iv  if s.dcf else None
        impl_g    = s.dcf.implied_growth_rate if s.dcf else None
        base_g    = s.dcf.base_growth if s.dcf else None
        cur_price = f.current_price if f and f.current_price else None

        bear_mos_str = (
            f"🛡️ +{bear_mos:.0f}%" if bear_mos is not None and bear_mos >= 0
            else (f"{bear_mos:.0f}%" if bear_mos is not None else "—")
        )
        price_str   = f"{fmt_usd(cur_price)}" if cur_price else "—"
        bear_iv_str = f"{fmt_usd(bear_iv)}"   if bear_iv  else "—"

        if bear_iv and cur_price and cur_price > 0:
            gap_pct = (bear_iv - cur_price) / cur_price * 100
            gap_str = f"+{gap_pct:.0f}% 🟢" if gap_pct >= 0 else f"{gap_pct:.0f}%"
        else:
            gap_str = "—"

        pess_str = (
            f"{(impl_g - base_g):+.0f}pp"
            if impl_g is not None and base_g is not None else "—"
        )

        sz_str = f"{sz:.1f}%" if sz > 0 else "—"
        action = f"**{s.action}**" if s.action == "BUY" else s.action

        rank_str = rank_labels[i] if i < len(rank_labels) else f"#{i+1}"
        lines.append(
            f"| {rank_str} | **{s.ticker}** | {s.final_score:.1f} | {bear_mos_str} "
            f"| {price_str} | {bear_iv_str} | {gap_str} | {pess_str} | {sz_str} | {action} |"
        )

    lines.append("")

    # Narrative
    top = sorted_pa[0]
    top_bear_mos = top.dcf.bear_mos if top.dcf else None
    top_impl_g   = top.dcf.implied_growth_rate if top.dcf else None
    top_base_g   = top.dcf.base_growth if top.dcf else None

    reasoning = []
    if top.deployment_tier == "tier1" and top_bear_mos is not None:
        reasoning.append(
            f"🥇 **{top.ticker}** is the highest-priority entry — the bear DCF scenario still "
            f"yields {fmt_pct(top_bear_mos)} margin of safety. No pullback required before initiating."
        )
    else:
        reasoning.append(
            f"🥇 **{top.ticker}** ranks first by score ({top.final_score:.1f}) but no name "
            "in this screen has bear-case protection. Use reduced sizing across the board."
        )
    if top_impl_g is not None and top_base_g is not None and top_impl_g < top_base_g - 2:
        reasoning.append(
            f"Market prices in only **{top_impl_g:.0f}%/yr growth** for {top.ticker} vs. "
            f"our base-case {top_base_g:.0f}%/yr — market pessimism premium embedded in price."
        )
    if len(sorted_pa) >= 2:
        second = sorted_pa[1]
        reasoning.append(
            f"🥈 **{second.ticker}** is the second entry — deploy at **{second.position_size_pct:.1f}%** alongside {top.ticker}."
        )

    lines.append("**Deployment reasoning:**\n")
    for r in reasoning:
        lines.append(f"> {r}")

    for name, c in RISK_CLUSTERS.items():
        members = sorted(s.ticker for s in sorted_pa if risk_cluster(s) == name)
        if len(members) >= 2:
            lines.append(f">\n> ⚠️ {name} cluster: {', '.join(members)} — combined cap {c['cap_pct']:.0f}%")

    lines.append("")
    return lines


def _generate_sector_peer_comparison(
    ranked_scores: List[CompanyScore],
    fundamentals_map: Dict,
) -> List[str]:
    """
    For each sector with 2+ scored companies, show a side-by-side comparison of key
    valuation and quality metrics. Helps fund managers identify relative value within
    a cohort before selecting which name to own.
    """
    from collections import defaultdict as _dd

    sector_groups: dict = _dd(list)
    for s in ranked_scores:
        sector_groups[s.sector].append(s)

    multi = {k: v for k, v in sector_groups.items() if len(v) >= 2}
    if not multi:
        return []

    lines = [
        "### 1d. Sector Peer Comparison",
        "",
        "> For each sector with two or more companies in the screen, this table shows"
        " valuation and quality metrics side-by-side so you can identify the best-value"
        " name within each cohort. ⭐ = highest composite score in that sector.",
        "",
    ]

    for sector, scores in sorted(multi.items(), key=lambda x: x[0].value):
        scores_sorted = sorted(scores, key=lambda s: -s.final_score)
        best_ticker = scores_sorted[0].ticker

        lines += [
            f"**{sector.value}** ({len(scores)} companies)",
            "",
            "| | Ticker | Score | EV/EBITDA | FCF Yield | ROIC | Base IV Upside | Bear MoS | Verdict |",
            "|--|--------|------:|:---------:|:---------:|:----:|:--------------:|:--------:|---------|",
        ]

        for s in scores_sorted:
            f = (fundamentals_map or {}).get(s.ticker)
            ev   = f.ev_ebitda         if f and f.ev_ebitda   is not None else None
            fcfy = f.fcf_yield         if f and f.fcf_yield   is not None else None
            roic = f.roic              if f and f.roic         is not None else None
            base_up = s.dcf.margin_of_safety_base if s.dcf and s.dcf.margin_of_safety_base is not None else None
            bear_m  = s.dcf.bear_mos              if s.dcf and s.dcf.bear_mos  is not None else None

            ev_str   = f"{ev:.1f}x"    if ev   is not None else "—"
            fcfy_str = f"{fcfy:.1f}%"  if fcfy is not None else "—"
            roic_str = f"{roic:.1f}%"  if roic is not None else "—"
            up_str   = (f"+{base_up:.0f}% 🟢" if base_up is not None and base_up > 0
                        else (f"{base_up:.0f}%" if base_up is not None else "—"))
            bear_str = (f"🛡️ +{bear_m:.0f}%" if bear_m is not None and bear_m > 0
                        else (f"{bear_m:.0f}%" if bear_m is not None else "—"))

            star = "⭐" if s.ticker == best_ticker else ""
            vshort = {
                "Strong Candidate": "SC ✅",
                "Potentially Attractive": "PA+ 🟡",
                "Research Further": "RF 🟡",
                "Watchlist": "Watch 🔵",
                "Low Conviction": "Low ⚪",
                "Ignore": "Ignore 🔴",
                "High Quality But Expensive": "Expensive 🟠",
            }.get(s.verdict.value, s.verdict.value[:12])

            lines.append(
                f"| {star} | **{s.ticker}** | {s.final_score:.1f}"
                f" | {ev_str} | {fcfy_str} | {roic_str}"
                f" | {up_str} | {bear_str} | {vshort} |"
            )

        lines.append("")

    return lines


def _generate_tier2_entry_targets(
    ranked_scores: List[CompanyScore],
    fundamentals_map: Dict,
) -> List[str]:
    """
    For PA+ names where the bear-case DCF is negative (Tier 2: base MoS positive,
    bear MoS negative), show the specific price at which each name becomes a
    full-conviction Tier 1 buy. That price is simply the bear-case intrinsic value —
    when price = bear_iv, bear_mos = 0.

    This is the most actionable output for a patient, price-disciplined fund manager.
    """
    tier2 = [
        s for s in ranked_scores
        if s.deployment_tier == "tier2"
        and s.dcf
        and s.dcf.bear_mos is not None
        and s.dcf.bear_iv is not None
        and s.dcf.bear_iv > 0
    ]

    if not tier2:
        return []

    lines = [
        "### 1e. Tier 2 → Full-Conviction Entry Prices",
        "",
        "> These PA+ names have a positive **base-case** margin of safety but a **negative bear-case** MoS.",
        "> The table shows the price at which each name crosses into Tier 1 (bear MoS ≥ 0).",
        "> That price equals the bear-case intrinsic value — the floor scenario already bakes in",
        "> a growth slowdown and multiple compression. Initiating at or below this price means",
        "> **even the pessimistic scenario still pays you**.",
        "",
        "| Ticker | Current Price | Bear IV (Target Entry) | Drop Needed | Base IV | Bear MoS Now | Comment |",
        "|--------|:------------:|:---------------------:|:-----------:|--------:|:------------:|---------|",
    ]

    for s in sorted(tier2, key=lambda s: -(s.dcf.bear_mos or 0)):
        f = (fundamentals_map or {}).get(s.ticker)
        cur = f.current_price if f and f.current_price else None
        bear_iv  = s.dcf.bear_iv
        base_iv  = s.dcf.base_iv
        bear_mos = s.dcf.bear_mos

        if cur and cur > 0:
            drop_pct = (bear_iv - cur) / cur * 100
            drop_str = f"{drop_pct:.0f}%"
        else:
            drop_str = "—"

        cur_str  = f"{fmt_usd(cur)}"     if cur     else "—"
        biv_str  = f"{fmt_usd(bear_iv)}" if bear_iv else "—"
        base_str = f"{fmt_usd(base_iv)}" if base_iv else "—"
        mos_str  = f"{bear_mos:.0f}%"

        if bear_mos >= -10:
            comment = "Close — minor pullback achieves Tier 1"
        elif bear_mos >= -20:
            comment = "Moderate gap — watch for market weakness"
        else:
            comment = "Wide gap — needs significant re-rating"

        lines.append(
            f"| **{s.ticker}** | {cur_str} | {biv_str} | {drop_str}"
            f" | {base_str} | {mos_str} | {comment} |"
        )

    lines += [
        "",
        "> 💡 **How to use:** Set a limit order at or near the Bear IV column price."
        " If the stock reaches that level, the bear-case scenario still yields positive returns"
        " — making it a structurally lower-risk entry than initiating at today's price.",
        "",
    ]
    return lines


def _generate_ranking_table(ranked_scores: List[CompanyScore], fundamentals_map: Dict) -> List[str]:
    """Section 1 opening: the full ranking table and verdict counts."""
    lines = []
    strong   = [s for s in ranked_scores if s.verdict in (Verdict.STRONG_CANDIDATE, Verdict.RESEARCH_FURTHER)]
    attract  = [s for s in ranked_scores if s.verdict == Verdict.POTENTIALLY_ATTRACTIVE]
    expensive= [s for s in ranked_scores if s.verdict == Verdict.HIGH_QUALITY_BUT_EXPENSIVE]
    watchlist= [s for s in ranked_scores if s.verdict == Verdict.WATCHLIST]

    lines += [
        "## 1. Action Summary",
        "",
        "Highest-priority companies from this contract batch, ranked by composite score.",
        "",
        "| # | Ticker | Price | Company | Sector | Score | MoS | Bear | Sig | Verdict |",
        "|---|--------|------:|---------|--------|------:|----:|-----:|----:|---------|",
    ]
    for i, s in enumerate(ranked_scores, 1):
        emoji = VERDICT_EMOJI.get(s.verdict, "⚪")
        f_ctx = (fundamentals_map or {}).get(s.ticker)
        price_str = f"{fmt_usd(f_ctx.current_price)}" if f_ctx and f_ctx.current_price else "—"
        mos_str = "—"
        bear_str = "—"
        is_ignore = s.verdict == Verdict.IGNORE
        is_pa_plus = s.verdict in (Verdict.STRONG_CANDIDATE, Verdict.POTENTIALLY_ATTRACTIVE, Verdict.RESEARCH_FURTHER)
        if s.dcf and s.dcf.margin_of_safety_base is not None:
            mos_val = s.dcf.margin_of_safety_base
            # Suppress positive MoS for Ignore-rated: high MoS on a low-quality name looks
            # like a buy signal but is usually a DCF artifact (e.g. CNC commercial FCF).
            if is_ignore and mos_val > 0:
                mos_str = "—†"
            else:
                mos_str = "+0%" if abs(mos_val) < 0.5 else f"{fmt_pct(mos_val)}"
        if s.dcf and s.dcf.bear_mos is not None:
            bm = s.dcf.bear_mos
            if is_ignore and bm > 0:
                bear_str = "—†"  # same logic: suppress commercial bear MoS artifact
            elif bm > 0 and is_pa_plus:
                bear_str = f"🛡️{fmt_pct(bm)}"
            else:
                bear_str = "+0%" if abs(bm) < 0.5 else f"{fmt_pct(bm)}"
        sig_str = f"{s.signal_strength}/10"
        lines.append(
            f"| {i} | **{s.ticker}** | {price_str} | {s.company_name} | {s.sector.value} "
            f"| **{s.final_score:.1f}** | {mos_str} | {bear_str} | {sig_str} | {emoji} {s.verdict.value} |"
        )

    lines += [
        "",
        "† MoS suppressed for Ignore-rated companies — high MoS on a low-quality name"
        " is usually a DCF artifact (e.g. high FCF yield from non-DoD business lines)."
        " Full DCF detail in Section 2b.",
        "**Bear MoS** = bear-case DCF margin of safety. 🛡️ = positive even in the downside scenario"
        " (downside protection confirmed). Negative = thesis must be right for capital to be safe.",
        "**Sig** = Signal Strength 0–10 (score quality + bear MoS protection + data completeness +"
        " score stability). ≥7 = high conviction, 5–6 = moderate, ≤4 = research required.",
        "",
        "**Signal counts:**",
        f"- 🟢 Strong Candidate / Research Further: **{len(strong)}**",
        f"- 🟡 Potentially Attractive: **{len(attract)}**",
        f"- 🟠 High Quality But Expensive: **{len(expensive)}**",
        f"- 🔵 Watchlist: **{len(watchlist)}**",
        "",
    ]
    return lines


def _generate_concentration_warnings(ranked_scores: List[CompanyScore], fundamentals_map: Dict) -> List[str]:
    """Correlated-cluster concentration and PA+ liquidity warnings."""
    lines = []
    # Group actionable names (PA+ / expensive / Watchlist) by correlated-risk
    # cluster — the same clusters whose caps the sizing table enforces.
    from collections import defaultdict
    actionable = [s for s in ranked_scores if s.verdict in (
        Verdict.STRONG_CANDIDATE, Verdict.POTENTIALLY_ATTRACTIVE, Verdict.RESEARCH_FURTHER,
        Verdict.HIGH_QUALITY_BUT_EXPENSIVE, Verdict.WATCHLIST
    )]
    bucket_names = defaultdict(list)
    for s in actionable:
        cluster = risk_cluster(s) or ("Military Healthcare" if s.sector == Sector.MILITARY_HEALTHCARE else None)
        if cluster:
            bucket_names[cluster].append(s.ticker)
    concentration_notes = []
    for bucket, tickers in bucket_names.items():
        if len(tickers) >= 3:
            concentration_notes.append(
                f"⚠️ **{bucket}**: {', '.join(tickers)} — "
                f"{len(tickers)} companies share this risk factor. "
                "Investing across all represents concentrated exposure to a single macro theme."
            )
        elif len(tickers) == 2:
            concentration_notes.append(
                f"📌 **{bucket}**: {', '.join(tickers)} — correlated risk; "
                "consider sizing as a pair rather than independent positions."
            )
    if concentration_notes:
        lines.append("**Portfolio concentration notes:**")
        for note in concentration_notes:
            lines.append(f"- {note}")
        lines.append("")

    # ── Liquidity warnings for PA+ names ──────────────────────────────────────
    # Flag when a high-conviction name can't absorb meaningful capital.
    # $2M/day threshold: a 1% of portfolio position in a $500K account = $5K,
    # which can be filled in under 30 minutes at $2M/day.
    _LIQUIDITY_THRESHOLD_M = 2.0
    pa_plus_names = [s for s in ranked_scores if s.verdict in (
        Verdict.STRONG_CANDIDATE, Verdict.POTENTIALLY_ATTRACTIVE, Verdict.RESEARCH_FURTHER
    )]
    liquidity_warnings = []
    for s in pa_plus_names:
        f_liq = (fundamentals_map or {}).get(s.ticker)
        if f_liq and f_liq.avg_daily_volume and f_liq.current_price:
            dollar_vol_m = f_liq.avg_daily_volume * f_liq.current_price / 1_000_000
            if dollar_vol_m < _LIQUIDITY_THRESHOLD_M:
                liquidity_warnings.append(
                    f"⚠️ **{s.ticker}** avg daily volume ~${dollar_vol_m:.1f}M — "
                    f"below ${_LIQUIDITY_THRESHOLD_M:.0f}M threshold. "
                    "Limit individual orders to < 5% of daily volume to avoid moving the market."
                )
    if liquidity_warnings:
        lines.append("**Liquidity warnings (PA+ names):**")
        for w in liquidity_warnings:
            lines.append(f"- {w}")
        lines.append("")
    return lines


def _generate_signal_tiers(ranked_scores: List[CompanyScore], fundamentals_map: Dict) -> List[str]:
    """Tier 1 / Tier 2 / Wait for entry lists for capital deployment."""
    lines = []
    # Organize actionable names by conviction level (see deployment_tier()).
    # Not investment advice — organizes signals.
    tier1 = [s.ticker for s in ranked_scores if s.deployment_tier == "tier1"]
    tier2 = [s.ticker for s in ranked_scores if s.deployment_tier == "tier2"]
    # Watchlist with a real base-case discount — quality is the gap, not price
    tier3 = [s.ticker for s in ranked_scores
             if s.verdict == Verdict.WATCHLIST and s.dcf and s.dcf.margin_of_safety_base is not None
             and s.dcf.margin_of_safety_base > 5]
    # Quality is there but the price isn't. Low Conviction/Ignore names that are
    # expensive aren't "waiting for entry" — they're a pass.
    tier4 = [s.ticker for s in ranked_scores
             if s.deployment_tier == "wait"
             or (s.verdict in (Verdict.WATCHLIST, Verdict.HIGH_QUALITY_BUT_EXPENSIVE) and _is_overvalued(s))
             or s.verdict == Verdict.HIGH_QUALITY_BUT_EXPENSIVE]

    if tier1 or tier2 or tier3 or tier4:
        lines.append("**Signal tiers (based on composite score + DCF MoS):**")
        if tier1:
            lines.append(f"- 🟢 **Highest Conviction** — PA+, bear-case MoS ≥ 0: {', '.join(tier1)}")
        if tier2:
            lines.append(f"- 🟡 **Research Priority** — PA+, positive base MoS, tail risk in bear case: {', '.join(tier2)}")
        if tier3:
            lines.append(f"- 🔵 **Monitor** — Watchlist quality with base MoS > 5%: {', '.join(tier3)}")
        if tier4:
            lines.append(f"- ⏳ **Wait for Entry** — quality qualifies, price doesn't: {', '.join(dict.fromkeys(tier4))}")
        lines.append("")

        # Fair-value entry prices: the base-case IV is the price at which the base
        # DCF shows a margin of safety ≥ 0. It is NOT a PA+ trigger — the composite
        # score decides that (see 1c for price-to-upgrade estimates).
        fair_value_rows = []
        for s in ranked_scores:
            if s.verdict not in (Verdict.WATCHLIST, Verdict.HIGH_QUALITY_BUT_EXPENSIVE) and s.deployment_tier != "wait":
                continue
            if not (s.dcf and s.dcf.base_iv and s.dcf.base_iv > 0):
                continue
            f_wt = (fundamentals_map or {}).get(s.ticker)
            cur = f_wt.current_price if f_wt and f_wt.current_price else None
            if cur and cur > s.dcf.base_iv:
                gap_str = f" — {fmt_usd(cur)} now; needs to fall {(cur - s.dcf.base_iv) / cur * 100:.0f}%"
            elif cur:
                gap_str = f" — already {(s.dcf.base_iv - cur) / cur * 100:.0f}% below; the score, not the price, is the gap"
            else:
                gap_str = ""
            fair_value_rows.append(f"**{s.ticker}**: base IV **{fmt_usd(s.dcf.base_iv)}**{gap_str}")
        if fair_value_rows:
            lines.append("**Fair-value entry prices** (base-case DCF intrinsic value — below this the base case shows a margin of safety):")
            for row in fair_value_rows:
                lines.append(f"- {row}")
            lines.append("")

        lines += [
            "> Signal tiers summarize the above signals. Not investment advice.",
            "> Verify all DCF assumptions and 10-K before any capital deployment.",
            "",
        ]
    return lines


def _generate_capital_deployment(
    ranked_scores: List[CompanyScore],
    fundamentals_map: Dict,
    portfolio_size: Optional[float],
) -> List[str]:
    """Position-sizing table, cluster caps and optional portfolio scenario P&L."""
    lines = []
    # Sizes come from apply_allocations(): 6% per Tier 1/Tier 2 name scaled by
    # bear-MoS severity, halved near earnings, with cluster caps enforced.
    deployable_rows = []
    for s in ranked_scores:
        if s.position_size_pct <= 0:
            continue
        f_ds = (fundamentals_map or {}).get(s.ticker)
        b_mos = s.dcf.bear_mos if s.dcf else None
        bear_iv = s.dcf.bear_iv if s.dcf else None
        cur_price = f_ds.current_price if f_ds and f_ds.current_price else None
        tier_label = "🟢 Highest Conviction" if s.deployment_tier == "tier1" else "🟡 Research Priority"
        bmos_str = (f"🛡️ {fmt_pct(b_mos)}" if b_mos >= 0 else f"{fmt_pct(b_mos)}") if b_mos is not None else "—"
        # Entry target: bear IV is the price at which the downside scenario breaks even.
        entry_str = f"{fmt_usd(bear_iv)} (bear IV)" if bear_iv is not None and bear_iv > 0 else "—"
        action_str = f"**{s.action}**" if s.action == "BUY" else s.action
        deployable_rows.append((s.ticker, tier_label, bmos_str, entry_str, action_str,
                                s.position_rationale, s.position_size_pct, cur_price))

    if deployable_rows:
        total_pct = sum(r[6] for r in deployable_rows)
        cash_pct = 100.0 - total_pct

        # If portfolio_size provided, add dollar amount and share count columns
        if portfolio_size and portfolio_size > 0:
            header = "| Ticker | Now | Entry Target | Action | Tier | Bear MoS | Sizing Logic | Weight | $ Amount | Shares |"
            divider = "|--------|----:|-------------:|:------:|------|:--------:|:-------------|-------:|---------:|-------:|"
        else:
            header = "| Ticker | Now | Entry Target | Action | Tier | Bear MoS | Sizing Logic | Weight |"
            divider = "|--------|----:|-------------:|:------:|------|:--------:|:-------------|-------:|"

        lines += [
            "**Position sizing guidance (% of equity portfolio):**",
            "",
            header, divider,
        ]
        for ticker, tier_label, bmos_str, entry_str, action_str, rationale, size_pct, cur_price in deployable_rows:
            price_str = f"{fmt_usd(cur_price)}" if cur_price else "—"
            row = f"| {ticker} | {price_str} | {entry_str} | {action_str} | {tier_label} | {bmos_str} | {rationale} | {size_pct:.1f}% |"
            if portfolio_size and portfolio_size > 0:
                dollar_amt = portfolio_size * size_pct / 100.0
                if cur_price and cur_price > 0:
                    shares_str = f"{int(dollar_amt / cur_price):,}"
                else:
                    shares_str = "—"
                row += f" ${dollar_amt:,.0f} | {shares_str} |"
            lines.append(row)

        weight_str = f"**Actionable weight: {total_pct:.1f}%**"
        cash_str = f"**Hold cash: {cash_pct:.1f}%**"
        if portfolio_size:
            weight_str += f" (${portfolio_size * total_pct / 100:,.0f} of ${portfolio_size:,.0f})"
            cash_str += f" (${portfolio_size * cash_pct / 100:,.0f})"
        lines += ["", f"{weight_str}&nbsp;|&nbsp; {cash_str}", ""]

        # Cluster cap reporting — caps are enforced in apply_allocations()
        cluster_lines = []
        for name, c in RISK_CLUSTERS.items():
            members = [s for s in ranked_scores if s.position_size_pct > 0 and risk_cluster(s) == name]
            if not members:
                continue
            total_c = sum(s.position_size_pct for s in members)
            scaled = any("cluster cap" in s.position_rationale for s in members)
            comp_str = " + ".join(f"{s.ticker} {s.position_size_pct:.1f}%" for s in members)
            flag = "⚠️ scaled down to the cap" if scaled else "✅"
            cluster_lines.append(f"- {name} (cap {c['cap_pct']:.0f}%): {comp_str} = {total_c:.1f}% {flag}")
        if cluster_lines:
            lines.append("Cluster concentration caps:")
            lines += cluster_lines
            lines.append("")

        lines += [
            "> Sizing: 6% max per PA+ name trading below base IV. Scaled by bear-MoS: ≥0% → full, ≥−15% → 75%, "
            "≥−30% → 50%, <−30% → 25%; halved within 21 days of earnings; correlated clusters capped.",
            "> PA+ names at or above base-case intrinsic value get no allocation (⏳ Wait for Entry).",
            "> High cash weight is correct discipline when conviction names are scarce — avoid forcing capital into inferior positions.",
            "> This is a sizing framework, not investment advice. Verify 10-K before any capital deployment.",
            "",
        ]

    # ── Portfolio scenario P&L (when portfolio_size is set) ──────────────────
    if portfolio_size and portfolio_size > 0 and deployable_rows:
        bear_total = 0.0
        base_total = 0.0
        bull_total = 0.0
        pnl_rows   = []
        for ticker, _, _, _, _, _, size_pct, cur_price in deployable_rows:
            s_pnl = next((s for s in ranked_scores if s.ticker == ticker), None)
            if not s_pnl or not s_pnl.dcf:
                continue
            dollar_alloc = portfolio_size * size_pct / 100.0
            bear_iv  = s_pnl.dcf.bear_iv
            bear_mos = s_pnl.dcf.bear_mos
            base_mos = s_pnl.dcf.margin_of_safety_base
            bull_mos = s_pnl.dcf.bull_mos
            if cur_price and cur_price > 0:
                bear_pnl = dollar_alloc * (bear_mos / 100.0) if bear_mos is not None else None
                base_pnl = dollar_alloc * (base_mos / 100.0) if base_mos is not None else None
                bull_pnl = dollar_alloc * (bull_mos / 100.0) if bull_mos is not None else None
                pnl_rows.append((ticker, dollar_alloc, bear_pnl, base_pnl, bull_pnl, bear_mos, base_mos, bull_mos))
                if bear_pnl is not None:
                    bear_total += bear_pnl
                if base_pnl is not None:
                    base_total += base_pnl
                if bull_pnl is not None:
                    bull_total += bull_pnl

        if pnl_rows:
            lines += [
                "**Portfolio Scenario Analysis** *(based on DCF intrinsic values)*",
                "",
                "> Shows estimated portfolio-level P&L if prices converge to DCF intrinsic values.",
                "> Not a return forecast — reflects where our model says fair value is today.",
                "",
                "| Ticker | Allocation | 🐻 Bear P&L | 📊 Base P&L | 🐂 Bull P&L |",
                "|--------|----------:|:-----------:|:-----------:|:-----------:|",
            ]
            for ticker, alloc, bear_pnl, base_pnl, bull_pnl, bm, bam, bum in pnl_rows:
                def _pnl_fmt(pnl, mos):
                    if pnl is None or mos is None:
                        return "—"
                    sign = "+" if pnl >= 0 else ""
                    return f"{sign}${pnl:,.0f} ({sign}{mos:.0f}%)"
                lines.append(
                    f"| {ticker} | ${alloc:,.0f}"
                    f" | {_pnl_fmt(bear_pnl, bm)}"
                    f" | {_pnl_fmt(base_pnl, bam)}"
                    f" | {_pnl_fmt(bull_pnl, bum)} |"
                )
            # Totals row
            base_pct_total = base_total / portfolio_size * 100
            bear_pct_total = bear_total / portfolio_size * 100
            bull_pct_total = bull_total / portfolio_size * 100
            lines.append(
                f"| **Total** | **${portfolio_size * total_pct / 100:,.0f}** (deployed)"
                f" | **{'+' if bear_total >= 0 else ''}${bear_total:,.0f} ({bear_pct_total:+.1f}% port)**"
                f" | **{'+' if base_total >= 0 else ''}${base_total:,.0f} ({base_pct_total:+.1f}% port)**"
                f" | **{'+' if bull_total >= 0 else ''}${bull_total:,.0f} ({bull_pct_total:+.1f}% port)** |"
            )
            lines += ["", ""]
    return lines
