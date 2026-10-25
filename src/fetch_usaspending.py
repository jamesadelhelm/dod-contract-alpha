"""
USAspending.gov API client.

Endpoints used:
  POST /api/v2/search/spending_by_award/     — search DoD contract awards
  GET  /api/v2/awards/{award_id}/            — award detail
  POST /api/v2/federal_obligations/          — obligations over time

No API key required. Rate limit: ~10 req/s.

Usage:
  from src.fetch_usaspending import fetch_recent_dod_awards, fetch_award_detail
  awards = fetch_recent_dod_awards(days_back=7)
"""

from __future__ import annotations
import time
import datetime
from typing import List, Dict, Optional
import requests

BASE_URL = "https://api.usaspending.gov/api/v2"
HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": "dod-contract-research-agent/1.0 (non-commercial research)",
}
REQUEST_DELAY = 0.15  # seconds between requests


class USAspendingUnavailable(RuntimeError):
    """
    USAspending could not supply contract data — a network/HTTP failure, or a
    query that returned zero awards (which in practice almost always means an
    outage or the API's 30–90 day reporting lag, not a genuinely empty DoD).

    Raised instead of silently substituting demo data so the caller can decide
    how to fall back *and* tell the user in the report itself.
    """


def _post(endpoint: str, payload: dict, timeout: int = 20) -> dict:
    """POST to the API. Raises USAspendingUnavailable on any network or HTTP failure."""
    url = f"{BASE_URL}{endpoint}"
    try:
        time.sleep(REQUEST_DELAY)
        r = requests.post(url, json=payload, headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except requests.exceptions.HTTPError as e:
        body = ""
        try:
            body = e.response.json()
        except Exception:
            body = e.response.text[:300]
        raise USAspendingUnavailable(
            f"HTTP {e.response.status_code} on {endpoint}: {body}"
        ) from e
    except Exception as e:
        raise USAspendingUnavailable(f"request to {endpoint} failed: {e}") from e


def _get(endpoint: str, params: dict = None, timeout: int = 20) -> Optional[dict]:
    url = f"{BASE_URL}{endpoint}"
    try:
        time.sleep(REQUEST_DELAY)
        r = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"[USAspending] Error on {endpoint}: {e}")
        return None


def _dod_fiscal_year_start() -> datetime.date:
    """Return Oct 1 of the current DoD fiscal year."""
    today = datetime.date.today()
    if today.month >= 10:
        return datetime.date(today.year, 10, 1)
    else:
        return datetime.date(today.year - 1, 10, 1)


def fetch_window(days_back: Optional[int] = None) -> tuple[datetime.date, datetime.date]:
    """
    (start, end) dates for a fetch. days_back=None → the current DoD fiscal year
    (Oct 1 → today); otherwise a rolling window of the last `days_back` days.
    """
    end_date = datetime.date.today()
    if days_back is None:
        return _dod_fiscal_year_start(), end_date
    return end_date - datetime.timedelta(days=days_back), end_date


