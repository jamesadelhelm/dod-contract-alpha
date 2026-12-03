"""
Unit tests for dod_agent/classify_sector.py, focused on the awardee-name fallback
heuristic used when a contract's description has zero keyword hits.

Regression coverage for a bug where the fallback used plain substring checks
(`w in awardee`) instead of the word-boundary matching (`_kw_hit`) used
everywhere else in the file, causing false positives such as:
  - "Township Solutions Inc" -> Shipbuilding ("ship" substring of "township")
  - "Cybernetics Analytics LLC" -> Cybersecurity ("cyber" substring of
    "cybernetics")
"""
import pytest

from dod_agent.classify_sector import classify_sector
from dod_agent.models import Contract, Sector


def _make_contract(awardee_name: str, description: str = "") -> Contract:
    return Contract(awardee_name=awardee_name, description=description)


class TestAwardeeFallbackHeuristic:
    def test_generic_awardee_name_stays_unclear(self):
        c = _make_contract("Township Solutions Inc", description="general administrative support")
        assert classify_sector(c) == Sector.UNCLEAR

    def test_cybernetics_name_does_not_false_positive_cybersecurity(self):
        c = _make_contract("Cybernetics Analytics LLC", description="general research support")
        assert classify_sector(c) != Sector.CYBERSECURITY

    def test_friendship_name_does_not_false_positive_shipbuilding(self):
        c = _make_contract("Friendship Logistics Group", description="general office supplies")
        assert classify_sector(c) != Sector.SHIPBUILDING

    def test_genuine_health_awardee_still_matches(self):
        c = _make_contract("Acme Medical Services Inc", description="general support services")
        assert classify_sector(c) == Sector.MILITARY_HEALTHCARE

    def test_genuine_naval_awardee_still_matches(self):
        c = _make_contract("Atlantic Marine Corporation", description="general support services")
        assert classify_sector(c) == Sector.SHIPBUILDING

    def test_genuine_cyber_awardee_still_matches(self):
        c = _make_contract("Cyber Defense Group LLC", description="general support services")
        assert classify_sector(c) == Sector.CYBERSECURITY

    def test_security_solutions_phrase_still_matches(self):
        c = _make_contract("Apex Security Solutions LLC", description="general support services")
        assert classify_sector(c) == Sector.CYBERSECURITY


class TestKeywordDescriptionPass:
    def test_submarine_description_classifies_shipbuilding(self):
        c = _make_contract("Generic Corp", description="Virginia-class submarine maintenance support")
        assert classify_sector(c) == Sector.SHIPBUILDING

    def test_engineering_description_does_not_false_positive_aerospace(self):
        # "engine" is an Aerospace keyword; word-boundary matching must not
        # fire on "engineering".
        c = _make_contract("Generic Corp", description="civil engineering and site design services")
        assert classify_sector(c) != Sector.AEROSPACE


# Realistic USAspending-style descriptions. Before weighted voting and plural
# matching, 9 of the first 25 were misclassified (e.g. HELICOPTERS → Unclear,
# "AIRCRAFT MAINTENANCE AND LOGISTICS" → Logistics, ELECTRONIC WARFARE →
# Infrastructure, JET FUEL → Energy / Nuclear).
_REALISTIC = [
    ("F-35 LIGHTNING II LOT 18 PRODUCTION", "Aerospace"),
    ("IGF::OT::IGF DDG 51 CLASS SHIP REPAIR AND MAINTENANCE", "Shipbuilding"),
    ("AIRCRAFT MAINTENANCE AND LOGISTICS SUPPORT FOR KC-135", "Aerospace"),
    ("C-130J AIRCRAFT ENGINE SUSTAINMENT", "Aerospace"),
    ("STANDARD MISSILE-6 PRODUCTION", "Traditional Defense Prime"),
    ("TRICARE EAST REGION MANAGED CARE SUPPORT", "Military Healthcare"),
    ("NAVAL NUCLEAR PROPULSION REACTOR COMPONENTS", "Energy / Nuclear"),
    ("ENTERPRISE IT SERVICES AND HELP DESK", "Cloud / IT Services"),
    ("CYBERSECURITY OPERATIONS CENTER SUPPORT", "Cybersecurity"),
    ("GPS III SATELLITE PRODUCTION", "Space"),
    ("MILITARY CONSTRUCTION BARRACKS", "Infrastructure / Construction"),
    ("COVID-19 VACCINE DOSES", "Pharmaceutical / Biotech"),
    ("JOINT LIGHT TACTICAL VEHICLE PRODUCTION", "Industrial Components"),
    ("155MM ARTILLERY PROJECTILE METAL PARTS", "Traditional Defense Prime"),
    ("COLUMBIA CLASS SUBMARINE CONSTRUCTION", "Shipbuilding"),
    ("UH-60M BLACK HAWK HELICOPTERS MULTIYEAR", "Aerospace"),
    ("DEFENSE FUEL SUPPLY JET FUEL JP-8", "Logistics"),
    ("SPACE DEVELOPMENT AGENCY TRANCHE 2 TRANSPORT LAYER", "Space"),
    ("ELECTRONIC WARFARE POD UPGRADES", "Traditional Defense Prime"),
    ("RADAR SYSTEM SUSTAINMENT", "Traditional Defense Prime"),
    ("SUBSISTENCE PRIME VENDOR FOOD DISTRIBUTION", "Logistics"),
    ("ARMY CONTRACTING COMMAND AWARD FOR AMMUNITION", "Traditional Defense Prime"),
    ("ANTI-MISSILE DEFENSE INTERCEPTORS", "Traditional Defense Prime"),
    ("ENVIRONMENTAL REMEDIATION AT FORMERLY USED DEFENSE SITES", "Infrastructure / Construction"),
    ("CVN 79 AIRCRAFT CARRIER CONSTRUCTION", "Shipbuilding"),
]


