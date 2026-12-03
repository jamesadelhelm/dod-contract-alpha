"""
Curated-overlay freshness: every entry carries curated_as_of, live runs inherit
it through the overlay, and stale entries are flagged in the report.
"""
import datetime
import json

from dod_agent.config import MOCK_FUNDAMENTALS_PATH
from dod_agent.fundamentals import _overlay
from dod_agent.models import CompanyFundamentals, CompanyScore, ComponentScore, Sector, Verdict
from dod_agent.report import CURATED_STALE_DAYS, curated_age_days
from dod_agent.report.signals import _conviction_checklist


def test_every_curated_entry_is_dated():
    data = json.loads(MOCK_FUNDAMENTALS_PATH.read_text())
    for ticker, entry in data.items():
        d = datetime.date.fromisoformat(entry["curated_as_of"])
        assert d <= datetime.date.today(), ticker


def test_overlay_carries_date_into_live_fundamentals():
    f = CompanyFundamentals(ticker="GD")
    _overlay(f, {"curated_as_of": "2026-01-15"})
    assert f.curated_as_of == "2026-01-15"


def test_age_days():
    ten_days_ago = (datetime.date.today() - datetime.timedelta(days=10)).isoformat()
    assert curated_age_days(CompanyFundamentals(ticker="X", curated_as_of=ten_days_ago)) == 10
    assert curated_age_days(CompanyFundamentals(ticker="X")) is None
    assert curated_age_days(None) is None


def _score():
    c = lambda: ComponentScore(raw=75.0, weight=0.2, explanation="")
    s = CompanyScore(ticker="X", company_name="X", sector=Sector.SHIPBUILDING, buffett_quality=c(),
                     graham_value=c(), dod_stability=c(), management=c(), contract_catalyst=c(),
                     balance_sheet=c(), final_score=75.0, verdict=Verdict.POTENTIALLY_ATTRACTIVE,
                     overall_explanation="")
    s.data_completeness_pct = 100.0
    return s


def test_stale_curated_data_downgrades_checklist():
    old = (datetime.date.today() - datetime.timedelta(days=CURATED_STALE_DAYS + 30)).isoformat()
    row = next(l for l in _conviction_checklist(_score(), CompanyFundamentals(ticker="X", curated_as_of=old), 6.0)
               if l.startswith("| Data confidence"))
    assert "⚠️" in row and "last reviewed" in row


def test_fresh_curated_data_keeps_checklist_clear():
    fresh = datetime.date.today().isoformat()
    row = next(l for l in _conviction_checklist(_score(), CompanyFundamentals(ticker="X", curated_as_of=fresh), 6.0)
               if l.startswith("| Data confidence"))
    assert "✅" in row