def fetch_recent_dod_awards(
    days_back: Optional[int] = None,
    limit: int = 100,
    min_award_amount: float = 5_000_000,
    max_pages: int = 10,
) -> List[Dict]:
    """
    Fetch DoD contract awards from USAspending.gov.

    days_back=None (default): fetches all awards in the current DoD fiscal
    year (Oct 1 to today). Recommended — USAspending has a 30-90 day lag on new
    data, so short 'last N days' windows often return little or nothing.

    days_back=N: rolling window covering the last N days.
    Returns list of raw award dicts sorted by Award Amount descending.

    Raises USAspendingUnavailable if the first page can't be fetched. A failure
    on a later page keeps the awards already collected (with a warning) — those
    are the largest awards, since results are sorted by value descending.
    """
    start_date, end_date = fetch_window(days_back)

    base_payload = {
        "filters": {
            "agencies": [{
                "type": "awarding",
                "tier": "toptier",
                "name": "Department of Defense"
            }],
            "time_period": [{
                "start_date": start_date.strftime("%Y-%m-%d"),
                "end_date": end_date.strftime("%Y-%m-%d"),
            }],
            "award_type_codes": ["A", "B", "C", "D"],  # procurement contracts only
        },
        "fields": [
            "Award ID",
            "Recipient Name",
            "recipient_id",
            "Award Amount",
            "Description",
            "Awarding Agency",
            "Awarding Sub Agency",
            "Period of Performance Start Date",
            "Period of Performance Current End Date",
            "Place of Performance City Code",
            "Place of Performance State Code",
            "Contract Award Type",
            "Type of Contract Pricing",
            "generated_internal_id",
            "Last Modified Date",
            "Base Obligation Date",
            "Funding Agency",
        ],
        "limit": limit,
        "sort": "Award Amount",
        "order": "desc",
    }

    all_results: List[Dict] = []
    seen_ids: set = set()

    for page in range(1, max_pages + 1):
        payload = {**base_payload, "page": page}
        try:
            data = _post("/search/spending_by_award/", payload)
        except USAspendingUnavailable as e:
            if page == 1:
                raise
            print(f"[USAspending] ⚠️  Page {page} failed ({e}) — keeping {len(all_results)} awards from earlier pages")
            break
        if not data:
            break

        page_results = data.get("results", [])
        if not page_results:
            break

        for r in page_results:
            rid = r.get("generated_internal_id") or r.get("Award ID")
            if rid and rid not in seen_ids:
                seen_ids.add(rid)
                all_results.append(r)

        # No more pages if this page returned fewer results than requested
        if len(page_results) < limit:
            break

        # Stop early only if the MAXIMUM on this page is below the threshold
        # (i.e., all remaining pages would also be below — results are sorted desc)
        # Do NOT stop based on min-on-page: USAspending mixes $0 records into results
        # even when sorted descending, which would falsely terminate pagination.
        page_max = max((float(r.get("Award Amount") or 0) for r in page_results), default=0)
        if page_max < min_award_amount:
            break

    # Filter by minimum amount
    if min_award_amount > 0:
        all_results = [r for r in all_results
                       if float(r.get("Award Amount") or 0) >= min_award_amount]

    window = "fiscal year to date" if days_back is None else f"last {days_back} days"
    print(f"[USAspending] Fetched {len(all_results)} awards ({window})")
    return all_results


def fetch_award_detail(award_id: str) -> Optional[Dict]:
    """
    Fetch full detail for a specific award including funded/obligated amounts.
    award_id: the 'generated_internal_id' from search results
    """
    data = _get(f"/awards/{award_id}/")
    return data


def fetch_recipient_awards(
    recipient_name: str,
    limit: int = 10,
    fiscal_year: int = None,
) -> List[Dict]:
    """
    Fetch all DoD contracts for a specific recipient (company name).
    Useful for building company-level contract history.
    """
    fy = fiscal_year or datetime.date.today().year
    payload = {
        "filters": {
            "agencies": [{"type": "awarding", "tier": "toptier", "name": "Department of Defense"}],
            "recipient_search_text": [recipient_name],
            "time_period": [{"start_date": f"{fy-1}-10-01", "end_date": f"{fy}-09-30"}],
            "award_type_codes": ["A", "B", "C", "D"],
        },
        "fields": [
            "Award ID", "Award Amount", "Description",
            "Awarding Agency", "Period of Performance Current End Date",
            "Contract Award Type", "generated_internal_id",
        ],
        "limit": limit,
        "sort": "Award Amount",
        "order": "desc",
        "page": 1,
    }
    try:
        data = _post("/search/spending_by_award/", payload)
    except USAspendingUnavailable as e:
        print(f"[USAspending] {e}")
        return []
    return data.get("results", []) if data else []


def fetch_agency_obligations(
    agency_code: str = "097",  # DoD = 097
    fiscal_year: int = None,
) -> Optional[Dict]:
    """
    Fetch total obligations for DoD by fiscal year.
    Useful for macro budget trend context.
    """
    fy = fiscal_year or datetime.date.today().year
    data = _get(f"/agency/{agency_code}/obligations_by_award_category/",
                params={"fiscal_year": fy})
    return data


# USAspending procurement award types. The search filter uses the single-letter
# codes (A–D); the "Contract Award Type" result field may come back as either the
# code or its description, so both spellings are mapped. Labels feed
# parse_contracts._parse_contract_type().
_AWARD_TYPE_MAP = {
    "A": "Task Order",       "BPA CALL": "Task Order",
    "B": "New Award",        "PURCHASE ORDER": "New Award",
    "C": "Delivery Order",   "DELIVERY ORDER": "Delivery Order",
    "D": "New Award",        "DEFINITIVE CONTRACT": "New Award",
    "IDC": "IDIQ",           "INDEFINITE DELIVERY CONTRACT": "IDIQ",
}


