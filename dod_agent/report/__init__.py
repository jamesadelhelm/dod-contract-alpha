"""
Markdown report generation.

`generate_report(ReportInputs(...))` renders the full report or the one-page brief.
Each report section lives in its own module:

- overview: header, macro context, executive summary, changes, portfolio review
- action_summary: Section 1 (ranking, tiers, sizing, buy priority, targets)
- analysis: Sections 2–6 and 8–11
- deep_dive: Section 7
- brief: the one-page `--brief` report

and the shared logic in sizing (tiers, actions, position sizes), signals
(signal strength, checklists, price targets) and formatting.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from dod_agent.models import CompanyScore, Contract, MacroContext
from dod_agent.report.action_summary import (
    _generate_capital_deployment,
    _generate_concentration_warnings,
    _generate_pa_buy_priority,
    _generate_ranking_table,
    _generate_sector_allocation,
    _generate_sector_peer_comparison,
    _generate_signal_tiers,
    _generate_tier2_entry_targets,
    _generate_watchlist_upgrade_targets,
)
from dod_agent.report.analysis import (
    _generate_contract_awards_section,
    _generate_coverage_gap_section,
    _generate_data_quality_section,
    _generate_funding_durability_section,
    _generate_market_context_section,
    _generate_red_flags_section,
    _generate_sector_valuation_section,
    _generate_specialist_tier_section,
    _generate_valuation_snapshot_section,
)
from dod_agent.report.brief import _generate_brief_report
from dod_agent.report.deep_dive import _generate_deep_dives_section
from dod_agent.report.formatting import VERDICT_EMOJI, _insert_toc, fmt_pct, fmt_usd
from dod_agent.report.overview import (
    _calibrate_macro_impact,
    _executive_summary_lines,
    _generate_change_tracking_section,
    _generate_header_section,
    _generate_macro_context_section,
    _generate_portfolio_section,
)
from dod_agent.report.signals import CURATED_STALE_DAYS, annotate_scores, assess_position, curated_age_days
from dod_agent.report.sizing import (
    PA_PLUS,
    RISK_CLUSTERS,
    action_label,
    apply_allocations,
    deployment_tier,
    risk_cluster,
)

__all__ = [
    "ReportInputs", "generate_report", "save_report",
    "annotate_scores", "apply_allocations", "assess_position", "action_label", "deployment_tier",
    "risk_cluster", "curated_age_days", "fmt_pct", "fmt_usd",
    "CURATED_STALE_DAYS", "PA_PLUS", "RISK_CLUSTERS", "VERDICT_EMOJI",
]


@dataclass
class ReportInputs:
    """Everything a report is rendered from.

    `ranked_scores` is what to display (after any filters); `universe_scores` is the
    full scored universe, used for checks that must not depend on display filters
    (the Portfolio Review).
    """
    ranked_scores: List[CompanyScore]
    private_contracts: List[Contract]
    all_contracts: List[Contract]
    run_date: Optional[str] = None
    live: bool = True
    fundamentals_map: Optional[Dict] = None
    last_scores: Optional[Dict] = None
    score_history: Optional[Dict] = None
    macro_context: Optional[MacroContext] = None
    portfolio: Optional[Dict] = None
    portfolio_size: Optional[float] = None
    brief: bool = False
    data_source_note: Optional[str] = None
    tracking_note: Optional[str] = None
    universe_scores: Optional[List[CompanyScore]] = None
    lookback_days: Optional[int] = None
    deep_dives: str = "all"
    signal_log: Optional[Dict] = None
    dod_obligations: Optional[Dict[str, float]] = None
    enrichment: str = "none"


def generate_report(inputs: ReportInputs) -> str:
    """Render the markdown report (or the one-page brief when `inputs.brief`)."""
    r = inputs
    ranked_scores, fundamentals_map, macro_context = r.ranked_scores, r.fundamentals_map, r.macro_context
    if any(not s.action for s in ranked_scores):  # not yet annotated by the caller
        annotate_scores(ranked_scores, fundamentals_map, r.score_history)
    _calibrate_macro_impact(macro_context, ranked_scores)

    if r.brief:
        return _generate_brief_report(
            ranked_scores=ranked_scores,
            all_contracts=r.all_contracts,
            run_date=r.run_date,
            fundamentals_map=fundamentals_map,
            macro_context=macro_context,
            score_history=r.score_history,
            data_source_note=r.data_source_note,
            live=r.live,
        )
    run_date = r.run_date or datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")

    # Each helper renders one report section and returns its markdown lines, in report order.
    lines = _generate_header_section(
        ranked_scores, r.private_contracts, r.all_contracts, run_date, r.live, fundamentals_map,
        r.data_source_note)
    exec_lines = _executive_summary_lines(ranked_scores, macro_context)
    lines += _generate_macro_context_section(macro_context, ranked_scores, fundamentals_map or {})
    lines += ["---", ""]
    if r.portfolio:
        lines += _generate_portfolio_section(r.portfolio, r.universe_scores or ranked_scores, fundamentals_map or {})
    lines += ["## Executive Summary", ""]
    for part in exec_lines:
        lines += [part, ""]
    lines += ["---", ""]
    lines += _generate_change_tracking_section(
        ranked_scores, fundamentals_map, r.last_scores, r.score_history, r.tracking_note, r.enrichment)

    # 1. Action Summary: ranking, warnings, tiers, sizing, then subsections 1b–1e
    lines += _generate_ranking_table(ranked_scores, fundamentals_map)
    lines += _generate_concentration_warnings(ranked_scores, fundamentals_map)
    lines += _generate_signal_tiers(ranked_scores, fundamentals_map)
    lines += _generate_capital_deployment(ranked_scores, fundamentals_map, r.portfolio_size)
    lines += _generate_sector_allocation(ranked_scores, fundamentals_map or {})
    lines += _generate_pa_buy_priority(ranked_scores, fundamentals_map or {}, macro=macro_context)
    lines += _generate_watchlist_upgrade_targets(ranked_scores, fundamentals_map or {})
    lines += _generate_sector_peer_comparison(ranked_scores, fundamentals_map or {})
    lines += _generate_tier2_entry_targets(ranked_scores, fundamentals_map or {})
    lines += ["---", ""]

    # 2–11
    lines += _generate_valuation_snapshot_section(ranked_scores, r.live, fundamentals_map)
    lines += _generate_red_flags_section(ranked_scores)
    lines += _generate_market_context_section(ranked_scores, fundamentals_map)
    lines += _generate_specialist_tier_section(ranked_scores)
    lines += _generate_funding_durability_section(
        ranked_scores, r.live, fundamentals_map, r.lookback_days, r.dod_obligations)
    lines += _generate_deep_dives_section(
        ranked_scores, fundamentals_map, r.score_history, macro_context, r.deep_dives)
    lines += _generate_coverage_gap_section(r.private_contracts)
    lines += _generate_contract_awards_section(r.all_contracts)
    lines += _generate_sector_valuation_section(ranked_scores, fundamentals_map)
    lines += _generate_data_quality_section(
        ranked_scores, run_date, r.live, fundamentals_map, r.score_history, r.signal_log)

    return "\n".join(_insert_toc(lines))


def save_report(content: str, path: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        f.write(content)
