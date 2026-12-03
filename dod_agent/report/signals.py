"""Per-company judgments: signal strength, data grade, checklist, thesis checks and price targets."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from dod_agent.config import SCORE_WEIGHTS, VERDICT_THRESHOLDS
from dod_agent.models import CompanyScore, MacroContext, Sector
from dod_agent.report.formatting import fmt_pct, fmt_usd
from dod_agent.report.sizing import _iv_at, apply_allocations

CURATED_STALE_DAYS = 180  # curated overlay entries older than this are flagged for review


def curated_age_days(f) -> Optional[int]:
    """Days since the company's curated overlay entry was last reviewed (None if no entry)."""
    as_of = getattr(f, "curated_as_of", None) if f else None
    if not as_of:
        return None
    try:
        return (datetime.now().date() - datetime.strptime(as_of, "%Y-%m-%d").date()).days
    except ValueError:
        return None


def _data_confidence_grade(pct: float) -> tuple[str, str]:
    """Return (letter_grade, emoji) for a data completeness percentage."""
    if pct >= 90:
        return "A", "✅"
    if pct >= 75:
        return "B", "✅"
    if pct >= 60:
        return "C", "⚠️"
    if pct >= 50:
        return "D", "⚠️"
    return "F", "❌"


def _compute_conviction_score(
    s: CompanyScore,
    f,
    score_history: dict = None,
    with_breakdown: bool = False,
):
    """
    Compute a 0–10 Signal Strength score that answers: "How much should I trust
    this signal before deploying capital?"

    Components:
      0–3 pts: Composite score position relative to PA+ threshold
      0–3 pts: Bear-case margin of safety (downside protection quality)
      0–2 pts: Data completeness (grade A/B vs. C/D/F)
      0–1 pt : Score stability across multiple runs
      0–1 pt : No data validation red flags

    Returns (score_int, label), or (score_int, label, breakdown) with with_breakdown=True.
    """
    pts = 0
    parts = []

    # ── Component 1: composite score relative to PA+ threshold (68) ──────────
    fs = s.final_score
    if fs >= 75:
        pts += 3
        parts.append("score ≥75 (+3)")
    elif fs >= 68:
        pts += 2
        parts.append("score ≥68 (+2)")
    elif fs >= 63:
        pts += 1
        parts.append("score ≥63 (+1)")
    else:
        parts.append("score <63 (+0)")

    # ── Component 2: bear-case MoS ──────────────────────────────────────────
    bm = s.dcf.bear_mos if s.dcf else None
    if bm is None:
        parts.append("no bear IV (+0)")
    elif bm >= 5:
        pts += 3
        parts.append(f"bear MoS {fmt_pct(bm)} (+3)")
    elif bm >= 0:
        pts += 2
        parts.append(f"bear MoS {fmt_pct(bm)} (+2)")
    elif bm >= -15:
        pts += 1
        parts.append(f"bear MoS {fmt_pct(bm)} (+1)")
    else:
        parts.append(f"bear MoS {fmt_pct(bm)} (+0)")

    # ── Component 3: data completeness ───────────────────────────────────────
    pct = getattr(s, "data_completeness_pct", 0.0) or 0.0
    grade, _ = _data_confidence_grade(pct)
    if grade in ("A",):
        pts += 2
        parts.append("data A (+2)")
    elif grade in ("B",):
        pts += 1
        parts.append("data B (+1)")
    else:
        parts.append(f"data {grade} (+0)")

    # ── Component 4: score stability ─────────────────────────────────────────
    hist = (score_history or {}).get(s.ticker, [])
    hist_scores = [h["score"] for h in hist if "score" in h]
    if len(hist_scores) >= 3:
        spread = max(hist_scores) - min(hist_scores)
        if spread <= 3:
            pts += 1
            parts.append(f"stable ({spread:.1f}pt spread, +1)")
        else:
            parts.append(f"volatile ({spread:.1f}pt spread, +0)")
    else:
        parts.append("history <3 runs (+0)")

    # ── Component 5: no data validation flags ─────────────────────────────────
    data_flags = [fl for fl in (s.red_flags or []) if "data check" in fl.lower()]
    if not data_flags:
        pts += 1
        parts.append("no data flags (+1)")
    else:
        parts.append(f"{len(data_flags)} data flag(s) (+0)")

    # ── Label ────────────────────────────────────────────────────────────────
    if pts >= 9:
        label = "Maximum conviction — deploy full sizing"
    elif pts >= 7:
        label = "High conviction — normal sizing"
    elif pts >= 5:
        label = "Moderate — start at 50%, watch for confirmation"
    elif pts >= 3:
        label = "Low — research priority, not yet actionable"
    else:
        label = "Insufficient — data gaps or model uncertainty too high"

    if with_breakdown:
        return pts, label, " · ".join(parts)
    return pts, label


