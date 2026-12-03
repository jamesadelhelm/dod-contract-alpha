"""
Scoring accuracy fixes:
  * Missing leverage data no longer scores as "no debt" (BA, with negative EBITDA
    and large net debt, used to earn the full 30/30 Debt/EBITDA points).
  * Contract duration parses the year instead of substring-matching "203".
  * Documented red flags (customer concentration, negative interest coverage,
    current ratio < 1, IDIQ funding, high leverage) actually reach Red Flags.
  * Curated overlay fields the README promises for live runs are applied.
"""
from dod_agent.fundamentals import _overlay
from dod_agent.models import CompanyFundamentals, Contract, Sector
from dod_agent.scoring import (
    _completion_year,
    score_balance_sheet,
    score_company,
    score_dod_stability,
    score_management,
)


def _f(**kw):
    return CompanyFundamentals(ticker="TEST", **kw)


class TestLeverageMissingData:
    def test_undefined_debt_ebitda_with_net_debt_is_penalized(self):
        score, explanation, flags = score_balance_sheet(_f(debt_ebitda=None, net_debt_millions=40_000.0,
                                                           annual_revenue_millions=70_000.0))
        assert "(+3)" in explanation
        assert any("Debt/EBITDA undefined" in fl for fl in flags)

    def test_net_cash_with_no_debt_ebitda_gets_full_marks(self):
        _, explanation, _ = score_balance_sheet(_f(debt_ebitda=None, net_debt_millions=-500.0,
                                                   annual_revenue_millions=2_000.0))
        assert "No net debt" in explanation and "(+30)" in explanation

    def test_fully_missing_leverage_is_neutral_not_best(self):
        missing, _, _ = score_balance_sheet(_f())
        clean, _, _ = score_balance_sheet(_f(debt_ebitda=0.2, net_debt_millions=-100.0,
                                             annual_revenue_millions=1_000.0))
        assert missing < clean

    def test_management_debt_discipline_missing_is_neutral(self):
        _, explanation, _ = score_management(_f())
        assert "Debt discipline N/A (+5" in explanation

    def test_management_uses_whichever_ratio_is_known(self):
        _, explanation, _ = score_management(_f(debt_equity=0.3))
        assert "Debt discipline (+10)" in explanation


class TestCompletionYear:
    def test_parses_common_formats(self):
        assert _completion_year("2035-12-31") == 2035
        assert _completion_year("December 2041") == 2041
        assert _completion_year(None) is None
        assert _completion_year("N/A") is None

    def test_2040s_count_as_long_duration(self):
        c = Contract(awardee_name="X", contract_value=100.0, completion_date="2042-09-30")
        _, explanation, _ = score_dod_stability(_f(dod_revenue_pct=80.0), [c], Sector.SHIPBUILDING)
        assert "Long-duration contract visibility (+15)" in explanation


class TestRedFlagsSurface:
    def _contracts(self, n=3, branch="NAVY", **kw):
        return [Contract(awardee_name="Test", ticker="TEST", contract_value=50.0, branch=branch, **kw)
                for _ in range(n)]

    def test_single_customer_concentration_reaches_red_flags(self):
        s = score_company("TEST", "Test", self._contracts(), f=_f(dod_revenue_pct=80.0),
                          sector=Sector.SHIPBUILDING)
        assert any("Single-customer concentration" in fl for fl in s.red_flags)

    def test_negative_interest_coverage_reaches_red_flags(self):
        s = score_company("TEST", "Test", self._contracts(1), f=_f(interest_coverage=-2.0),
                          sector=Sector.AEROSPACE)
        assert any("Interest coverage negative" in fl for fl in s.red_flags)

    def test_low_current_ratio_reaches_red_flags(self):
        s = score_company("TEST", "Test", self._contracts(1), f=_f(current_ratio=0.8),
                          sector=Sector.AEROSPACE)
        assert any("Current ratio below 1.0" in fl for fl in s.red_flags)

    def test_idiq_underfunding_reaches_red_flags(self):
        c = [Contract(awardee_name="Test", ticker="TEST", contract_value=500.0, funded_amount=20.0, is_idiq=True)]
        s = score_company("TEST", "Test", c, f=_f(), sector=Sector.AEROSPACE)
        assert any("IDIQ contract" in fl for fl in s.red_flags)


