"""
config.py integrity: values that are silently ignored or mis-weighted when wrong.
"""
import pytest

from dod_agent import config
from dod_agent.models import Sector
from dod_agent.report import RISK_CLUSTERS


def test_score_weights_sum_to_one():
    assert sum(config.SCORE_WEIGHTS.values()) == pytest.approx(1.0)


def test_verdict_thresholds_descend():
    t = config.VERDICT_THRESHOLDS
    assert t["strong_candidate"] > t["potentially_attractive"] > t["watchlist"] > t["low_conviction"]


def test_sector_overrides_are_valid_sectors():
    valid = {s.value for s in Sector}
    bad = {k: v for k, v in config.TICKER_SECTOR_OVERRIDES.items() if v not in valid}
    assert not bad, f"invalid sector names in TICKER_SECTOR_OVERRIDES: {bad}"


def test_sector_keyword_groups_map_to_sectors():
    valid = {s.value for s in Sector}
    assert set(config.SECTOR_KEYWORDS) <= valid


def test_specialist_band_is_ordered():
    st = config.SPECIALIST_TIER
    assert 0 < st["market_cap_floor_millions"] < st["market_cap_ceiling_millions"] \
        <= st["sole_source_ceiling_override_millions"]


def test_gov_revenue_percentages_in_range():
    assert all(0 <= v <= 100 for v in config.CURATED_GOV_REVENUE_PCT.values())


def test_risk_cluster_caps_fit_under_full_position_sum():
    assert all(0 < c["cap_pct"] <= 100 for c in RISK_CLUSTERS.values())


def test_edgar_cik_map_downloaded_once(monkeypatch):
    from dod_agent import edgar
    calls = {"n": 0}

    class _Resp:
        def json(self):
            return {"0": {"ticker": "GD", "cik_str": 40533}, "1": {"ticker": "HII", "cik_str": 1501585}}

    def fake_get(*a, **k):
        calls["n"] += 1
        return _Resp()

    monkeypatch.setattr(edgar, "_TICKER_CIK_CACHE", {})
    monkeypatch.setattr(edgar, "RATE_LIMIT", 0)
    monkeypatch.setattr(edgar.requests, "get", fake_get)
    assert edgar._get_cik("GD") == "0000040533"
    assert edgar._get_cik("hii") == "0001501585"
    assert calls["n"] == 1
