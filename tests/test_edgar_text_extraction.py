"""
--edgar 10-K free-text extraction and how its results are allowed to overwrite
curated data.

Regressions pinned here: the first percentage anywhere near "DoD" was taken
(e.g. "a 10% increase in DoD funding"); a government % derived from two loosely
matched dollar figures overrode a directly stated %, unchecked; DoD % could
exceed government %; and even low-confidence extractions always overwrote the
curated overlay.
"""
from src.edgar import EdgarResult, _derive_and_validate, _extract_revenue_breakdown, overlay_edgar_into_fundamentals
from src.models import CompanyFundamentals


def _extract(text):
    r = EdgarResult(ticker="T")
    _extract_revenue_breakdown(text, r)
    return r


def test_ignores_percent_changes_near_dod():
    text = ("The Department of Defense budget request reflects a 10% increase in procurement. "
            "Sales to the Department of Defense represented 64% of our total revenue in 2025.")
    assert _extract(text).dod_revenue_pct == 64.0


def test_requires_revenue_context():
    text = "Department of Defense facilities account for 30% of our leased square footage."
    assert _extract(text).dod_revenue_pct is None


def test_states_government_share():
    text = "Revenue from the U.S. Government was approximately 72% of total revenue."
    assert _extract(text).us_government_revenue_pct == 72.0


def test_stated_percentage_beats_derived():
    r = EdgarResult(ticker="T", us_government_revenue_pct=72.0,
                    us_government_revenue_millions=1.0, total_revenue_millions=1000.0)
    _derive_and_validate(r)
    assert r.us_government_revenue_pct == 72.0


def test_out_of_range_derived_values_are_dropped():
    r = EdgarResult(ticker="T", us_government_revenue_millions=5000.0, total_revenue_millions=1000.0,
                    total_backlog_millions=90_000.0)
    _derive_and_validate(r)
    assert r.us_government_revenue_pct is None and r.backlog_to_revenue is None
    assert len(r.parse_notes) == 2


def test_dod_cannot_exceed_government():
    r = EdgarResult(ticker="T", us_government_revenue_pct=40.0, dod_revenue_pct=80.0)
    _derive_and_validate(r)
    assert r.dod_revenue_pct is None


def test_low_confidence_only_fills_gaps():
    f = CompanyFundamentals(ticker="T", dod_revenue_pct=68.0, backlog_to_revenue=None)
    overlay_edgar_into_fundamentals(f, EdgarResult(ticker="T", dod_revenue_pct=12.0, backlog_to_revenue=2.5,
                                                   extraction_confidence="low"))
    assert f.dod_revenue_pct == 68.0          # curated value kept
    assert f.backlog_to_revenue == 2.5         # empty field filled


def test_trusted_extraction_replaces_and_notes_it():
    f = CompanyFundamentals(ticker="T", dod_revenue_pct=68.0)
    overlay_edgar_into_fundamentals(f, EdgarResult(ticker="T", dod_revenue_pct=72.0, us_government_revenue_pct=90.0,
                                                   extraction_confidence="medium"))
    assert f.dod_revenue_pct == 72.0
    assert "dod_revenue_pct 68→72" in f.data_notes
