"""
"What Would Change My Mind": fragility must be achievable. A component scoring 46
can't lose 88 points, and narratives must not claim one input (e.g. FCF margin,
15 Buffett points) can move a component further than its full weight allows.
"""
from dod_agent.models import CompanyFundamentals, CompanyScore, ComponentScore, Sector, Verdict
from dod_agent.report.signals import _what_would_change


def _score(final, raws):
    comps = [ComponentScore(raw=r, weight=0.2, explanation="") for r in raws]
    return CompanyScore(ticker="X", company_name="X", sector=Sector.SHIPBUILDING,
                        buffett_quality=comps[0], graham_value=comps[1], dod_stability=comps[2],
                        management=comps[3], contract_catalyst=comps[4], balance_sheet=comps[5],
                        final_score=final, verdict=Verdict.POTENTIALLY_ATTRACTIVE, overall_explanation="")


def _row(lines, name):
    return next(l for l in lines if l.startswith(f"| {name} |"))


def test_unreachable_component_is_marked_cant_flip_alone():
    lines = _what_would_change(_score(76.8, [66, 84, 100, 59, 100, 46]), CompanyFundamentals(ticker="X"))
    assert "Can't flip alone" in _row(lines, "Balance Sheet")
    assert "below 0" in _row(lines, "Balance Sheet")
    assert "| 31 |" in _row(lines, "Buffett Quality")


def test_narratives_state_from_and_to():
    lines = _what_would_change(_score(76.8, [66, 84, 100, 59, 100, 46]), CompanyFundamentals(ticker="X"))
    text = "\n".join(lines)
    assert "from 66 to 31" in text
    assert "by the required" not in text  # old overclaiming wording


def test_no_single_component_can_flip():
    # Very high score: every component would need to fall below zero on its own.
    lines = _what_would_change(_score(99.0, [10, 10, 10, 10, 10, 10]), CompanyFundamentals(ticker="X"))
    assert "No single component can flip the verdict on its own" in "\n".join(lines)
