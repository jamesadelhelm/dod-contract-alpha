"""
Exact DCF re-valuation (dcf.revalue / stress_iv / rate_rise_to_break) and the
report features built on it.

Before: WACC/terminal-growth tables, rate-adjusted IVs and the "rate spike"
scenario all used a fixed rule of thumb (terminal value = 70% of IV, ~10.8%
IV change per 1pp, terminal growth assumed 3% for everyone). These tests pin
that the sensitivities now come from re-running each company's own DCF.
"""
import pytest

from dod_agent.dcf import rate_rise_to_break, revalue, run_dcf, stress_iv
from dod_agent.models import CompanyFundamentals, MacroContext, Sector


def _f(**kw):
    base = dict(
        ticker="TEST", company_name="Test Corp", annual_revenue_millions=10_000.0,
        free_cash_flow_margin=10.0, operating_margin=12.0, market_cap_millions=10_000.0,
        current_price=100.0, shares_millions=100.0, dod_revenue_pct=80.0, moat_rating="Wide",
        debt_equity=0.5, net_debt_millions=1_000.0, revenue_growth_1yr=4.0,
    )
    base.update(kw)
    return CompanyFundamentals(**base)


@pytest.fixture
def dcf():
    return run_dcf(_f(), Sector.SHIPBUILDING, contracts_sole_source=True,
                   current_price=100.0, shares_millions=100.0)


class TestRevalue:
    def test_no_shift_reproduces_headline_ivs(self, dcf):
        for name, scen in (("bear", dcf.bear), ("base", dcf.base), ("bull", dcf.bull)):
            assert revalue(dcf.params, name) == pytest.approx(scen.intrinsic_value_per_share, abs=0.01)

    def test_higher_discount_rate_lowers_iv(self, dcf):
        assert revalue(dcf.params, wacc_delta=1.0) < revalue(dcf.params) < revalue(dcf.params, wacc_delta=-1.0)

    def test_higher_terminal_growth_raises_iv(self, dcf):
        assert revalue(dcf.params, tg_delta=0.5) > revalue(dcf.params) > revalue(dcf.params, tg_delta=-0.5)

    def test_rate_sensitivity_is_larger_than_old_rule_of_thumb(self, dcf):
        # The old heuristic assumed ~10.8% per pp regardless of company. A low-WACC,
        # terminal-value-heavy DCF like this one is considerably more rate-sensitive.
        drop = 1 - revalue(dcf.params, wacc_delta=1.0) / revalue(dcf.params)
        assert drop > 0.12

    def test_missing_params_is_none(self):
        assert revalue(None) is None


class TestStressAndRateBreak:
    def test_scenarios_vary_growth_not_margin_for_profitable_company(self, dcf):
        assert dcf.bear.fcf_margin == dcf.base.fcf_margin == dcf.bull.fcf_margin

    def test_stress_is_below_bear(self, dcf):
        assert stress_iv(dcf.params) < dcf.bear.intrinsic_value_per_share

    def test_rate_rise_to_break_hits_the_price(self, dcf):
        # Shift price below the bear IV so the shield exists, then solve for its break.
        params = dict(dcf.params, current_price=dcf.bear.intrinsic_value_per_share * 0.9)
        pp = rate_rise_to_break(params, "bear")
        assert pp is not None and 0 < pp < 5
        assert revalue(params, "bear", wacc_delta=pp) == pytest.approx(params["current_price"], rel=0.01)

    def test_no_shield_means_no_break_point(self, dcf):
        params = dict(dcf.params, current_price=dcf.bear.intrinsic_value_per_share * 1.5)
        assert rate_rise_to_break(params, "bear") is None


class TestReverseDcfBounds:
    def test_extreme_price_flags_upper_bound(self):
        d = run_dcf(_f(current_price=5_000.0, market_cap_millions=500_000.0), Sector.SHIPBUILDING,
                    current_price=5_000.0, shares_millions=100.0)
        assert d.implied_growth_bound == "upper"
        assert any("search ceiling" in c for c in d.caveats)

    def test_normal_price_is_unbounded(self):
        d = run_dcf(_f(current_price=250.0, market_cap_millions=25_000.0), Sector.SHIPBUILDING,
                    current_price=250.0, shares_millions=100.0)
        assert d.implied_growth_bound == ""
        assert -5 < d.implied_growth_rate < 50

    def test_very_cheap_price_flags_lower_bound(self, dcf):
        # $1B FCF on an $11B EV: the price implies a decline steeper than the −5% floor.
        assert dcf.implied_growth_bound == "lower"


