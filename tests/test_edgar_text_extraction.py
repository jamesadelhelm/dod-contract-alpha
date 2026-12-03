"""
--edgar 10-K free-text extraction and how its results are allowed to overwrite
curated data.

Regressions pinned here: the first percentage anywhere near "DoD" was taken
(e.g. "a 10% increase in DoD funding"); a government % derived from two loosely
matched dollar figures overrode a directly stated %, unchecked; DoD % could
exceed government %; and even low-confidence extractions always overwrote the
curated overlay.
"""
from dod_agent.edgar import (
    EdgarResult,
    _derive_and_validate,
    _extract_revenue_breakdown,
    overlay_edgar_into_fundamentals,
)
from dod_agent.models import CompanyFundamentals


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


# Sentences from real 10-K filings (Oct 2026 live run)
def test_real_gd_fixed_price_split_is_not_a_government_share():
    text = ("Of our U.S. government revenue, fixed-price contracts accounted for 51% in 2025, 51% in 2024 "
            "and 53% in 2023; cost-reimbursement contracts accounted for the remainder of revenue.")
    assert _extract(text).us_government_revenue_pct is None


def test_real_ldos_segment_is_not_a_dod_share():
    text = ("We generated approximately 87% of our total revenues from contracts with the U.S. government in both "
            "fiscal 2025 and 2024. Defense Systems represented 13% of total revenues for fiscal 2025.")
    r = _extract(text)
    assert r.us_government_revenue_pct == 87.0 and r.dod_revenue_pct is None


def test_real_ktos_year_list_takes_current_year():
    text = ("Revenues from U.S. Government agency customers in aggregate accounted for approximately 68%, 67% "
            "and 69% of total revenues in 2025, 2024 and 2023, respectively.")
    assert _extract(text).us_government_revenue_pct == 68.0


def test_real_lmt_department_of_war():
    # verbatim from Lockheed Martin's FY2025 10-K
    text = ("We derived 72% of our total consolidated sales from the U.S. Government in 2025, including 63% from the "
            "Department of War (DoW), also known as the Department of Defense under 10 U.S.C. § 111(a).")
    r = _extract(text)
    assert r.dod_revenue_pct == 63.0 and r.us_government_revenue_pct == 72.0


def test_real_avav_dod_subject_sentence():
    text = ("The DoD, our principal U.S. government customer, accounted for approximately 63% of our revenue for "
            "the fiscal year ended April 30, 2026.")
    r = _extract(text)
    assert r.dod_revenue_pct == 63.0 and r.us_government_revenue_pct is None


def test_backlog_ratio_from_fundamentals_revenue():
    f = CompanyFundamentals(ticker="T", annual_revenue_millions=50_000.0, backlog_to_revenue=None)
    overlay_edgar_into_fundamentals(f, EdgarResult(ticker="T", total_backlog_millions=118_000.0,
                                                   extraction_confidence="low"))
    assert f.backlog_to_revenue == 2.36


def test_real_avav_international_share_is_not_government():
    text = ("We derived approximately 28% of our revenue from international sales, including U.S. government "
            "foreign military sales in which an end user is a foreign government.")
    assert _extract(text).us_government_revenue_pct is None


def test_real_saic_agency_first_does_not_take_next_clause():
    text = ('In fiscal 2026, 52% of our total revenues were attributable to the "Department of War", while 46% '
            'were attributable to "Intelligence and other federal" customers.')
    assert _extract(text).dod_revenue_pct == 52.0


def test_real_caci_combined_dod_and_ic_is_not_a_dod_share():
    text = "78% of our revenue comes from DoW and IC customers, with additional revenue from federal civilian agencies."
    assert _extract(text).dod_revenue_pct is None


def test_real_lhx_takes_share_not_concentration_threshold():
    text = ("Revenue from the U.S. Government, including foreign military sales funded through the U.S. Government, "
            "was 75% and no other customer accounted for more than 5% of our revenue.")
    assert _extract(text).us_government_revenue_pct == 75.0


