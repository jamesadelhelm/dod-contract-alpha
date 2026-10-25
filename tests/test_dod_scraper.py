"""
defense.gov announcement parsing (--source live), against fixture HTML in the
published format. Regressions: contract values came out in dollars instead of
millions (×1,000,000), the default listing URL never reached an announcement,
and the "award date" captured was actually the completion date.
"""
from pathlib import Path

import pytest

from src import parse_contracts as pc
from src.models import ContractType

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def contracts():
    return pc.parse_dod_announcement_html((FIX / "dod_announcement.html").read_text())


def _by(contracts, name):
    return next(c for c in contracts if c.awardee_name.startswith(name))


def test_parses_single_awardee_paragraphs_only(contracts):
    names = [c.awardee_name for c in contracts]
    assert names == ["Lockheed Martin Corp.", "Electric Boat Corp.", "Atlantic Diving Supply Inc."]


def test_values_are_in_millions(contracts):
    assert _by(contracts, "Lockheed").contract_value == pytest.approx(4513.215)
    assert _by(contracts, "Electric Boat").contract_value == pytest.approx(517.262)


def test_funded_amount_and_completion(contracts):
    lmt = _by(contracts, "Lockheed")
    assert lmt.funded_amount == pytest.approx(1200.5)
    assert lmt.completion_date == "2029-12-31"
    assert lmt.award_date == "2026-10-24"   # the announcement date, not the completion date
    assert lmt.contract_type == ContractType.MODIFICATION


def test_branch_from_headings_and_contracting_activity(contracts):
    lmt, eb, ads = _by(contracts, "Lockheed"), _by(contracts, "Electric Boat"), _by(contracts, "Atlantic")
    assert (lmt.branch, eb.branch, ads.branch) == ("Army", "Navy", "DLA")
    assert eb.agency == "Naval Sea Systems Command"


def test_sole_source_and_competition_detection(contracts):
    eb, ads = _by(contracts, "Electric Boat"), _by(contracts, "Atlantic")
    assert eb.is_sole_source and not eb.is_competitive
    assert ads.is_competitive and not ads.is_sole_source
    assert eb.completion_date == "2035-12-01"
    assert eb.pricing_type == "Cost-Plus"


def test_idiq_detection(contracts):
    ads = _by(contracts, "Atlantic")
    assert ads.is_idiq and ads.pricing_type == "Fixed-Price"


@pytest.mark.parametrize("number, unit, expected", [
    ("4,513,215,000", None, 4513.215), ("517", "million", 517.0), ("1.2", "billion", 1200.0),
])
def test_to_millions(number, unit, expected):
    assert pc._to_millions(number, unit) == pytest.approx(expected)


def test_listing_page_follows_latest_announcement(monkeypatch):
    pages = {
        "https://www.defense.gov/News/Contracts/": (FIX / "dod_listing.html").read_text(),
        "https://www.defense.gov/News/Contracts/Contract/Article/4012345/": (FIX / "dod_announcement.html").read_text(),
    }
    fetched = []

    def fake_get(url):
        fetched.append(url)
        return pages[url]
    monkeypatch.setattr(pc, "_http_get", fake_get)
    result = pc.parse_from_dod_html("https://www.defense.gov/News/Contracts/")
    assert len(result) == 3
    assert fetched[-1].endswith("/Article/4012345/")


def test_fetch_failure_raises_connection_error(monkeypatch):
    def boom(url):
        raise OSError("403")
    monkeypatch.setattr(pc, "_http_get", boom)
    with pytest.raises(ConnectionError):
        pc.parse_from_dod_html("https://www.defense.gov/News/Contracts/")