def _score_trend(ticker: str, current_score: float, history: dict) -> str:
    """Return a trend arrow based on rolling history: ↑ / ↓ / → / (empty)."""
    entries = (history or {}).get(ticker, [])
    if len(entries) < 3:
        return ""
    # Use last 3 entries (not including the current run, which isn't in history yet)
    recent = [e["score"] for e in entries[-3:]]
    avg_old = sum(recent[:2]) / 2
    avg_new = recent[-1]
    if avg_new - avg_old >= 1.0:
        return " ↑"
    elif avg_old - avg_new >= 1.0:
        return " ↓"
    return " →"


def _what_would_change(
    s: CompanyScore,
    f,
    macro: Optional[MacroContext] = None,
) -> List[str]:
    """
    'What would change my mind' analysis for a single PA+ company.

    Computes component fragility (which component needs the smallest absolute
    drop in raw score to flip the verdict from PA+ to Watchlist), then
    maps the most fragile components to specific real-world scenarios.

    PA+ threshold = 68. Points to flip = final_score − 68.
    Component raw-score drop to flip = (points_to_flip) / weight.
    """
    PA_PLUS_FLOOR  = VERDICT_THRESHOLDS["potentially_attractive"]
    points_to_flip = s.final_score - PA_PLUS_FLOOR
    w = SCORE_WEIGHTS

    weights = {
        "Buffett Quality": (s.buffett_quality.raw,    w["buffett_quality"]),
        "Graham Value":    (s.graham_value.raw,       w["graham_value"]),
        "DoD Stability":   (s.dod_stability.raw,      w["dod_stability"]),
        "Management":      (s.management.raw,         w["management"]),
        "Contract Catalyst":(s.contract_catalyst.raw, w["contract_catalyst"]),
        "Balance Sheet":   (s.balance_sheet.raw,      w["balance_sheet"]),
    }

    rows = []
    for comp_name, (raw, wt) in weights.items():
        raw_drop_needed = points_to_flip / wt  # how many raw pts this component must drop
        rows.append((comp_name, raw, wt, raw_drop_needed))

    # A component can only flip the verdict on its own if it has that many raw points
    # to lose (raw scores floor at 0). Achievable components first, most fragile first.
    rows.sort(key=lambda r: (r[3] > r[1], r[3]))

    lines = [
        "#### What Would Change My Mind",
        "",
        f"*Current score: **{s.final_score:.1f}** — needs to drop **{points_to_flip:.1f} pts** to fall below PA+ threshold ({PA_PLUS_FLOOR:.0f}).*",
        "",
        "| Component | Raw Score | Weight | Drop Needed (alone) | Would Need to Reach | Fragility |",
        "|-----------|----------:|-------:|--------------------:|--------------------:|:---------:|",
    ]
    for comp_name, raw, wt, drop_needed in rows:
        if drop_needed > raw:
            fragility, target = "⚪ Can't flip alone", "below 0"
        else:
            fragility = (
                "🔴 Critical" if drop_needed <= 10 else
                "🟡 Moderate" if drop_needed <= 20 else
                "🟢 Resilient"
            )
            target = f"{raw - drop_needed:.0f}"
        lines.append(
            f"| {comp_name} | {raw:.0f} | {wt*100:.0f}% | −{drop_needed:.1f} pts | {target} | {fragility} |"
        )
    lines.append("")

    # ── Scenario narratives for the most fragile achievable components ───────
    doge_note = (" DOGE / efficiency-driven budget cuts are the main tail risk here."
                 if s.sector in (Sector.AI_DATA_SOFTWARE, Sector.CLOUD_IT_SERVICES, Sector.CONSULTING_SERVICES)
                 else "")
    scenarios = []
    for comp_name, raw, _wt, drop_needed in [r for r in rows if r[3] <= r[1]][:3]:
        frm, to = f"{raw:.0f}", f"{raw - drop_needed:.0f}"
        if comp_name == "Graham Value":
            expansion_price = _estimate_graham_expansion_price(s, f) if f else None
            if expansion_price and f and f.current_price:
                pct_rise = (expansion_price / f.current_price - 1) * 100
                scenarios.append(
                    f"📈 **Multiple expansion**: a rally to ~{fmt_usd(expansion_price)} "
                    f"(+{pct_rise:.0f}% from {fmt_usd(f.current_price)}) with unchanged earnings would cut "
                    f"Graham Value from {frm} to ~{to} and flip the verdict to Watchlist. "
                    "Don't chase momentum; set a maximum entry price."
                )
            else:
                scenarios.append(
                    f"📈 **Multiple expansion**: a price run-up without earnings growth would have to cut "
                    f"Graham Value from {frm} to {to}; no rally of up to 150% gets there on price alone."
                )
        elif comp_name == "DoD Stability":
            dod = f.dod_revenue_pct if f and f.dod_revenue_pct else None
            dod_note = f" (DoD revenue is {dod:.0f}% today)" if dod else ""
            scenarios.append(
                f"🏛️ **Government franchise erodes**: DoD Stability would have to fall from {frm} to {to} — "
                f"losing sole-source positions, long-dated awards, backlog cover or DoD revenue share{dod_note}. "
                f"Watch recompete results and quarterly book-to-bill.{doge_note}"
            )
        elif comp_name == "Buffett Quality":
            fcf = f.free_cash_flow_margin if f and f.free_cash_flow_margin else None
            roic = f.roic if f and f.roic else None
            now = ", ".join(x for x in [f"FCF margin {fcf:.1f}%" if fcf else "", f"ROIC {roic:.1f}%" if roic else ""] if x)
            scenarios.append(
                f"⚠️ **Quality deterioration**: Buffett Quality would have to fall from {frm} to {to}"
                + (f" (today: {now})" if now else "")
                + ". That takes a broad decline — margins, ROIC and the earnings record together — "
                "not one weak quarter. Confirm a trend over two consecutive quarters before acting."
            )
        elif comp_name == "Management":
            scenarios.append(
                f"👔 **Capital-allocation slip**: Management would have to fall from {frm} to {to} — e.g. a "
                "large dilutive acquisition or equity raise, ROIC falling, or heavy insider selling."
            )
        elif comp_name == "Balance Sheet":
            de = f.debt_equity if f and f.debt_equity else None
            de_note = f" (D/E {de:.1f}× today)" if de else ""
            scenarios.append(
                f"🏦 **Balance-sheet deterioration**: Balance Sheet would have to fall from {frm} to {to} — "
                f"a debt-funded deal{de_note}, interest coverage below 3×, or liquidity tightening."
            )
        elif comp_name == "Contract Catalyst":
            scenarios.append(
                f"📋 **Award flow stalls**: Contract Catalyst would have to fall from {frm} to {to} — "
                "this run's awards being small, unfunded or short-dated relative to the company. "
                "Re-check after the next run's contract window."
            )
    if not [r for r in rows if r[3] <= r[1]]:
        scenarios.append(
            "🧱 **No single component can flip the verdict on its own** — it would take "
            "deterioration across several components at once."
        )

    # DCF bear MoS scenario (always worth including for PA+ names)
    if s.dcf and s.dcf.bear_mos is not None and macro and macro.rate_delta_pp is not None:
        from dod_agent.dcf import rate_rise_to_break
        if s.dcf.bear_mos >= 0:
            # Exact: smallest discount-rate rise at which the bear IV meets the price.
            rate_to_break = rate_rise_to_break(getattr(s.dcf, "params", None), "bear")
            # DCF rates are relative to the baseline Rf; any move already in the live
            # yield is part of the gap.
            if rate_to_break is not None:
                total_yield = macro.dcf_baseline_rf + rate_to_break
                scenarios.append(
                    f"📈 **Rate spike**: Bear MoS is currently 🛡️ {fmt_pct(s.dcf.bear_mos)}. "
                    f"A discount-rate rise of +{rate_to_break:.2f}pp (10-yr ≈ {total_yield:.2f}%) "
                    f"would erase the bear-case downside protection. "
                    "If yields approach this level, reduce to 75% sizing and re-run."
                )
        elif s.dcf.bear_mos < -10:
            scenarios.append(
                f"⚠️ **Rate sensitivity**: Bear MoS is {s.dcf.bear_mos:.0f}%. At current rates "
                f"({(macro.ten_year_yield or 4.5):.2f}%), the bear case already implies capital loss. "
                "A further +50bps in 10-yr yield makes the bear IV meaningfully worse. "
                "Keep to 50% sizing until bear MoS improves."
            )

    if scenarios:
        lines += [
            "**Thesis-break scenarios (in order of fragility):**",
            "",
        ]
        for sc in scenarios:
            lines.append(f"> {sc}")
        lines.append("")

    lines += [
        "> *Exit rule: if a scenario above materializes AND the PA+ verdict flips to Watchlist on the*",
        "> *next live run, execute the REDUCE signal from the Changes Since Last Run section.*",
        "",
    ]
    return lines