def test_real_vvx_international_subset_is_not_total_government():
    text = ("Our U.S. government contracts operating internationally represented approximately 42% of total revenue "
            "for the year ended December 31, 2025.")
    assert _extract(text).us_government_revenue_pct is None


def test_real_caci_table_total_row_is_ignored():
    text = "Total $ 9,567,779 100.0 % $ 8,627,824 100.0 % • DoW revenues include Technology and Expertise provided"
    assert _extract(text).dod_revenue_pct is None


def test_real_lhx_percentage_of_revenue_derived_from_sales_to():
    text = ("In fiscal 2025, the percentage of our revenue that was derived from sales to U.S. Government customers, "
            "whether directly or through prime contractors, including foreign military sales funded through the "
            "U.S. Government, was 75% and no other customer accounted for more than 5% of our revenue.")
    assert _extract(text).us_government_revenue_pct == 75.0


def test_backlog_table_row_defers_to_prose():
    from dod_agent.edgar import _extract_backlog
    text = ("Funded Unfunded Total backlog $ 18,380 $ 4,242 $ 22,622 at year end. "
            "Our total backlog was $22.6 billion as of January 30, 2026.")
    r = EdgarResult(ticker="T")
    _extract_backlog(text, r)
    assert r.total_backlog_millions == 22600.0


def test_audit_curated_flags_discrepancies(monkeypatch, capsys):
    import dod_agent.edgar as edgar_mod
    from dod_agent import cli as main_module
    monkeypatch.setattr(edgar_mod, "fetch_edgar_data", lambda t: EdgarResult(
        ticker=t, dod_revenue_pct=40.0, raw_snippets={"dod_revenue_pct": "40% from the Department of War"}))
    assert main_module.cli(["--audit-curated", "--tickers", "LMT"]) == 0
    out = capsys.readouterr().out
    assert "⚠️ LMT" in out and "40" in out and "1 discrepancy flagged" in out


def test_audit_divides_backlog_by_filed_revenue(monkeypatch, capsys):
    import dod_agent.edgar as edgar_mod
    from dod_agent import cli as main_module
    monkeypatch.setattr(edgar_mod, "fetch_edgar_data", lambda t: EdgarResult(
        ticker=t, total_backlog_millions=32000.0, raw_snippets={"backlog": "total backlog of $32.0 billion"}))
    monkeypatch.setattr(edgar_mod, "fetch_xbrl_financials", lambda t: {"latest_rev": 9_567_779_000})
    assert main_module.cli(["--audit-curated", "--tickers", "CACI"]) == 0
    out = capsys.readouterr().out
    assert "3.34" in out and "0 discrepancies flagged" in out


def test_backlog_components_and_segments_are_skipped():
    from dod_agent.edgar import _extract_backlog
    text = ("Of this amount, approximately $2.2 billion (or 9.5% of total backlog), $2.4 billion (or 11.1% of total "
            "backlog) relate to the US. RTX had defense backlog of $107 billion. Our total backlog was $251 billion.")
    r = EdgarResult(ticker="T")
    _extract_backlog(text, r)
    assert r.total_backlog_millions == 251000.0


def test_segment_acronym_backlog_is_not_company_total():
    from dod_agent.edgar import _extract_backlog
    r = EdgarResult(ticker="BA")
    _extract_backlog("BCA total backlog of $567,290 million at December 31, 2025 increased.", r)
    assert r.total_backlog_millions is None


def test_overlay_rejects_government_share_below_dod_share():
    f = CompanyFundamentals(ticker="GE", government_revenue_pct=43.0, dod_revenue_pct=42.0)
    overlay_edgar_into_fundamentals(f, EdgarResult(ticker="GE", us_government_revenue_pct=10.0,
                                                   total_backlog_millions=1.0, extraction_confidence="medium"))
    assert f.government_revenue_pct == 43.0 and f.dod_revenue_pct == 42.0
    assert "not applied" in f.data_notes
