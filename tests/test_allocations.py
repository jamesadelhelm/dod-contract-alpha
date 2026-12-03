"""
Capital-deployment tiers, sizing, action labels and cluster caps
(report.deployment_tier / apply_allocations / action_label).

Regressions pinned here:
  * PA+ names trading ABOVE base-case IV were sized into positions and labelled
    "Research Priority — positive base MoS" (e.g. LMT at −17% base MoS got 3%).
  * Cluster caps were reported but never enforced, and the defense cluster was a
    hand-picked ticker set that included HII but not GD.
  * Executive-summary formatting produced "+-17%" and "(++0.03pp)".
"""
from typing import List, Optional

import pytest

from dod_agent.models import (
    CompanyFundamentals,
    CompanyScore,
    ComponentScore,
    DCFResult,
    MacroContext,
    Sector,
    Verdict,
)
from dod_agent.report import (
    ReportInputs,
    action_label,
    apply_allocations,
    deployment_tier,
    generate_report,
    risk_cluster,
)
from dod_agent.report.signals import _graham_raw_at_price


def _score(ticker="TEST", verdict=Verdict.POTENTIALLY_ATTRACTIVE, base_mos=20.0, bear_mos=5.0,
           sector=Sector.TRADITIONAL_DEFENSE_PRIME, final=72.0, red_flags: Optional[List[str]] = None,
           base_iv=120.0, bear_iv=105.0):
    comp = lambda: ComponentScore(raw=70.0, weight=0.2, explanation="")
    s = CompanyScore(
        ticker=ticker, company_name=f"{ticker} Corp", sector=sector,
        buffett_quality=comp(), graham_value=comp(), dod_stability=comp(), management=comp(),
        contract_catalyst=comp(), balance_sheet=comp(), final_score=final, verdict=verdict,
        overall_explanation="",
    )
    s.red_flags = red_flags or []
    s.dcf = DCFResult(ticker=ticker, margin_of_safety_base=base_mos, bear_mos=bear_mos,
                      base_iv=base_iv, bear_iv=bear_iv, bull_iv=base_iv * 1.4 if base_iv else None,
                      bull_mos=40.0)
    s.data_completeness_pct = 100.0
    return s


class TestDeploymentTier:
    def test_bear_protected_is_tier1(self):
        assert deployment_tier(_score(base_mos=27, bear_mos=3)) == "tier1"

    def test_breakeven_bear_is_tier1(self):
        assert deployment_tier(_score(base_mos=15, bear_mos=0.0)) == "tier1"

    def test_positive_base_negative_bear_is_tier2(self):
        assert deployment_tier(_score(base_mos=12, bear_mos=-10)) == "tier2"

    def test_pa_plus_above_base_iv_waits(self):
        # Regression: LMT at -17% base MoS used to be sized as "Research Priority".
        assert deployment_tier(_score(base_mos=-17, bear_mos=-30)) == "wait"

    def test_overvaluation_flag_waits(self):
        s = _score(base_mos=5, bear_mos=-20, red_flags=["DCF: 35% overvalued at current price."])
        assert deployment_tier(s) == "wait"

    def test_non_pa_plus_has_no_tier(self):
        assert deployment_tier(_score(verdict=Verdict.WATCHLIST)) == ""


class TestActionLabel:
    @pytest.mark.parametrize("bear, expected", [
        (4.0, "BUY"), (-10.0, "Start 75%"), (-20.0, "Start 50%"), (-40.0, "Speculative 25%"),
    ])
    def test_bear_bands(self, bear, expected):
        assert action_label(_score(base_mos=25, bear_mos=bear)) == expected

    def test_other_verdicts(self):
        assert action_label(_score(verdict=Verdict.WATCHLIST)) == "Monitor"
        assert action_label(_score(verdict=Verdict.HIGH_QUALITY_BUT_EXPENSIVE)) == "Wait for entry"
        assert action_label(_score(verdict=Verdict.IGNORE)) == "Pass"
        assert action_label(_score(base_mos=-5, bear_mos=-25)) == "Wait for entry"