PA_PLUS_VERDICT_VALUES = {"Strong Candidate", "Research Further", "Potentially Attractive"}


def assess_position(pos: dict, s: Optional[CompanyScore]) -> tuple[str, Optional[str]]:
    """
    Thesis-intact check for one held position (an entry from data/portfolio.json)
    against this run's score. Shared by the console portfolio review and the
    report's Portfolio Review section so the two can never disagree.

    Returns (status_label, alert_text). alert_text is None when no action is needed.
    """
    if s is None:
        return "— not in this run", None
    t_verd  = pos.get("thesis_verdict", "")
    t_score = pos.get("thesis_score")
    t_bear  = pos.get("thesis_bear_mos")
    cur_v    = s.verdict.value
    cur_bear = s.dcf.bear_mos if s.dcf else None
    was_pa   = t_verd in PA_PLUS_VERDICT_VALUES
    now_pa   = cur_v in PA_PLUS_VERDICT_VALUES
    # Only losing downside protection is a warning; a negative → positive flip is an improvement.
    bear_lost = t_bear is not None and cur_bear is not None and t_bear > 0 and cur_bear < 0
    if was_pa and cur_v == "Ignore":
        return "🔴 SELL — verdict collapsed", "verdict collapsed from PA+ to Ignore — thesis broken; exit."
    if was_pa and not now_pa:
        return f"🟠 REDUCE — now {cur_v}", f"downgraded from PA+ to {cur_v} — trim to half; re-evaluate next run."
    if bear_lost and was_pa:
        return "⚠️ REVIEW — bear-case shield lost", (
            f"bear MoS fell {t_bear:+.0f}% → {cur_bear:+.0f}% — downside protection gone; re-examine the thesis."
        )
    if t_score is not None and s.final_score < t_score - 3:
        drop = t_score - s.final_score
        return f"⚠️ WATCH — score −{drop:.1f}", f"score has declined {drop:.1f} pts since entry."
    return "✅ Thesis intact", None


