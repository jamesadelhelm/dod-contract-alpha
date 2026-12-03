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

from dod_agent.models import CompanyScore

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


# ── Comparing two exports ──────────────────────────────────────────────────────

def load_export(path: str) -> dict:
    """Load a --json export (schema v2+). Raises ValueError for unsupported files."""
    with open(path) as fh:
        doc = json.load(fh)
    if not isinstance(doc, dict) or "companies" not in doc:
        raise ValueError(f"{path}: not a schema-v2 --json export (re-export with this version)")
    return doc


def _run_desc(doc: dict) -> str:
    run = doc.get("run", {})
    enr = [k for k, v in (run.get("enrichment") or {}).items() if v]
    return (f"{run.get('contracts_source', '?')} contracts, {run.get('fundamentals', '?')} fundamentals"
            + (f", +{'/'.join(enr)}" if enr else ""))


def compare_exports(old: dict, new: dict, min_score_delta: float = 0.5) -> str:
    """
    Plain-text diff of two --json exports: changed verdicts, actions, sizes and
    scores (|Δ| ≥ min_score_delta), plus names that entered or left. Works for any
    two runs — e.g. before/after editing config.py weights or the curated overlay.
    """
    o = {c["ticker"]: c for c in old["companies"]}
    n = {c["ticker"]: c for c in new["companies"]}
    lines = [
        f"Comparing {old.get('generated_at', '?')} → {new.get('generated_at', '?')}",
        f"  old: {_run_desc(old)}",
        f"  new: {_run_desc(new)}",
        "",
    ]
    if old.get("run", {}).get("enrichment") != new.get("run", {}).get("enrichment"):
        lines += ["Note: the runs used different SEC enrichment (--xbrl / --edgar), so some changes "
                  "reflect data sources rather than the companies.", ""]
    rows = []
    for t in n.keys() & o.keys():
        a, b = o[t], n[t]
        d_score = b["final_score"] - a["final_score"]
        a_dep, b_dep = a.get("deployment", {}), b.get("deployment", {})
        changed = []
        if a["verdict"] != b["verdict"]:
            changed.append(f"verdict {a['verdict']} → {b['verdict']}")
        if a_dep.get("action") != b_dep.get("action"):
            changed.append(f"action {a_dep.get('action')} → {b_dep.get('action')}")
        if abs((a_dep.get("position_size_pct") or 0) - (b_dep.get("position_size_pct") or 0)) >= 0.05:
            changed.append(f"size {a_dep.get('position_size_pct', 0):.1f}% → {b_dep.get('position_size_pct', 0):.1f}%")
        if changed or abs(d_score) >= min_score_delta:
            rows.append((abs(d_score), t, a["final_score"], b["final_score"], d_score, "; ".join(changed)))

    if rows:
        lines.append(f"{'Ticker':<7} {'Old':>6} {'New':>6} {'Δ':>6}  Changes")
        lines.append("-" * 80)
        for _, t, a_s, b_s, d, ch in sorted(rows, reverse=True):
            lines.append(f"{t:<7} {a_s:>6.1f} {b_s:>6.1f} {d:>+6.1f}  {ch}")
    else:
        lines.append("No score, verdict, action or size changes.")

    added, removed = sorted(n.keys() - o.keys()), sorted(o.keys() - n.keys())
    if (added or removed) and old.get("run", {}).get("filters") != new.get("run", {}).get("filters"):
        lines += ["", "Note: the runs used different display filters (--top, --tickers, …), "
                      "so New/Gone may reflect filtering rather than the contract universe."]
    if added:
        lines += ["", f"New: {', '.join(added)}"]
    if removed:
        lines += ["", f"Gone: {', '.join(removed)}"]

    def _deployed(doc):
        return sum((c.get("deployment") or {}).get("position_size_pct") or 0 for c in doc["companies"])
    lines += ["", f"Deployed: {_deployed(old):.1f}% → {_deployed(new):.1f}%"]
    return "\n".join(lines)
