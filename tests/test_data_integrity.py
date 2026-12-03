"""
Cross-file data integrity checks between config.py's CURATED_GOV_REVENUE_PCT
and data/mock_fundamentals.json's per-ticker dod_revenue_pct.

CURATED_GOV_REVENUE_PCT is documented (config.py) as "total US-government
revenue % (DoD + IC + civil agencies)" — DoD-only revenue is by definition a
subset of that total, so for any ticker present in both sources, the curated
total-government figure can never be lower than the overlay's DoD-only
figure. A violation means the two sources have drifted (one updated after a
corporate restructuring, spinoff, or 10-K refresh, the other not) — exactly
the "overlay staleness" risk the README's Limitations section calls out.
This was found and fixed for GE, KBR, ACM, IBM, and VSAT in this repo; this
test exists so the class of bug doesn't silently reappear.
"""
import json

from dod_agent.config import CURATED_GOV_REVENUE_PCT, MOCK_FUNDAMENTALS_PATH


def _load_mock():
    return json.loads(MOCK_FUNDAMENTALS_PATH.read_text())


def test_total_gov_pct_never_below_dod_only_pct():
    mock = _load_mock()
    violations = []
    for ticker, total_gov_pct in CURATED_GOV_REVENUE_PCT.items():
        entry = mock.get(ticker)
        if not entry:
            continue
        dod_pct = entry.get("dod_revenue_pct")
        if dod_pct is None:
            continue
        if total_gov_pct < dod_pct - 0.01:  # tolerate float rounding noise
            violations.append((ticker, total_gov_pct, dod_pct))

    assert not violations, (
        "CURATED_GOV_REVENUE_PCT (total US government %) is lower than the "
        "DoD-only % in mock_fundamentals.json for: "
        + ", ".join(f"{t} (total={g}% < DoD={d}%)" for t, g, d in violations)
    )


def test_gov_revenue_table_never_fills_dod_share():
    from dod_agent.fundamentals import _apply_gov_revenue_table
    from dod_agent.models import CompanyFundamentals
    f = CompanyFundamentals(ticker="HUM")
    _apply_gov_revenue_table(f)
    assert f.dod_revenue_pct is None          # Medicare/Medicaid revenue is not DoD exposure
    assert f.government_revenue_pct is not None


def test_provenance_line_counts_sources():
    from types import SimpleNamespace

    from dod_agent.models import CompanyFundamentals
    from dod_agent.report.overview import _provenance_line
    scores = [SimpleNamespace(ticker=t) for t in ("A", "B", "C")]
    fmap = {"A": CompanyFundamentals(ticker="A", data_source="yfinance+overlay"),
            "B": CompanyFundamentals(ticker="B", data_source="yfinance")}
    line = _provenance_line(scores, fmap, live=True)
    assert "1 live + curated overlay" in line and "1 live only" in line and "1 no fundamentals" in line
    assert "directional" in line
