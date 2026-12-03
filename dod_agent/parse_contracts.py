"""
Contract parsing module.
- parse_from_json: load from sample_contracts.json (or any list of dicts)
- parse_from_dod_html: scrape live DoD contracts page
- enrich_contract: add entity resolution + sector classification
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import List, Optional

from dod_agent.classify_sector import classify_sector
from dod_agent.config import DOD_CONTRACTS_URL, SAMPLE_CONTRACTS_PATH
from dod_agent.entity_resolution import resolve_ticker
from dod_agent.models import Contract, ContractType

log = logging.getLogger(__name__)

# ── Helpers ──────────────────────────────────────────────────────────────────

def _parse_contract_type(text: str) -> ContractType:
    t = text.lower()
    if "modification" in t:
        return ContractType.MODIFICATION
    if "option" in t and "exercis" in t:
        return ContractType.OPTION_EXERCISE
    if "idiq" in t or "indefinite-delivery" in t or "indefinite delivery" in t:
        return ContractType.IDIQ
    if "delivery order" in t:
        return ContractType.DELIVERY_ORDER
    if "task order" in t:
        return ContractType.TASK_ORDER
    if "sole source" in t or "sole-source" in t:
        return ContractType.SOLE_SOURCE
    if "firm-fixed-price" in t or "cost-plus" in t or "cost plus" in t or "new award" in t:
        return ContractType.NEW_AWARD
    return ContractType.UNKNOWN


def _detect_is_idiq(text: str, ct: ContractType) -> bool:
    t = text.lower()
    return ct == ContractType.IDIQ or "idiq" in t or "indefinite-delivery" in t


def _detect_sole_source(text: str, ct: ContractType) -> bool:
    return ct == ContractType.SOLE_SOURCE or "sole-source" in text.lower() or "sole source" in text.lower()


def _detect_competitive(text: str) -> bool:
    t = text.lower()
    return any(w in t for w in ["competitive", "full and open competition", "solicitation"])


def _detect_pricing_type(text: str) -> Optional[str]:
    t = text.lower()
    if "firm-fixed-price" in t or "firm fixed price" in t or " ffp" in t:
        return "Fixed-Price"
    if "cost-plus" in t or "cost plus" in t or "cpff" in t or "cpaf" in t or "cpif" in t:
        return "Cost-Plus"
    if "time-and-materials" in t or "time and materials" in t or " t&m" in t:
        return "T&M"
    return None


# ── Parse from JSON file ──────────────────────────────────────────────────────

def parse_from_json(path: Path = SAMPLE_CONTRACTS_PATH) -> List[Contract]:
    with open(path, "r") as f:
        return parse_from_json_list(json.load(f))


# ── Parse from live DoD HTML ──────────────────────────────────────────────────

# defense.gov publishes one announcement per business day: agency headings
# (ARMY, NAVY, …) followed by one paragraph per award, e.g.
#   "Lockheed Martin Corp., Grand Prairie, Texas, was awarded a $4,513,215,000
#    modification (P00076) to contract W31P4Q-19-C-0089 for GMLRS production.
#    Work will be performed in Grand Prairie, with an estimated completion date of
#    Dec. 31, 2029. Fiscal 2024 procurement funds in the amount of $1,200,000,000
#    were obligated at the time of the award. Army Contracting Command, Redstone
#    Arsenal, Alabama, is the contracting activity."

_AGENCY_HEADINGS = {
    "ARMY": "Army", "NAVY": "Navy", "AIR FORCE": "Air Force", "SPACE FORCE": "Space Force",
    "MARINE CORPS": "Marine Corps", "DEFENSE LOGISTICS AGENCY": "DLA",
    "MISSILE DEFENSE AGENCY": "MDA", "DEFENSE HEALTH AGENCY": "DHA",
    "DEFENSE INFORMATION SYSTEMS AGENCY": "DISA", "U.S. SPECIAL OPERATIONS COMMAND": "SOCOM",
    "DEFENSE THREAT REDUCTION AGENCY": "DTRA", "WASHINGTON HEADQUARTERS SERVICES": "WHS",
    "DEFENSE ADVANCED RESEARCH PROJECTS AGENCY": "DARPA", "U.S. TRANSPORTATION COMMAND": "TRANSCOM",
}
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_DATE_RE = r"((?:Jan|Feb|March|Mar|April|Apr|May|June|Jun|July|Jul|Aug|Sept|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(?:\d{1,2},\s+)?\d{4})"
_AMOUNT_RE = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.IGNORECASE)


def _to_millions(number: str, unit: Optional[str]) -> float:
    """'$4,513,215,000' → 4513.215; '$517 million' → 517; '$1.2 billion' → 1200."""
    value = float(number.replace(",", ""))
    if unit and unit.lower() == "billion":
        return value * 1000.0
    if unit and unit.lower() == "million":
        return value
    return value / 1_000_000.0


def _iso_date(text: str) -> Optional[str]:
    """'Dec. 31, 2029' → '2029-12-31'; 'December 2035' → '2035-12-01'."""
    m = re.match(r"([A-Za-z]+)\.?\s+(?:(\d{1,2}),\s+)?(\d{4})", text.strip())
    if not m or m.group(1)[:3].lower() not in _MONTHS:
        return None
    month = _MONTHS[m.group(1)[:3].lower()]
    day = int(m.group(2)) if m.group(2) else 1
    return f"{int(m.group(3)):04d}-{month:02d}-{day:02d}"


def parse_dod_award_paragraph(text: str, branch: Optional[str] = None,
                              announcement_date: Optional[str] = None) -> Optional[Contract]:
    """Parse one defense.gov award paragraph; None if it isn't a single-awardee award."""
    text = " ".join(text.split())
    if "$" not in text or not re.search(r"\b(awarded|award)\b", text, re.IGNORECASE):
        return None
    if re.match(r"(the following|each of the following)", text, re.IGNORECASE):
        return None  # multi-awardee lists: no single company to attribute value to
    head = re.split(r"\b(?:is|was|has been|have been|are|were)\b(?: each)? (?:awarded|issued)", text, maxsplit=1)[0]
    if ";" in head or re.search(r"\b(?:are|were|have been)\b(?: each)? awarded", text[:len(head) + 30]):
        # "A, City (N…); B, City (N…); and C … are awarded a shared $X ceiling" — a
        # multiple-award vehicle; the value isn't attributable to any one company.
        return None

    awardee = text.split(",", 1)[0].strip()
    if not awardee or len(awardee) > 120 or re.search(r"\b(awarded|award)\b", awardee, re.IGNORECASE):
        return None

    amt = _AMOUNT_RE.search(text)
    if not amt:
        return None
    value_m = _to_millions(amt.group(1), amt.group(2))

    # Obligated funding: sum every "$X" in the obligation sentence up to the word
    # "obligated" ("O&M funds in the amount of $582,062 (97%); and shipbuilding funds
    # in the amount of $15,838 (3%), was obligated …, of which $15,838 expired").
    funded_m = None
    om = re.search(r"([^.]*?)\b(?:were|was|are|is|will be|have been|has been) obligated", text, re.IGNORECASE)
    if om and "$" in om.group(1):
        amounts = re.findall(r"\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", om.group(1), re.IGNORECASE)
        if amounts:
            funded_m = sum(_to_millions(n, u) for n, u in amounts)
    elif re.search(r"funding will not be obligated|no funds (?:are|will be) obligated", text, re.IGNORECASE):
        funded_m = 0.0

    completion = None
    cm = re.search(r"(?:completion date of|completed (?:by|on|in)|complete (?:in|by))\s+" + _DATE_RE, text, re.IGNORECASE)
    if cm:
        completion = _iso_date(cm.group(1))

    agency = None
    am = re.search(r"^(.*?),? (?:is|are) the contracting activit", text)
    if am:
        # Last sentence before "is the contracting activity" ("D.C." has no
        # space after its periods, so it doesn't count as a sentence break).
        sentence = re.split(r"\.\s+(?=[A-Z*])", am.group(1))[-1]
        agency = sentence.split(", ")[0].strip() or None

    sole = bool(re.search(r"sole[- ]source|not competitively procured|2304\(c\)\(1\)|3204\(a\)\(1\)",
                          text, re.IGNORECASE))
    competitive = bool(re.search(r"competitively procured|offers? (?:were |was )?received|full and open",
                                 text, re.IGNORECASE)) and not sole

    awarded = re.search(r"\(Awarded " + _DATE_RE + r"\)", text)
    if awarded:
        announcement_date = _iso_date(awarded.group(1)) or announcement_date

    ct = _parse_contract_type(text)
    desc = text[:1000]
    return Contract(
        awardee_name=awardee,
        contract_value=round(value_m, 3),
        funded_amount=round(funded_m, 3) if funded_m is not None else None,
        contract_type=ct,
        agency=agency or branch,
        branch=branch,
        description=desc,
        completion_date=completion,
        award_date=announcement_date,
        is_sole_source=sole,
        is_competitive=competitive,
        is_idiq=_detect_is_idiq(text, ct),
        raw_text=text,
        pricing_type=_detect_pricing_type(text),
    )