def _shield_at_live_rate(s: CompanyScore, f, delta_pp: float) -> str:
    """One-line verdict: does the bear IV still cover the price at the live rate?"""
    bear_adj = _iv_at(s, "bear", wacc_delta=delta_pp)
    cur = f.current_price if f else None
    if bear_adj is None or not cur:
        return "Verify bear IV holds at current rates."
    if bear_adj >= cur:
        return f"Bear IV at the live rate {fmt_usd(bear_adj)} ≥ {fmt_usd(cur)} — shield intact."
    return f"Bear IV at the live rate {fmt_usd(bear_adj)} < {fmt_usd(cur)} — no bear-case shield at today's rates."


def _conviction_checklist(
    s: CompanyScore,
    f,
    size_pct: float,
    macro: Optional[MacroContext] = None,
) -> List[str]:
    """
    Generate a pre-deployment conviction checklist for a single PA+ company.
    Returns markdown lines including a header, a table, and a pass/fail verdict.

    Five checks run in this order:
    1. Earnings timing — is the stock within the pre-earnings binary-event window?
    2. Street consensus — is the Street aligned or sharply contra our thesis?
    3. Price positioning — is the stock near its 52-week high (chasing) or washed out?
    4. Insider activity — are insiders net buyers or net sellers over the past 6 months?
    5. Macro rate check — is the live 10-yr yield within 1pp of DCF baseline Rf?
    """
    from datetime import datetime as _dt4

    checks = []
    warnings = 0

    # ── 1. Earnings timing ─────────────────────────────────────────────────────
    if f and getattr(f, "next_earnings_date", None):
        try:
            days_out = (_dt4.strptime(f.next_earnings_date, "%Y-%m-%d") - _dt4.now()).days
            if days_out <= 0:
                status, detail = "✅", "Earnings have passed — full-size position permitted"
            elif days_out <= 7:
                status, detail = "❌", f"Earnings in **{days_out}d** — binary risk, hold off until post-report"
                warnings += 2  # hard block
            elif days_out <= 21:
                status, detail = "⚠️", f"Earnings in **{days_out}d** — position **auto-halved to {size_pct:.1f}%** (earnings risk window)"
                warnings += 1
            else:
                status, detail = "✅", f"Next earnings: {f.next_earnings_date} ({days_out}d) — clear of binary event window"
        except Exception:
            status, detail = "—", f"Earnings date: {f.next_earnings_date} (could not parse)"
    else:
        status, detail = "—", "Earnings date unavailable — verify before sizing"

    checks.append(("Earnings timing", status, detail))

    # ── 2. Street consensus ────────────────────────────────────────────────────
    if f and f.analyst_recommendation and f.analyst_count:
        rec = f.analyst_recommendation.lower()
        n   = f.analyst_count
        tgt_str = f" · target {fmt_usd(f.analyst_target_price)} ({f.upside_to_target:+.0f}%)" if f.analyst_target_price and f.upside_to_target else ""
        if rec in ("strong_buy", "buy"):
            status, detail = "✅", f"**{rec}** consensus ({n} analysts){tgt_str} — Street aligned with our thesis"
        elif rec in ("hold", "neutral"):
            status, detail = "⚠️", f"**hold** consensus ({n} analysts){tgt_str} — Street cautious; our model is more bullish (contrarian opportunity if thesis holds)"
            warnings += 1
        else:
            status, detail = "⚠️", f"**{rec}** consensus ({n} analysts){tgt_str} — bearish Street vs. our PA+ rating; verify thesis is sound before sizing up"
            warnings += 1
    else:
        status, detail = "—", "No analyst consensus data — check manually before deploying"

    checks.append(("Street consensus", status, detail))

    # ── 3. Price positioning (vs 52-week range) ────────────────────────────────
    if f and f.pct_off_52w_high is not None:
        off = f.pct_off_52w_high  # negative = below 52w high
        range_str = ""
        if f.price_52w_low and f.price_52w_high and f.current_price:
            rng = f.price_52w_high - f.price_52w_low
            if rng > 0:
                pct_from_low = (f.current_price - f.price_52w_low) / rng * 100
                range_str = f" · {pct_from_low:.0f}% from 52w low"
        if off <= -25:
            status, detail = "✅", f"{off:+.0f}% off 52-week high{range_str} — significant pullback, not chasing"
        elif off <= -10:
            status, detail = "✅", f"{off:+.0f}% off 52-week high{range_str} — reasonable pullback, fair entry"
        elif off <= -3:
            status, detail = "⚠️", f"{off:+.0f}% off 52-week high{range_str} — near highs; consider waiting for a 5–10% pullback"
            warnings += 1
        else:
            status, detail = "⚠️", f"At or near **52-week high** ({off:+.0f}%){range_str} — entering at all-time highs; position sizing discipline is critical"
            warnings += 1
    else:
        status, detail = "—", "52-week range data unavailable"

    checks.append(("Price positioning", status, detail))

    # ── 4. Insider activity ────────────────────────────────────────────────────
    if f and getattr(f, "insider_net_pct_6m", None) is not None:
        ins_pct = f.insider_net_pct_6m * 100
        if ins_pct >= 10:
            status, detail = "✅", f"Net insider **buying** (+{ins_pct:.0f}% of held shares, 6m) — management aligned with thesis"
        elif ins_pct <= -40:
            status, detail = "❌", f"Heavy insider **selling** ({ins_pct:.0f}% of held shares, 6m) — significant insider distribution; re-examine thesis"
            warnings += 2
        elif ins_pct <= -20:
            status, detail = "⚠️", f"Net insider **selling** ({ins_pct:.0f}% of held shares, 6m) — warrants scrutiny (could be planned selling, but verify)"
            warnings += 1
        else:
            status, detail = "✅", f"Insider activity neutral ({ins_pct:+.0f}% net, 6m) — no clear signal"
    else:
        status, detail = "—", "Insider transaction data unavailable — check SEC Form 4 filings"

    checks.append(("Insider activity", status, detail))

    # ── 5. Macro rate environment ──────────────────────────────────────────────
    if macro and macro.ten_year_yield is not None and macro.rate_delta_pp is not None:
        delta = macro.rate_delta_pp
        impact = macro.iv_impact_pct or 0.0
        if abs(delta) < 0.5:
            status, detail = "✅", f"10-yr yield {macro.ten_year_yield:.2f}% ≈ DCF baseline ({delta:+.2f}pp) — IVs valid as shown"
        elif delta > 0:
            status, detail = "⚠️", (
                f"10-yr yield {macro.ten_year_yield:.2f}% is **{delta:+.2f}pp above DCF baseline** — "
                f"rate-adjusted IVs are ~{abs(impact):.1f}% lower than shown. "
                + _shield_at_live_rate(s, f, delta)
            )
            if abs(impact) >= 5:
                warnings += 1
        else:
            status, detail = "✅", (
                f"10-yr yield {macro.ten_year_yield:.2f}% is **{delta:.2f}pp below DCF baseline** — "
                f"IVs are ~{abs(impact):.1f}% higher than baseline; favorable rate environment"
            )
    else:
        status, detail = "—", "Rate data unavailable — fetch live (^TNX) before deploying capital"

    checks.append(("Macro rate check", status, detail))

    # ── 6. Data confidence ─────────────────────────────────────────────────────
    pct = getattr(s, "data_completeness_pct", None)
    if pct is not None:
        grade, _ = _data_confidence_grade(pct)
        if pct >= 75:
            status, detail = "✅", f"Data completeness **{pct:.0f}%** (grade {grade}) — key metrics fully populated"
        elif pct >= 60:
            status, detail = "⚠️", (
                f"Data completeness **{pct:.0f}%** (grade {grade}) — some key fields missing. "
                "Score could be off by ±3–5 pts; verify missing fundamentals before sizing up."
            )
            warnings += 1
        elif pct >= 50:
            status, detail = "⚠️", (
                f"Data completeness **{pct:.0f}%** (grade {grade}) — multiple key fields missing. "
                "Treat score as directional only. Confirm via 10-K before deploying."
            )
            warnings += 1
        else:
            status, detail = "❌", (
                f"Data completeness **{pct:.0f}%** (grade {grade}) — too many data gaps. "
                "Score confidence is too low for capital deployment. "
                "Add fundamentals to `data/mock_fundamentals.json` first."
            )
            warnings += 2
    else:
        status, detail = "—", "Data completeness unknown"

    age = curated_age_days(f)
    if age is not None and age > CURATED_STALE_DAYS:
        detail += (f" Curated DoD %/backlog/moat last reviewed {f.curated_as_of} ({age}d ago) — "
                   "re-check against the latest 10-K.")
        if status == "✅":
            status = "⚠️"
            warnings += 1
    checks.append(("Data confidence", status, detail))

    # ── Render ─────────────────────────────────────────────────────────────────
    lines = [
        "#### Pre-Deployment Checklist",
        "",
        "| Check | Status | Detail |",
        "|-------|:------:|--------|",
    ]
    for label, st, det in checks:
        lines.append(f"| {label} | {st} | {det} |")
    lines.append("")

    fails    = sum(1 for _, st, _ in checks if st == "❌")
    unknown  = [label for label, st, _ in checks if st == "—"]
    hard_go  = fails == 0 and warnings == 0 and not unknown
    soft_go  = fails == 0 and (warnings > 0 or unknown)

    if size_pct <= 0 and getattr(s, "deployment_tier", "") == "unvalued":
        lines.append(
            "**🔍 Not Deployable — No Valuation** — the DCF lacks inputs, so the sizing framework "
            "allocates 0% until a margin of safety can be estimated."
        )
    elif size_pct <= 0:
        lines.append(
            "**⏳ Not Deployable at This Price** — the checks above are for reference; the price "
            "is at or above base-case intrinsic value, so the sizing framework allocates 0%."
        )
    elif hard_go:
        lines.append(
            f"**✅ Ready to Deploy** — All checks clear. "
            f"Execute at up to **{size_pct:.1f}%** per Capital Deployment guidance."
        )
    elif soft_go:
        parts = []
        if warnings:
            parts.append(f"{warnings} caution(s) flagged")
        if unknown:
            parts.append(f"{len(unknown)} check(s) could not be run ({', '.join(unknown).lower()})")
        lines.append(
            f"**⚠️ Conditional Deploy** — {'; '.join(parts)}. "
            f"Resolve or verify these manually before executing. If comfortable, proceed at "
            f"**{size_pct:.1f}%** (or reduce 50% until resolved)."
        )
    else:
        lines.append(
            f"**❌ Hold — Do Not Deploy** — {fails} blocking issue(s). "
            "Resolve flagged items before initiating position."
        )

    lines.append("")
    return lines


