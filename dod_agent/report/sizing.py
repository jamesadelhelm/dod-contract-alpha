"""Capital deployment: tiers, actions, position sizes and correlated-cluster caps."""

from __future__ import annotations

from typing import Dict, List, Optional

from dod_agent.models import CompanyScore, Sector, Verdict

PA_PLUS = {Verdict.STRONG_CANDIDATE, Verdict.POTENTIALLY_ATTRACTIVE, Verdict.RESEARCH_FURTHER}


_BASE_POSITION_PCT = 6.0  # full-conviction PA+ max per name


# Correlated-risk clusters. Membership is by sector, plus explicit tickers whose
# sector label can drift run to run with contract-description wording.
RISK_CLUSTERS = {
    "Federal IT / Consulting (DOGE risk)": {
        "cap_pct": 10.0,
        "sectors": {Sector.AI_DATA_SOFTWARE, Sector.CLOUD_IT_SERVICES, Sector.CONSULTING_SERVICES},
        "tickers": {"BAH", "LDOS", "SAIC", "ACN", "CACI", "AMTM", "PLTR", "PSN"},
    },
    "Defense Primes / Aerospace / Shipbuilding": {
        "cap_pct": 15.0,
        "sectors": {Sector.AEROSPACE, Sector.TRADITIONAL_DEFENSE_PRIME, Sector.SHIPBUILDING},
        "tickers": {"LMT", "NOC", "GD", "GE", "TXT", "RTX", "BA", "HII", "LHX", "AVAV"},
    },
}


def risk_cluster(s: CompanyScore) -> Optional[str]:
    """Name of the correlated-risk cluster this company belongs to, if any."""
    for name, c in RISK_CLUSTERS.items():
        if s.ticker in c["tickers"] or s.sector in c["sectors"]:
            return name
    return None


def _is_pa_plus(s: CompanyScore) -> bool:
    return s.verdict in PA_PLUS


def _is_overvalued(s: CompanyScore) -> bool:
    """True when scoring raised the post-DCF overvaluation flag (base MoS < −30%)."""
    return any("overvalued at" in fl.lower() or "dcf:" in fl.lower() for fl in (s.red_flags or []))


def _iv_at(s: CompanyScore, scenario: str = "base", wacc_delta: float = 0.0, tg_delta: float = 0.0) -> Optional[float]:
    """This company's DCF intrinsic value re-run under shifted assumptions (dcf.revalue)."""
    from dod_agent.dcf import revalue
    params = getattr(s.dcf, "params", None) if s.dcf else None
    return revalue(params, scenario, wacc_delta=wacc_delta, tg_delta=tg_delta)


def deployment_tier(s: CompanyScore) -> str:
    """
    Capital-deployment tier for a PA+ name:
      "tier1" — Highest Conviction: bear-case MoS ≥ 0 (downside protected)
      "tier2" — Research Priority: positive base-case MoS, negative bear-case MoS
      "wait"  — quality qualifies but the price doesn't: trades at/above base-case IV
      "unvalued" — no DCF margin of safety (missing inputs); research before sizing
      ""      — not a PA+ name
    """
    if not _is_pa_plus(s):
        return ""
    if _is_overvalued(s):
        return "wait"
    base = s.dcf.margin_of_safety_base if s.dcf else None
    bear = s.dcf.bear_mos if s.dcf else None
    if base is None:
        return "unvalued"  # no margin of safety can be established → no allocation
    if base <= 0:
        return "wait"
    if bear is not None and bear >= 0:
        return "tier1"
    return "tier2"


def _bear_band(bear_mos: Optional[float]) -> tuple[float, str, str]:
    """(fraction of a full position, action label, sizing rationale) by bear-case MoS."""
    if bear_mos is None:
        return 0.5, "Start 50%", "50% — no bear-case IV available"
    if bear_mos >= 0:
        return 1.0, "BUY", "Full — bear case confirms MoS"
    if bear_mos >= -15:
        return 0.75, "Start 75%", "75% — mild tail risk"
    if bear_mos >= -30:
        return 0.5, "Start 50%", "50% — elevated tail risk"
    return 0.25, "Speculative 25%", "25% — survive the bear scenario"


def _days_to_earnings(f) -> Optional[int]:
    from datetime import datetime as _dt
    if f and getattr(f, "next_earnings_date", None):
        try:
            return (_dt.strptime(f.next_earnings_date, "%Y-%m-%d") - _dt.now()).days
        except Exception:
            return None
    return None


def _compute_position_size(s: CompanyScore, f=None) -> tuple[float, str]:
    """
    Uncapped (size_pct, rationale) for one company. Base 6% per Tier 1/Tier 2 PA+
    name, scaled by bear-case MoS severity; auto-halved when earnings are within
    21 days (binary event risk). Cluster caps are applied by apply_allocations().
    """
    if deployment_tier(s) not in ("tier1", "tier2"):
        return 0.0, ""
    frac, _, rationale = _bear_band(s.dcf.bear_mos if s.dcf else None)
    size_pct = _BASE_POSITION_PCT * frac

    # Halve sizing within 21 days of earnings — binary event risk (beat/miss) can
    # gap the stock ±10% regardless of thesis quality.
    days_out = _days_to_earnings(f)
    if days_out is not None and 0 < days_out <= 21:
        size_pct = round(size_pct * 0.5, 1)
        rationale = f"{rationale} → halved (earnings in {days_out}d ⚠️)"

    return size_pct, rationale


def action_label(s: CompanyScore) -> str:
    """Plain-language action for any scored company (uses its deployment tier)."""
    tier = deployment_tier(s)
    if tier in ("tier1", "tier2"):
        return _bear_band(s.dcf.bear_mos if s.dcf else None)[1]
    if tier == "unvalued":
        return "Research (no valuation)"
    if tier == "wait" or s.verdict == Verdict.HIGH_QUALITY_BUT_EXPENSIVE:
        return "Wait for entry"
    if s.verdict == Verdict.WATCHLIST:
        return "Monitor"
    return "Pass"


def apply_allocations(ranked_scores: List[CompanyScore], fundamentals_map: Optional[Dict] = None) -> None:
    """
    Compute tier, position size, action and rationale for every company and store
    them on the CompanyScore. Cluster caps are *enforced*: when the members of a
    correlated-risk cluster together exceed its cap, each is scaled down
    proportionally so the totals in the report are the totals you'd actually hold.
    Idempotent — safe to call more than once.
    """
    fmap = fundamentals_map or {}
    for s in ranked_scores:
        s.deployment_tier = deployment_tier(s)
        s.position_size_pct, s.position_rationale = _compute_position_size(s, fmap.get(s.ticker))
        s.action = action_label(s)

    for name, c in RISK_CLUSTERS.items():
        members = [s for s in ranked_scores if s.position_size_pct > 0 and risk_cluster(s) == name]
        total = sum(s.position_size_pct for s in members)
        if total > c["cap_pct"]:
            scale = c["cap_pct"] / total
            for s in members:
                s.position_size_pct = round(s.position_size_pct * scale, 1)
                s.position_rationale += f" → scaled ×{scale:.2f} to fit {c['cap_pct']:.0f}% cluster cap"