class TestApplyAllocations:
    def test_sizes_by_bear_band(self):
        scores = [_score("A", base_mos=30, bear_mos=5, sector=Sector.ENERGY_NUCLEAR),
                  _score("B", base_mos=20, bear_mos=-10, sector=Sector.MEDICAL_DEVICES),
                  _score("C", base_mos=-5, bear_mos=-30, sector=Sector.LOGISTICS)]
        apply_allocations(scores)
        assert [s.position_size_pct for s in scores] == [6.0, 4.5, 0.0]

    def test_cluster_cap_is_enforced(self):
        # Three full-size shipbuilders = 18% > 15% cap → each scaled to 5%.
        scores = [_score(t, base_mos=30, bear_mos=5, sector=Sector.SHIPBUILDING) for t in ("GD", "HII", "X")]
        apply_allocations(scores)
        assert sum(s.position_size_pct for s in scores) == pytest.approx(15.0)
        assert all("cluster cap" in s.position_rationale for s in scores)

    def test_gd_and_hii_share_a_cluster(self):
        gd = _score("GD", sector=Sector.SHIPBUILDING)
        hii = _score("HII", sector=Sector.SHIPBUILDING)
        assert risk_cluster(gd) == risk_cluster(hii) is not None

    def test_idempotent(self):
        scores = [_score(t, base_mos=30, bear_mos=5, sector=Sector.SHIPBUILDING) for t in ("GD", "HII", "X")]
        apply_allocations(scores)
        first = [s.position_size_pct for s in scores]
        apply_allocations(scores)
        assert [s.position_size_pct for s in scores] == first


class TestGrahamPriceSensitivity:
    def test_dividend_yield_and_ev_scale_with_price(self):
        from unittest.mock import patch
        f = CompanyFundamentals(ticker="T", current_price=100.0, pe_ratio=20.0, dividend_yield=3.0,
                                ev_ebitda=12.0, market_cap_millions=10_000.0, net_debt_millions=2_000.0)
        seen = {}

        def capture(fc):
            seen["f"] = fc
            return 50.0, "", []
        with patch("dod_agent.scoring.score_graham_value", side_effect=capture):
            _graham_raw_at_price(f, 0.5)
        fc = seen["f"]
        assert fc.pe_ratio == pytest.approx(10.0)
        assert fc.dividend_yield == pytest.approx(6.0)
        # EV 12,000 → 7,000 when equity halves; EBITDA = 1,000
        assert fc.ev_ebitda == pytest.approx(7.0)


class TestExecutiveSummaryFormatting:
    def _report(self, macro=None):
        scores = [
            _score("AAA", base_mos=-17, bear_mos=-30, sector=Sector.AEROSPACE),
            _score("BBB", base_mos=12, bear_mos=-10, sector=Sector.ENERGY_NUCLEAR),
            _score("CCC", base_mos=30, bear_mos=4, sector=Sector.SHIPBUILDING),
        ]
        fmap = {s.ticker: CompanyFundamentals(ticker=s.ticker, current_price=100.0) for s in scores}
        return generate_report(ReportInputs(scores, [], [], run_date="2026-01-01", live=False,
                               fundamentals_map=fmap, macro_context=macro))

    def test_no_double_signs(self):
        content = self._report()
        assert "+-" not in content
        assert "(++" not in content
        assert "% ()" not in content

    def test_rate_direction_below_baseline_says_conservative(self):
        macro = MacroContext(ten_year_yield=3.5, rate_delta_pp=-1.0, iv_impact_pct=10.8)
        content = self._report(macro)
        summary = content.split("## Executive Summary", 1)[1].split("---", 1)[0]
        assert "conservative" in summary
        assert "optimistic" not in summary
