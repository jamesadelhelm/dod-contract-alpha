"""
Awardee → ticker resolution (curated map passes; EDGAR fallback disabled).

Regressions:
  * The "prefix" pass was unreachable (an elif behind a substring check that
    always matched first), so subsidiaries named "<Brand> <qualifier>" — the
    README's own example HUMANA GOVERNMENT BUSINESS → HUM — fell through.
  * Substring matching ignored word boundaries: "MOSAIC INC" → SAIC.
  * "corporation" was only stripped after a comma, so BATH IRON WORKS
    CORPORATION missed its exact key.
"""
import pytest
import yaml

from dod_agent import entity_resolution as er
from dod_agent.config import TICKER_MAP_PATH


@pytest.fixture(autouse=True)
def _no_edgar(monkeypatch):
    import dod_agent.edgar_company_lookup as ecl
    monkeypatch.setattr(ecl, "lookup_ticker_from_edgar", lambda name, **k: (None, None, 0.0))


@pytest.mark.parametrize("awardee, ticker", [
    ("HUMANA GOVERNMENT BUSINESS INC", "HUM"),
    ("HUMANA MILITARY HEALTHCARE SERVICES", "HUM"),
    ("TEXTRON SYSTEMS", "TXT"),
    ("KBR WYLE SERVICES, LLC", "KBR"),
    ("SAIC GEMINI INC", "SAIC"),
    ("BWXT NUCLEAR OPERATIONS", "BWXT"),
    ("OSHKOSH DEFENSE, LLC", "OSK"),
    ("HONEYWELL FEDERAL MANUFACTURING", "HON"),
    ("LOCKHEED MARTIN SPACE", "LMT"),
    ("THE BOEING COMPANY", "BA"),
    ("AEROJET ROCKETDYNE", "LHX"),
])
def test_subsidiary_names_resolve(awardee, ticker):
    assert er.resolve_ticker(awardee)[0] == ticker


@pytest.mark.parametrize("awardee", ["MOSAIC INC", "MOSAIC TECHNOLOGIES GROUP", "AMERICAN SYSTEMS CORPORATION"])
def test_no_match_inside_other_words(awardee):
    assert er.resolve_ticker(awardee)[0] is None


def test_private_suppression_beats_shorter_public_brand():
    ticker, parent, _ = er.resolve_ticker("PARSONS ELECTRIC LLC")
    assert ticker is None and "Parsons Electric" in parent


def test_exact_match_after_suffix_stripping_keeps_full_confidence():
    assert er.resolve_ticker("BATH IRON WORKS CORPORATION") == ("GD", "General Dynamics", 1.0)


def test_inner_single_word_brand_is_not_trusted():
    # A single-word brand in the middle of a name is too ambiguous to map.
    assert er.resolve_ticker("NORTHERN KBR HOLDINGS")[0] is None


def test_prefix_matches_are_discounted():
    _, _, conf = er.resolve_ticker("TEXTRON SYSTEMS")
    assert 0.7 <= conf < 1.0


@pytest.mark.parametrize("raw, norm", [
    ("Foo Company, Inc.", "foo"),
    ("The Boeing Company", "boeing"),
    ("BOEING COMPANY, THE", "boeing"),
    ("Bath Iron Works Corporation", "bath iron works"),
])
def test_normalize(raw, norm):
    assert er._normalize(raw) == norm


def test_ticker_map_entries_are_well_formed():
    m = yaml.safe_load(TICKER_MAP_PATH.read_text())
    for key, entry in m.items():
        assert isinstance(entry, dict), key
        assert "ticker" in entry and "parent" in entry, key
        assert 0 < float(entry["confidence"]) <= 1.0, key


@pytest.mark.parametrize("awardee", [
    "C AND C JOINT VENTURES LLC", "FLATIRON-AECON JOINT VENTURE", "KIEWIT-ALBERICI SIOP MACC AJV",
    "DRAGADOS/HAWAIIAN DREDGING/ORION JV",
])
def test_edgar_fallback_skips_joint_ventures(awardee, monkeypatch):
    import dod_agent.edgar_company_lookup as ecl
    monkeypatch.undo()  # use the real EDGAR lookup (the autouse fixture stubs it)
    monkeypatch.setattr(ecl, "_get_index", lambda: [{"ticker": "JYNT", "title": "JOINT Corp",
                                                     "norm": "joint", "compact": "joint"}])
    assert ecl.lookup_ticker_from_edgar(awardee) == (None, None, 0.0)


@pytest.mark.parametrize("awardee, ticker", [
    ("DYNETICS, INC.", "LDOS"), ("DELL MARKETING L.P.", "DELL"),
    ("NOVA GROUP, INC.", None), ("GRIFFON AEROSPACE, INC.", None),
])
def test_live_run_mappings(awardee, ticker):
    assert er.resolve_ticker(awardee)[0] == ticker


@pytest.mark.parametrize("awardee, ticker", [
    ("METRO MACHINE CORP.", "GD"),
    ("BAE SYSTEMS MARITIME SOLUTIONS NORFOLK INC", None),
    ("AIRBUS US SPACE & DEFENSE INC", None),
])
def test_coverage_gap_mappings(awardee, ticker):
    assert er.resolve_ticker(awardee)[0] == ticker