def _graham_raw_at_price(f, mult: float) -> Optional[float]:
    """
    Graham Value raw score if the share price were `mult` × today's, holding the
    business (EPS, FCF, book value, dividend, EBITDA, net debt) constant.
    """
    from dod_agent.scoring import score_graham_value

    f_dict = {field: getattr(f, field, None) for field in f.__dataclass_fields__}
    # Earnings, book and FCF per share are unchanged, so price multiples scale
    # with price and yields scale inversely.
    if f.pe_ratio is not None and f.pe_ratio > 0:
        f_dict["pe_ratio"] = f.pe_ratio * mult
    if f.forward_pe is not None and f.forward_pe > 0:
        f_dict["forward_pe"] = f.forward_pe * mult
    if f.price_to_book is not None and f.price_to_book > 0:
        f_dict["price_to_book"] = f.price_to_book * mult
    if f.fcf_yield is not None and f.fcf_yield > 0:
        f_dict["fcf_yield"] = f.fcf_yield / mult
    if f.dividend_yield is not None and f.dividend_yield > 0:
        f_dict["dividend_yield"] = f.dividend_yield / mult
    # EV = equity + net debt: only the equity portion moves with the share price.
    if f.ev_ebitda is not None and f.ev_ebitda > 0:
        mc, nd = f.market_cap_millions, f.net_debt_millions
        if mc and mc > 0 and nd is not None and mc + nd > 0:
            f_dict["ev_ebitda"] = f.ev_ebitda * (mc * mult + nd) / (mc + nd)
        else:
            f_dict["ev_ebitda"] = f.ev_ebitda * mult
    try:
        raw, _, _ = score_graham_value(f.__class__(**f_dict))
        return raw
    except Exception:
        return None


