"""
Sparse / extreme data robustness. Live runs routinely see companies with most
fundamentals missing (stub companies, yfinance gaps, negative cash flow, no
price). Score + full report + --brief + exports must never crash or leak
formatting artifacts like "None%" or "+-17%".
"""
import dataclasses
import json
import os
import random

import pytest

from dod_agent.config import MOCK_FUNDAMENTALS_PATH
from dod_agent.export import build_json_export, write_csv
from dod_agent.models import CompanyFundamentals, Contract, MacroContext, Sector
from dod_agent.report import ReportInputs, generate_report
from dod_agent.scoring import score_company

_VALID = {f.name for f in dataclasses.fields(CompanyFundamentals)} - {"ticker"}
_ARTIFACTS = ("None%", "nan%", "+-", "(++", "$None", "Nonex")


def _universe(rng, data):
    scores, fmap = [], {}
    for t, raw in rng.sample(sorted(data.items()), 8):
        kw = {k: (None if rng.random() < 0.35 else v) for k, v in raw.items() if k in _VALID}
        if rng.random() < 0.2:
            kw["free_cash_flow_margin"] = rng.choice([-20.0, -1.0, 0.0, 0.5, 40.0])
        if rng.random() < 0.1:
            kw["current_price"] = None
        f = CompanyFundamentals(ticker=t, **kw)
        contracts = [
            Contract(awardee_name=t, ticker=t, contract_value=rng.choice([0.0, 5.0, 50.0, 900.0]),
                     funded_amount=rng.choice([None, 1.0, 50.0]), is_idiq=rng.random() < 0.3,
                     is_sole_source=rng.random() < 0.3, branch=rng.choice([None, "NAVY", "ARMY"]),
                     completion_date=rng.choice([None, "2027-01-01", "2035-01-01"]))
            for _ in range(rng.randint(0, 4))
        ]
        scores.append(score_company(t, t, contracts, f=f, sector=rng.choice(list(Sector))))
        fmap[t] = f
    return scores, fmap


@pytest.mark.parametrize("seed", range(25))
def test_sparse_data_never_crashes_or_leaks_artifacts(seed):
    rng = random.Random(seed)
    data = json.loads(MOCK_FUNDAMENTALS_PATH.read_text())
    scores, fmap = _universe(rng, data)
    macro = rng.choice([None, MacroContext(),
                        MacroContext(ten_year_yield=5.3, three_month_yield=5.6, rate_delta_pp=0.8, iv_impact_pct=-8.6)])
    contracts = [c for s in scores for c in s.recent_contracts]
    for brief in (False, True):
        out = generate_report(ReportInputs(scores, [], contracts, run_date="x", live=True, fundamentals_map=fmap,
                              macro_context=macro, portfolio_size=rng.choice([None, 100000.0]), brief=brief))
        leaked = [a for a in _ARTIFACTS if a in out]
        assert not leaked, f"seed {seed} brief={brief}: {leaked}"
    build_json_export(scores, fmap, {})
    write_csv(os.devnull, scores, fmap)


def test_stub_company_with_no_data():
    f = CompanyFundamentals(ticker="ZZZ", data_source="none")
    s = score_company("ZZZ", "Unknown Co", [Contract(awardee_name="Unknown Co", contract_value=10.0)], f=f,
                      sector=Sector.UNCLEAR)
    out = generate_report(ReportInputs([s], [], s.recent_contracts, run_date="x", live=True, fundamentals_map={"ZZZ": f}))
    assert "ZZZ" in out and "Traceback" not in out


def test_velocity_annualizes_over_days_window():
    f = CompanyFundamentals(ticker="T", annual_revenue_millions=1000.0, dod_revenue_pct=100.0)
    c = Contract(awardee_name="T", ticker="T", contract_value=100.0)
    s = score_company("T", "T", [c], f=f, sector=Sector.SHIPBUILDING)
    out = generate_report(ReportInputs([s], [], [c], run_date="x", live=True, fundamentals_map={"T": f}, lookback_days=73))
    row = next(l for l in out.split("## 6.", 1)[1].splitlines() if l.startswith("| T |"))
    # $100M over 73 days → $500M/yr vs $1,000M DoD revenue → 0.5×
    assert "0.5×" in row
    assert "73 days of published data" in out


def test_velocity_marks_relative_to_peer_median():
    fs, ss, cs = {}, [], []
    for t, obligated in (("A", 100.0), ("B", 300.0), ("C", 600.0)):
        f = CompanyFundamentals(ticker=t, annual_revenue_millions=1000.0, dod_revenue_pct=100.0)
        c = Contract(awardee_name=t, ticker=t, contract_value=obligated)
        fs[t] = f
        ss.append(score_company(t, t, [c], f=f, sector=Sector.SHIPBUILDING))
        cs.append(c)
    out = generate_report(ReportInputs(ss, [], cs, run_date="x", live=True, fundamentals_map=fs, lookback_days=365,
                          dod_obligations={"A": 100.0, "B": 300.0, "C": 600.0}))
    sec = out.split("## 6.", 1)[1]
    row = lambda t: next(l for l in sec.splitlines() if l.startswith(f"| {t} |"))
    assert "📉 0.1×" in row("A") and "➡️ 0.3×" in row("B") and "📈 0.6×" in row("C")
    assert "Peer median: 0.30×" in sec