class TestOverlayFields:
    def test_growth_anchors_fill_when_yfinance_missing(self):
        f = _f(revenue_cagr_3yr=None, revenue_growth_forward=None)
        _overlay(f, {"revenue_cagr_3yr": 6.5, "revenue_growth_forward": 4.0})
        assert f.revenue_cagr_3yr == 6.5 and f.revenue_growth_forward == 4.0

    def test_live_growth_anchor_wins_when_present(self):
        f = _f(revenue_cagr_3yr=8.0)
        _overlay(f, {"revenue_cagr_3yr": 6.5})
        assert f.revenue_cagr_3yr == 8.0

    def test_curated_share_change_overrides_yfinance(self):
        f = _f(shares_chg_1yr_pct=12.0)  # e.g. inflated by acquisition share issuance
        _overlay(f, {"shares_chg_1yr_pct": -2.5})
        assert f.shares_chg_1yr_pct == -2.5


class TestFcfConsistencyCheck:
    def _flags(self, **kw):
        from dod_agent.scoring import _validate_fundamentals
        base = dict(free_cash_flow_margin=10.0, annual_revenue_millions=1000.0, market_cap_millions=2000.0)
        base.update(kw)
        return [f for f in _validate_fundamentals(_f(**base)) if "valuation multiples and the DCF" in f]

    def test_consistent_inputs_pass(self):
        assert not self._flags(fcf_yield=5.0)   # implied 5%

    def test_more_than_2x_apart_is_flagged(self):
        assert self._flags(fcf_yield=11.0)
        assert self._flags(fcf_yield=2.0)

    def test_missing_inputs_skip(self):
        assert not self._flags(fcf_yield=None)
        assert not self._flags(fcf_yield=11.0, market_cap_millions=None)


class TestUnknownSizeData:
    """A company with unknown revenue / market cap / DoD % must not look like a
    best-case catalyst or a specialist-tier name."""

    def _c(self):
        return [Contract(awardee_name="Unknown Co", ticker="ZZZ", contract_value=20.0)]

    def test_catalyst_does_not_divide_by_a_fake_one_million(self):
        from dod_agent.scoring import score_contract_catalyst
        score, explanation, _ = score_contract_catalyst(self._c(), _f())
        assert "N/A" in explanation and "2000" not in explanation
        assert score < 50

    def test_no_specialist_bonus_without_data(self):
        from dod_agent.models import SpecialistTierStatus
        from dod_agent.scoring import score_specialist_tier
        sp = score_specialist_tier("ZZZ", _f(), self._c())
        assert sp.status == SpecialistTierStatus.UNKNOWN and sp.score_adjustment == 0

    def test_in_tier_requires_known_dimensions(self):
        from dod_agent.models import SpecialistTierStatus
        from dod_agent.scoring import score_specialist_tier
        sp = score_specialist_tier("ZZZ", _f(market_cap_millions=3000.0, dod_revenue_pct=80.0,
                                             annual_revenue_millions=400.0), self._c())
        assert sp.status == SpecialistTierStatus.IN_TIER and sp.score_adjustment > 0

    def test_unknown_dod_share_narrative(self):
        s = score_company("ZZZ", "Unknown Co", self._c(), f=_f(), sector=Sector.UNCLEAR)
        assert "only ~0%" not in s.why_it_might_not_matter
        assert "DoD revenue share is unknown" in s.why_it_might_not_matter


class TestMissingIsNotBad:
    """Missing metrics must not be reported as negative/low values or raise red flags."""

    def test_no_data_company_has_no_false_red_flags(self):
        s = score_company("ZZZ", "Z", [Contract(awardee_name="Z", ticker="ZZZ", contract_value=10.0)],
                          f=_f(), sector=Sector.UNCLEAR)
        assert not any("Negative ROE" in fl or "Negative free cash flow" in fl or "unprofitable" in fl
                       for fl in s.red_flags)

    def test_buffett_labels_missing_as_na(self):
        from dod_agent.scoring import score_buffett_quality
        _, explanation, flags = score_buffett_quality(_f())
        assert "ROE N/A" in explanation and "FCF margin N/A" in explanation
        assert not any("Negative" in fl or "Low operating margin" in fl for fl in flags)

    def test_real_negatives_still_flagged(self):
        from dod_agent.scoring import score_buffett_quality
        score, _, flags = score_buffett_quality(_f(roe=-5.0, free_cash_flow_margin=-3.0, operating_margin=-2.0,
                                                   moat_rating="Wide", roic=30.0, earnings_stability_years=20))
        assert "Negative ROE" in flags and any("Negative free cash flow" in fl for fl in flags)
        assert score <= 45  # unprofitable cap applies to KNOWN losses