class TestReportUsesExactSensitivity:
    def _scored(self):
        from dod_agent.models import Contract
        from dod_agent.scoring import score_company
        f = _f(pe_ratio=15.0, ev_ebitda=10.0, fcf_yield=7.0, roic=15.0, roe=18.0,
               current_ratio=1.5, debt_ebitda=1.0, interest_coverage=10.0,
               backlog_to_revenue=3.0, earnings_stability_years=20, price_to_book=2.0,
               dividend_yield=2.0, forward_pe=14.0)
        c = Contract(awardee_name="Test", ticker="TEST", contract_value=800.0, is_sole_source=True,
                     completion_date="2032-01-01", sector=Sector.SHIPBUILDING)
        return score_company("TEST", "Test Corp", [c], f=f, sector=Sector.SHIPBUILDING), f

    def test_macro_impact_is_calibrated_from_company_dcfs(self):
        from dod_agent.report.overview import _calibrate_macro_impact
        s, _ = self._scored()
        macro = MacroContext(ten_year_yield=5.5, rate_delta_pp=1.0, iv_impact_pct=-10.8)
        _calibrate_macro_impact(macro, [s])
        expected = (revalue(s.dcf.params, wacc_delta=1.0) / s.dcf.base_iv - 1) * 100
        assert macro.iv_impact_pct == pytest.approx(expected, abs=0.1)

    def test_terminal_growth_table_uses_actual_rate(self):
        from dod_agent.models import Verdict
        from dod_agent.report import ReportInputs, generate_report
        s, f = self._scored()
        s.verdict = Verdict.POTENTIALLY_ATTRACTIVE  # sensitivity tables render for PA+ names
        content = generate_report(ReportInputs([s], [], [], run_date="x", live=False, fundamentals_map={"TEST": f}))
        table = content.split("**Terminal Growth Sensitivity", 1)[1]
        row = next(l for l in table.splitlines() if l.startswith("| TEST |"))
        assert f"| {s.dcf.terminal_growth:.1f}% |" in row
        assert s.dcf.terminal_growth != 3.0  # the old table hard-coded 3.0% for everyone


class TestMissingFcfMargin:
    """No FCF margin → no valuation. The model used to assume 8% and report the
    result as an intrinsic value, which then sized positions."""

    def _dcf(self):
        f = CompanyFundamentals(ticker="X", annual_revenue_millions=2000, market_cap_millions=3000,
                                current_price=30, shares_millions=100)
        return run_dcf(f, Sector.AEROSPACE, current_price=30, shares_millions=100)

    def test_no_intrinsic_value_is_invented(self):
        d = self._dcf()
        assert d.base is None and d.margin_of_safety_base is None
        assert "FCF margin unknown" in d.verdict and d.data_quality == "insufficient"

    def test_rate_rationale_does_not_state_unknowns_as_zero(self):
        adj = " | ".join(self._dcf().discount_rate_adjustments)
        assert "(0%)" not in adj and "Very thin FCF" not in adj and "Small cap" not in adj
        assert "DoD revenue share unknown" in adj

    def test_unvalued_pa_plus_gets_no_allocation(self):
        from dod_agent.models import Contract, Verdict
        from dod_agent.report import ReportInputs, apply_allocations, generate_report
        from dod_agent.scoring import score_company
        f = CompanyFundamentals(ticker="X", annual_revenue_millions=2000, market_cap_millions=3000,
                                current_price=30, shares_millions=100)
        s = score_company("X", "X Corp", [Contract(awardee_name="X", ticker="X", contract_value=50.0)],
                          f=f, sector=Sector.AEROSPACE)
        s.verdict = Verdict.POTENTIALLY_ATTRACTIVE
        apply_allocations([s], {"X": f})
        assert s.deployment_tier == "unvalued" and s.position_size_pct == 0
        assert s.action == "Research (no valuation)"
        report = generate_report(ReportInputs([s], [], s.recent_contracts, run_date="x", live=False, fundamentals_map={"X": f}))
        assert "PA+ but not valued" in report and "Not Deployable — No Valuation" in report