def _score_cap_applied(s: CompanyScore) -> bool:
    """True when a hard cap (DoD concentration, balance sheet) fixed the final score."""
    return any("score capped at" in fl.lower() for fl in (s.red_flags or []))


def _estimate_graham_upgrade_price(s: CompanyScore, f) -> Optional[tuple[float, float]]:
    """
    For a Watchlist name, estimate the stock price at which its score would cross the
    PA+ threshold. Only Graham Value is price-sensitive in the short run. Scans
    price drops of 1–50%. Returns (target_price, projected_score), or None when no
    drop in that range gets there (quality components are the bottleneck, or a
    hard score cap makes PA+ unreachable).
    """
    threshold = VERDICT_THRESHOLDS["potentially_attractive"]
    weight = SCORE_WEIGHTS["graham_value"]

    if f is None or f.current_price is None or f.current_price <= 0:
        return None
    if _score_cap_applied(s):
        return None

    score_gap = threshold - s.final_score
    if score_gap <= 0:
        return None
    if score_gap / weight > 100 - s.graham_value.raw:  # can't gain that much from Graham alone
        return None

    for mult_100 in range(99, 49, -1):
        mult = mult_100 / 100.0
        new_raw = _graham_raw_at_price(f, mult)
        if new_raw is None:
            continue
        projected = s.final_score + (new_raw - s.graham_value.raw) * weight
        if projected >= threshold:
            return f.current_price * mult, projected
    return None