def usaspending_awards_to_contracts(raw_awards: List[Dict]) -> List[Dict]:
    """
    Normalize USAspending award dicts to the same format as sample_contracts.json
    so parse_contracts.py can ingest them without changes.
    """
    normalized = []
    for a in raw_awards:
        ct_raw = (a.get("Contract Award Type") or "").strip()
        contract_type = _AWARD_TYPE_MAP.get(ct_raw.upper(), "New Award")

        desc = a.get("Description", "") or ""
        is_idiq = (
            ct_raw.upper() in ("IDC", "INDEFINITE DELIVERY CONTRACT")
            or "idiq" in desc.lower() or "indefinite" in desc.lower()
        )
        is_sole = "sole source" in desc.lower() or "sole-source" in desc.lower()
        is_comp = "full and open" in desc.lower() or "competitive" in desc.lower()

        # Map USAspending pricing type codes to human-readable categories
        _FIXED_PRICE_CODES = {"A", "B", "J", "K", "L", "M"}
        _COST_PLUS_CODES = {"R", "S", "T", "U"}
        _TM_CODES = {"V", "W"}
        raw_pt = (a.get("Type of Contract Pricing") or "").strip().upper()
        if raw_pt in _FIXED_PRICE_CODES:
            pricing_type = "Fixed-Price"
        elif raw_pt in _COST_PLUS_CODES:
            pricing_type = "Cost-Plus"
        elif raw_pt in _TM_CODES:
            pricing_type = "T&M"
        elif raw_pt in {"Y", "Z", ""}:
            # Detect from description text as fallback
            dl = desc.lower()
            if "firm-fixed-price" in dl or "firm fixed price" in dl or "ffp" in dl:
                pricing_type = "Fixed-Price"
            elif "cost-plus" in dl or "cost plus" in dl or "cpff" in dl or "cpaf" in dl:
                pricing_type = "Cost-Plus"
            elif "time-and-materials" in dl or "time and materials" in dl:
                pricing_type = "T&M"
            else:
                pricing_type = None
        else:
            pricing_type = "Other"

        normalized.append({
            "awardee_name": a.get("Recipient Name", "Unknown"),
            "contract_value": float(a.get("Award Amount", 0)) / 1_000_000,  # → millions
            "funded_amount": float(a.get("Award Amount", 0)) / 1_000_000,
            "contract_type": contract_type,
            "agency": a.get("Awarding Agency", ""),
            "branch": a.get("Awarding Sub Agency", ""),
            "description": desc[:1000],
            "location": f"{a.get('Place of Performance City Code','')}, {a.get('Place of Performance State Code','')}".strip(", "),
            "completion_date": a.get("Period of Performance Current End Date"),
            "award_date": a.get("Base Obligation Date") or a.get("Last Modified Date"),
            "is_sole_source": is_sole,
            "is_competitive": is_comp,
            "is_idiq": is_idiq,
            "keywords": [],
            "pricing_type": pricing_type,
            "_usaspending_id": a.get("generated_internal_id", ""),
        })
    return normalized


def load_from_usaspending(days_back: Optional[int] = None, min_amount_millions: float = 5.0) -> List[Dict]:
    """
    Main entry: fetch from USAspending and return normalized contract dicts.

    days_back=None (default) fetches the whole current DoD fiscal year (Oct 1 →
    today) to work around USAspending's 30–90 day data lag; days_back=N fetches
    a rolling N-day window instead.

    Raises USAspendingUnavailable on a network/API failure or zero results.
    Falling back to demo data is the caller's decision (see
    parse_contracts.load_and_enrich), so it can be flagged in the report.
    """
    start, end = fetch_window(days_back)
    print(f"[USAspending] Fetching DoD contracts ({start} → {end}, min ${min_amount_millions:.0f}M)")
    raw = fetch_recent_dod_awards(
        days_back=days_back,
        limit=100,
        min_award_amount=min_amount_millions * 1_000_000,
    )
    if not raw:
        raise USAspendingUnavailable(
            f"0 awards returned for {start} → {end} (usually an outage or the 30–90 day "
            "reporting lag — try a longer window or the default fiscal-year mode)"
        )
    normalized = usaspending_awards_to_contracts(raw)
    print(f"[USAspending] Normalized {len(normalized)} contracts")
    return normalized