def parse_dod_announcement_html(html: str) -> List[Contract]:
    """Parse a defense.gov daily contracts announcement page into Contracts."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    title = soup.find("h1") or soup.find("title")
    announcement_date = None
    if title:
        dm = re.search(_DATE_RE, title.get_text(" "))
        announcement_date = _iso_date(dm.group(1)) if dm else None

    body = soup.find("div", class_="body") or soup.find("div", class_="body-copy") or soup.body or soup
    contracts, branch = [], None
    for el in body.find_all(["p", "h2", "h3", "h4", "strong"]):
        if el.name == "strong" and el.find_parent("p"):
            continue  # handled with its paragraph
        text = " ".join(el.get_text(" ").split())
        heading = text.upper().rstrip(":")
        if heading in _AGENCY_HEADINGS:
            branch = _AGENCY_HEADINGS[heading]
            continue
        c = parse_dod_award_paragraph(text, branch=branch, announcement_date=announcement_date)
        if c:
            contracts.append(c)
    return contracts


def _http_get(url: str) -> str:
    try:
        from curl_cffi import requests as cf_requests  # browser TLS fingerprint; defense.gov blocks bots
        resp = cf_requests.get(url, impersonate="chrome120", timeout=15)
    except ImportError:
        import requests
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
    resp.raise_for_status()
    return resp.text


def parse_from_dod_html(url: str = DOD_CONTRACTS_URL, max_contracts: int = 500) -> List[Contract]:
    """
    Scrape defense.gov contract announcements. `url` may be a single day's
    announcement or the Contracts listing page, in which case the most recent
    announcement linked from it is fetched. Requires beautifulsoup4.
    Raises ConnectionError when the page can't be fetched.
    """
    try:
        html = _http_get(url)
    except Exception as e:
        raise ConnectionError(f"Could not fetch DoD contracts page: {e}") from e

    contracts = parse_dod_announcement_html(html)
    if not contracts:
        # Listing page → follow the newest "Contracts for <date>" article. The site moved
        # to war.gov and renders the list with a JS component that carries the link in
        # an article-url="…" attribute rather than href.
        m = re.search(r'(?:href|article-url)="((?:https://www\.(?:defense|war)\.gov)?/News/Contracts/Contract/Article/\d+/?[^"]*)"', html)
        if m:
            article = m.group(1)
            if article.startswith("/"):
                article = "https://www.war.gov" + article
            try:
                contracts = parse_dod_announcement_html(_http_get(article))
            except Exception as e:
                raise ConnectionError(f"Could not fetch DoD announcement {article}: {e}") from e
    return contracts[:max_contracts]


# ── Enrich contracts ──────────────────────────────────────────────────────────

def enrich_contracts(contracts: List[Contract]) -> List[Contract]:
    """
    Add ticker mapping and sector classification to each contract.
    """
    enriched = []
    for c in contracts:
        ticker, parent, confidence = resolve_ticker(c.awardee_name)
        c.ticker = ticker
        c.parent_company = parent
        c.ticker_confidence = confidence
        c.sector = classify_sector(c)
        enriched.append(c)
    return enriched


def _warn_fallback(note: str) -> None:
    """Console banner for a live-source failure — hard to miss in a terminal or cron log."""
    log.warning("")
    log.warning("=" * 60)
    log.warning("  ⚠️  WARNING: live contract data unavailable")
    log.warning(f"  {note}")
    if "Remote end closed connection" in note or "Connection aborted" in note:
        log.warning("  USAspending is refusing connections — usually temporary rate limiting after")
        log.warning("  many requests. Wait 15–60 minutes and re-run.")
    log.warning("  The report is based on BUNDLED DEMO DATA, not live awards.")
    log.warning("  Do not act on this output until a live run succeeds.")
    log.warning("=" * 60)
    log.warning("")


def load_and_enrich(source: str = "mock", days_back: Optional[int] = None) -> tuple[List[Contract], Optional[str]]:
    """
    Main entry: load contracts from 'mock', 'live' (defense.gov), or 'usaspending'.
    source='usaspending': fetch DoD obligations from the USAspending.gov API (best structured data)
    source='live'       : scrape defense.gov HTML (good for same-day announcements)
    source='mock'       : use sample_contracts.json (offline / testing)

    days_back (usaspending only): rolling window of the last N days (default 365 —
    DoD data is published ~90 days late, so short windows are thin).

    Returns (contracts, fallback_note). fallback_note is None on a clean load; when
    a requested live source fails and the loader falls back to the bundled
    sample contracts, fallback_note explains what happened so the caller can
    surface it in the report — a console-only warning is too easy to miss, and a
    "live" run silently backed by stale demo data is a data-integrity risk.
    """
    fallback_note = None
    if source == "usaspending":
        try:
            from dod_agent.fetch_usaspending import load_from_usaspending
            raw_dicts = load_from_usaspending(days_back=days_back)
            raw_contracts = parse_from_json_list(raw_dicts)
            enriched = enrich_contracts(raw_contracts)
            try:
                import datetime as _dt

                from dod_agent.fetch_usaspending import (
                    LAST_FETCH_META,
                    fetch_recipient_obligations,
                    obligations_by_ticker,
                )
                start = _dt.date.fromisoformat(LAST_FETCH_META["start"])
                end = _dt.date.fromisoformat(LAST_FETCH_META["end"])
                LAST_FETCH_META["obligations_by_ticker"] = obligations_by_ticker(
                    fetch_recipient_obligations(start, end))
            except Exception as e:
                log.warning(f"[USAspending] ⚠️  Recipient obligation totals unavailable ({e})")
            try:
                from dod_agent.fetch_usaspending import enrich_competition
                n = enrich_competition(enriched)
                log.info(f"[USAspending] Pricing / competition details for {n} awards")
            except Exception as e:
                log.warning(f"[USAspending] ⚠️  Competition details unavailable ({e})")
            return enriched, None
        except Exception as e:
            fallback_note = (
                f"USAspending fetch failed ({e}) — this run used the bundled "
                "sample_contracts.json demo data instead of live contract awards."
            )
            _warn_fallback(f"USAspending: {e}")
            raw_contracts = parse_from_json()
    elif source == "live":
        try:
            raw_contracts = parse_from_dod_html()
            if not raw_contracts:
                raise ConnectionError("no contract announcements found on the page")
        except Exception as e:
            fallback_note = (
                f"defense.gov scrape failed ({e}) — this run used the bundled "
                "sample_contracts.json demo data instead of live contract awards."
            )
            _warn_fallback(f"defense.gov: {e}")
            raw_contracts = parse_from_json()
    else:
        raw_contracts = parse_from_json()
    return enrich_contracts(raw_contracts), fallback_note


def parse_from_json_list(raw_list: list) -> List[Contract]:
    """Parse a list of dicts (same format as sample_contracts.json)."""
    contracts = []
    for raw in raw_list:
        ct = _parse_contract_type(raw.get("contract_type", ""))
        desc = raw.get("description", "")
        c = Contract(
            awardee_name=raw.get("awardee_name", "Unknown"),
            contract_value=float(raw.get("contract_value", 0)),
            funded_amount=raw.get("funded_amount"),
            contract_type=ct,
            agency=raw.get("agency"),
            branch=raw.get("branch"),
            description=desc,
            location=raw.get("location"),
            completion_date=raw.get("completion_date"),
            award_date=raw.get("award_date"),
            is_sole_source=raw.get("is_sole_source", _detect_sole_source(desc, ct)),
            is_competitive=raw.get("is_competitive", _detect_competitive(desc)),
            is_idiq=raw.get("is_idiq", _detect_is_idiq(desc, ct)),
            keywords=raw.get("keywords", []),
            raw_text=desc,
            pricing_type=raw.get("pricing_type") or _detect_pricing_type(desc),
            usaspending_id=raw.get("_usaspending_id") or None,
            lifetime_value_millions=raw.get("lifetime_value_millions"),
        )
        contracts.append(c)
    return contracts
