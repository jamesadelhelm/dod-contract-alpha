"""
Machine-readable exports of a scored run: JSON (full detail + run metadata)
and CSV (one flat row per company, for spreadsheets).

Both read the values stored on each CompanyScore by report.annotate_scores(),
so they always agree with the console table and the markdown report.
"""

from __future__ import annotations
import csv
import json
from datetime import datetime
from typing import Dict, List, Optional

from src.models import CompanyScore

SCHEMA_VERSION = 2


def _r(v, nd=2):
    return round(v, nd) if isinstance(v, (int, float)) else v


def company_record(s: CompanyScore, f=None) -> dict:
    """Full JSON record for one company."""
    d = s.dcf
    contracts = s.recent_contracts or []
    return {
        "ticker": s.ticker,
        "company_name": s.company_name,
        "sector": s.sector.value,
        "final_score": s.final_score,
        "verdict": s.verdict.value,
        "signal_strength": s.signal_strength,
        "signal_breakdown": s.signal_breakdown or None,
        "components": {
            "buffett_quality": s.buffett_quality.raw,
            "graham_value": s.graham_value.raw,
            "dod_stability": s.dod_stability.raw,
            "management": s.management.raw,
            "contract_catalyst": s.contract_catalyst.raw,
            "balance_sheet": s.balance_sheet.raw,
        },
        "deployment": {
            "tier": s.deployment_tier or None,
            "action": s.action,
            "position_size_pct": s.position_size_pct,
            "rationale": s.position_rationale or None,
        },
        "market": {
            "price": _r(f.current_price) if f else None,
            "market_cap_millions": _r(f.market_cap_millions, 1) if f else None,
            "dod_revenue_pct": f.dod_revenue_pct if f else None,
            "next_earnings_date": f.next_earnings_date if f else None,
            "data_source": f.data_source if f else None,
            "curated_as_of": getattr(f, "curated_as_of", None) if f else None,
        },
        "dcf": None if d is None else {
            "bear_iv": d.bear_iv, "base_iv": d.base_iv, "bull_iv": d.bull_iv,
            "stress_iv": getattr(d, "stress_iv", None),
            "bear_mos_pct": d.bear_mos, "base_mos_pct": d.margin_of_safety_base, "bull_mos_pct": d.bull_mos,
            "implied_growth_pct": d.implied_growth_rate,
            "implied_growth_bound": getattr(d, "implied_growth_bound", "") or None,
            "discount_rate_pct": d.discount_rate_base,
            "terminal_growth_pct": getattr(d, "terminal_growth", None),
            "verdict": d.verdict,
        },
        "specialist_tier": s.specialist.status.value if s.specialist else None,
        "contracts": {
            "count": len(contracts),
            "total_value_millions": round(sum(c.contract_value or 0 for c in contracts), 1),
        },
        "data_completeness_pct": s.data_completeness_pct,
        "red_flags": s.red_flags,
        "explanation": s.overall_explanation,
    }


def build_json_export(
    scores: List[CompanyScore],
    fundamentals_map: Optional[Dict] = None,
    run_meta: Optional[dict] = None,
) -> dict:
    """Top-level JSON document: run metadata + one record per company (ranked)."""
    fmap = fundamentals_map or {}
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "run": run_meta or {},
        "companies": [company_record(s, fmap.get(s.ticker)) for s in scores],
    }


def write_json(path: str, scores, fundamentals_map=None, run_meta=None) -> None:
    with open(path, "w") as fh:
        json.dump(build_json_export(scores, fundamentals_map, run_meta), fh, indent=2)


CSV_COLUMNS = [
    "rank", "ticker", "company_name", "sector", "final_score", "verdict", "signal_strength",
    "action", "position_size_pct", "price", "bear_iv", "base_iv", "bull_iv",
    "bear_mos_pct", "base_mos_pct", "implied_growth_pct", "discount_rate_pct",
    "dod_revenue_pct", "market_cap_millions", "contracts", "contract_value_millions",
    "data_completeness_pct", "red_flag_count",
]


def write_csv(path: str, scores, fundamentals_map=None) -> None:
    fmap = fundamentals_map or {}
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        w.writeheader()
        for rank, s in enumerate(scores, 1):
            rec = company_record(s, fmap.get(s.ticker))
            d = rec["dcf"] or {}
            w.writerow({
                "rank": rank,
                "ticker": s.ticker,
                "company_name": s.company_name,
                "sector": rec["sector"],
                "final_score": s.final_score,
                "verdict": rec["verdict"],
                "signal_strength": s.signal_strength,
                "action": s.action,
                "position_size_pct": s.position_size_pct,
                "price": rec["market"]["price"],
                "bear_iv": d.get("bear_iv"),
                "base_iv": d.get("base_iv"),
                "bull_iv": d.get("bull_iv"),
                "bear_mos_pct": d.get("bear_mos_pct"),
                "base_mos_pct": d.get("base_mos_pct"),
                "implied_growth_pct": d.get("implied_growth_pct"),
                "discount_rate_pct": d.get("discount_rate_pct"),
                "dod_revenue_pct": rec["market"]["dod_revenue_pct"],
                "market_cap_millions": rec["market"]["market_cap_millions"],
                "contracts": rec["contracts"]["count"],
                "contract_value_millions": rec["contracts"]["total_value_millions"],
                "data_completeness_pct": s.data_completeness_pct,
                "red_flag_count": len(s.red_flags or []),
            })