def _estimate_graham_expansion_price(s: CompanyScore, f) -> Optional[float]:
    """
    For a PA+ name, estimate the stock price at which a rally would compress
    Graham Value enough to flip the verdict below the PA+ threshold. Mirrors
    _estimate_graham_upgrade_price but scans upward (1–150% rally).
    """
    threshold = VERDICT_THRESHOLDS["potentially_attractive"]
    weight = SCORE_WEIGHTS["graham_value"]

    if f is None or f.current_price is None or f.current_price <= 0:
        return None
    if s.final_score - threshold <= 0:
        return None

    for mult_100 in range(101, 251):
        mult = mult_100 / 100.0
        new_raw = _graham_raw_at_price(f, mult)
        if new_raw is None:
            continue
        projected = s.final_score + (new_raw - s.graham_value.raw) * weight
        if projected < threshold:
            return f.current_price * mult
    return None


def annotate_scores(
    ranked_scores: List[CompanyScore],
    fundamentals_map: Optional[Dict] = None,
    score_history: Optional[Dict] = None,
) -> None:
    """
    Store the authoritative Signal Strength (history-aware) and capital-deployment
    guidance on each CompanyScore, so the console, JSON/CSV exports, --brief and
    every report section read the same values instead of recomputing them (or
    showing the dataclass defaults). Idempotent.
    """
    for s in ranked_scores:
        f_ctx = (fundamentals_map or {}).get(s.ticker)
        s.signal_strength, _, s.signal_breakdown = _compute_conviction_score(
            s, f_ctx, score_history or {}, with_breakdown=True)
    apply_allocations(ranked_scores, fundamentals_map)
