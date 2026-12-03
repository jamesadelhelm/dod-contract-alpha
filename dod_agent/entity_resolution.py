"""
Entity resolution: maps raw awardee names to public tickers via ticker_map.yaml.
Includes fuzzy matching for common variations.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional, Tuple

import yaml

from dod_agent.config import TICKER_MAP_PATH


def _load_ticker_map(path: Path = TICKER_MAP_PATH) -> dict:
    with open(path, "r") as f:
        raw = yaml.safe_load(f)
    # Normalize all keys to lowercase stripped
    return {k.lower().strip(): v for k, v in raw.items()}


_TICKER_MAP: dict = {}


def _get_map() -> dict:
    global _TICKER_MAP
    if not _TICKER_MAP:
        _TICKER_MAP = _load_ticker_map()
    return _TICKER_MAP


_SUFFIX = r"(inc|llc|l\.l\.c|corp|corporation|incorporated|company|co|ltd|limited|lp|l\.p|llp|l\.l\.p|plc)\.?"


def _normalize(name: str) -> str:
    """
    Normalize a company name for lookup: lowercase, drop a leading "the", and strip
    trailing corporate suffixes (repeatedly, so "Foo Company, Inc." → "foo";
    previously "corporation" was only stripped after a comma).
    """
    name = name.lower().strip()
    name = re.sub(r"^the\s+", "", name)
    name = re.sub(r",\s*the$", "", name)
    prev = None
    while prev != name:
        prev = name
        name = re.sub(rf"[,\s]+{_SUFFIX}$", "", name).strip(" ,")
    return name.strip()


def _tokens(name: str) -> list[str]:
    """Word tokens ('&' kept inside words, e.g. at&t)."""
    return re.findall(r"[a-z0-9&]+", name.lower())


def _token_match(key_toks: list[str], name_toks: list[str]) -> Optional[str]:
    """'prefix' if key tokens start the name, 'inner' if they appear contiguously later."""
    k = len(key_toks)
    if not k or k > len(name_toks):
        return None
    if name_toks[:k] == key_toks:
        return "prefix"
    for i in range(1, len(name_toks) - k + 1):
        if name_toks[i:i + k] == key_toks:
            return "inner"
    return None


def _candidate_keys(name: str) -> list[str]:
    """Generate lookup candidates from a company name."""
    candidates = []
    candidates.append(name.lower().strip())
    normalized = _normalize(name)
    candidates.append(normalized)
    # Drop trailing state abbreviations like ", Groton, Connecticut" artifacts
    if "," in name:
        base = name.split(",")[0].strip().lower()
        candidates.append(base)
        candidates.append(_normalize(base))
    return list(dict.fromkeys(candidates))  # dedup preserving order


def resolve_ticker(awardee_name: str, use_edgar: bool = True) -> Tuple[Optional[str], Optional[str], float]:
    """
    Resolve an awardee name to (ticker, parent_company, confidence).
    Returns (None, None, 0.0) if no match found.
    """
    tmap = _get_map()
    candidates = _candidate_keys(awardee_name)

    for candidate in candidates:
        if candidate in tmap:
            entry = tmap[candidate]
            ticker = entry.get("ticker")
            parent = entry.get("parent")
            confidence = float(entry.get("confidence", 0.8))
            if ticker == "null" or ticker is None:
                # Private company — return parent for reporting
                return None, parent, confidence
            return ticker, parent, confidence

    # Fuzzy: whole-word matching of map keys inside the awardee name.
    # Word boundaries matter — plain substring matching resolved "MOSAIC INC" to
    # SAIC. Subsidiary names usually START with the parent brand ("TEXTRON
    # SYSTEMS", "HUMANA MILITARY HEALTHCARE SERVICES"), so a prefix match is
    # strong evidence; a brand appearing later in the name is weaker and only
    # trusted for multi-word keys ("... LOCKHEED MARTIN ...", not "... PARSONS ...").
    name_toks = _tokens(_normalize(awardee_name))
    best = None  # (score, n_key_tokens, entry)
    for key, entry in tmap.items():
        key_toks = _tokens(_normalize(key))
        kind = _token_match(key_toks, name_toks)
        if kind is None:
            continue
        if kind == "prefix":
            factor = 0.9 if len(key_toks) >= 2 else 0.8
        elif len(key_toks) >= 2:
            factor = 0.75
        else:
            continue
        cand = (factor, len(key_toks), entry)
        # Prefer the stronger match type, then the most specific (longest) key
        if best is None or cand[:2] > best[:2]:
            best = cand

    if best is not None:
        factor, _, entry = best
        ticker = entry.get("ticker")
        parent = entry.get("parent")
        confidence = round(float(entry.get("confidence", 0.8)) * factor, 3)
        if ticker == "null" or ticker is None:
            return None, parent, confidence
        return ticker, parent, confidence

    if not use_edgar:
        return None, None, 0.0

    # ── EDGAR fallback ────────────────────────────────────────────────────────
    # If ticker_map has no entry, try the live SEC company index.
    # Results are cached locally so subsequent runs are instant.
    try:
        from dod_agent.edgar_company_lookup import lookup_ticker_from_edgar
        ticker, company, confidence = lookup_ticker_from_edgar(awardee_name)
        if ticker:
            return ticker, company, confidence
    except Exception:
        pass

    return None, None, 0.0


def reload_ticker_map():
    """Force reload of the ticker map (e.g. after edits)."""
    global _TICKER_MAP
    _TICKER_MAP = _load_ticker_map()
