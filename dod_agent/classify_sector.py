"""
Classifies contracts into sectors based on description keywords and awardee context.
"""

from __future__ import annotations

import re

from dod_agent.config import GENERIC_SECTOR_KEYWORDS, PSC_SECTOR_RULES, SECTOR_KEYWORDS
from dod_agent.models import Contract, Sector

_GENERIC = {k.lower() for k in GENERIC_SECTOR_KEYWORDS}
_GENERIC_WEIGHT = 0.5
_PSC_RULES = [(re.compile(pat), sector) for pat, sector in PSC_SECTOR_RULES]
_PSC_WEIGHT, _NAICS_WEIGHT = 3.0, 2.0


def _code_sector(description: str, label: str) -> str | None:
    """Sector implied by a 'PSC: …' / 'NAICS: …' segment of a USAspending description."""
    m = re.search(label + r": ([^|]+)", description)
    if not m:
        return None
    text = m.group(1).upper()
    for pat, sector in _PSC_RULES:
        if pat.search(text):
            return sector
    return None


def _kw_hit(kw: str, text: str) -> bool:
    """
    Whole-word keyword match, tolerant of a plural "s"/"es" — prevents 'engine'
    from matching 'engineering' while letting 'helicopter' match 'HELICOPTERS'.
    """
    pattern = r"\b" + re.escape(kw.lower()) + r"(?:e?s)?\b"
    return bool(re.search(pattern, text))


def classify_sector(contract: Contract) -> Sector:
    """
    Score each sector by keyword hits in description + keywords list.
    Returns the highest-scoring sector.
    """
    search_text = " ".join([
        contract.description.lower(),
        " ".join(contract.keywords).lower(),
        (contract.awardee_name or "").lower(),
        (contract.agency or "").lower(),
    ])

    scores: dict[str, float] = {}
    specific: dict[str, int] = {}
    for sector_name, keywords in SECTOR_KEYWORDS.items():
        hit_kws = [kw for kw in keywords if _kw_hit(kw, search_text)]
        hits = sum(_GENERIC_WEIGHT if kw.lower() in _GENERIC else 1.0 for kw in hit_kws)
        if hits:
            scores[sector_name] = hits
            specific[sector_name] = sum(1 for kw in hit_kws if kw.lower() not in _GENERIC)
    for label, weight in (("PSC", _PSC_WEIGHT), ("NAICS", _NAICS_WEIGHT)):
        code_sector = _code_sector(contract.description or "", label)
        if code_sector:
            scores[code_sector] = scores.get(code_sector, 0.0) + weight
            specific[code_sector] = specific.get(code_sector, 0) + 1

    if not scores:
        # Try awardee-based heuristics. Uses the same word-boundary matching as
        # the primary keyword pass above — plain substring checks here would
        # misclassify e.g. "Township Solutions Inc" as Shipbuilding ("ship" is
        # a substring of "township") or "Cybernetics Analytics LLC" as
        # Cybersecurity ("cyber" is a substring of "cybernetics").
        awardee = contract.awardee_name.lower()
        if any(_kw_hit(w, awardee) for w in ["health", "medical", "pharma", "hospital", "clinical"]):
            return Sector.MILITARY_HEALTHCARE
        if any(_kw_hit(w, awardee) for w in ["ship", "marine", "naval"]):
            return Sector.SHIPBUILDING
        if any(_kw_hit(w, awardee) for w in ["cyber", "security solutions"]):
            return Sector.CYBERSECURITY
        return Sector.UNCLEAR

    # Ties: prefer the sector with more specific (non-generic) evidence
    best = max(scores, key=lambda k: (scores[k], specific.get(k, 0)))

    # Map display name to Sector enum
    _MAP = {
        "Shipbuilding": Sector.SHIPBUILDING,
        "Aerospace": Sector.AEROSPACE,
        "Space": Sector.SPACE,
        "Cybersecurity": Sector.CYBERSECURITY,
        "AI / Data / Software": Sector.AI_DATA_SOFTWARE,
        "Cloud / IT Services": Sector.CLOUD_IT_SERVICES,
        "Military Healthcare": Sector.MILITARY_HEALTHCARE,
        "Pharmaceutical / Biotech": Sector.PHARMACEUTICAL_BIOTECH,
        "Medical Devices": Sector.MEDICAL_DEVICES,
        "Logistics": Sector.LOGISTICS,
        "Energy / Nuclear": Sector.ENERGY_NUCLEAR,
        "Infrastructure / Construction": Sector.INFRASTRUCTURE_CONSTRUCTION,
        "Traditional Defense Prime": Sector.TRADITIONAL_DEFENSE_PRIME,
        "Industrial Components": Sector.INDUSTRIAL_COMPONENTS,
        "Consulting / Services": Sector.CONSULTING_SERVICES,  # was missing — fell through to UNCLEAR
    }
    return _MAP.get(best, Sector.UNCLEAR)