@pytest.mark.parametrize("desc, expected", _REALISTIC)
def test_realistic_descriptions(desc, expected):
    assert classify_sector(Contract(awardee_name="X CORP", description=desc)).value == expected


def test_plural_matches_but_prefix_words_do_not():
    from dod_agent.classify_sector import _kw_hit
    assert _kw_hit("helicopter", "uh-60 helicopters")
    assert _kw_hit("missile", "anti-missile defense")
    assert not _kw_hit("engine", "engineering services")


# Live-data cases (USAspending descriptions carry "PSC: …" / "NAICS: …" segments).
_LIVE = [
    ("MANAGED HEALTH CARE PLAN SERVICES FROM A DESIGNATED PROVIDER | PSC: MEDICAL- MANAGED HEALTHCARE",
     "Military Healthcare"),   # "carrier" used to send these to Shipbuilding
    ("MK7 LE2 SYSTEM REQUIREMENTS | PSC: MAINT/REPAIR/REBUILD OF EQUIPMENT- GUIDED MISSILES | NAICS: ENGINEERING SERVICES",
     "Traditional Defense Prime"),
    ("REPLACE PRIMARY AND SECONDARY OVERHEAD ELECTRICAL DISTRIBUTION FEEDERS WITH NEW UNDERGROUND CIRCUIT "
     "CONDUCTORS | PSC: CONSTRUCTION OF OTHER UTILITIES", "Infrastructure / Construction"),
    ("SUSTAINMENT SUPPORT | PSC: MISCELLANEOUS AIRCRAFT ACCESSORIES AND COMPONENTS", "Aerospace"),
    ("TRANSPORTATION SERVICES | PSC: TRANSPORTATION/TRAVEL/RELOCATION- TRANSPORTATION: MOTOR FREIGHT", "Logistics"),
    ("NEXT GEN OPIR | PSC: SPACE VEHICLES", "Space"),
    ("COBALT DELIVERY ORDER 1 | PSC: NONFERROUS BASE METAL REFINERY AND INTERMEDIATE FORMS", "Industrial Components"),
    ("CONSTRUCTION OF DRY DOCK | PSC: CONSTRUCTION OF SHIP CONSTRUCTION AND REPAIR FACILITIES",
     "Infrastructure / Construction"),
]


@pytest.mark.parametrize("desc, expected", _LIVE)
def test_live_psc_descriptions(desc, expected):
    assert classify_sector(Contract(awardee_name="X CORP", description=desc)).value == expected


def test_generic_psc_defers_to_text():
    desc = "F-35 LOT 18 SUSTAINMENT | PSC: NATIONAL DEFENSE R&D SERVICES; DEPARTMENT OF DEFENSE"
    assert classify_sector(Contract(awardee_name="X CORP", description=desc)).value == "Aerospace"


@pytest.mark.parametrize("desc, expected", [
    ("GROUND-BASED STRATEGIC DETERRENT (GBSD) EMD | PSC: NATIONAL DEFENSE R&D SERVICES; ATOMIC ENERGY "
     "DEFENSE ACTIVITIES; R&D ADMINISTRATIVE EXPENSES", "Traditional Defense Prime"),
    ("WILD IRIS | PSC: TRANSPORTATION/TRAVEL/RELOCATION- TRANSPORTATION: SPACE TRANSPORTATION/LAUNCH", "Space"),
    ("NAVAL REACTORS | PSC: NUCLEAR REACTORS", "Energy / Nuclear"),
])
def test_live_rule_regressions(desc, expected):
    # Found in a second live run: Sentinel ICBM R&D landed in Energy / Nuclear and
    # launch services in Logistics.
    assert classify_sector(Contract(awardee_name="X CORP", description=desc)).value == expected
