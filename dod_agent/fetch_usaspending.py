"""
USAspending.gov API client.

Endpoints used:
  POST /api/v2/search/spending_by_award/     — search DoD contract awards
  GET  /api/v2/awards/{award_id}/            — award detail
  POST /api/v2/federal_obligations/          — obligations over time

No API key required. Rate limit: ~10 req/s.

Usage:
  from dod_agent.fetch_usaspending import fetch_recent_dod_awards, fetch_award_detail
  awards = fetch_recent_dod_awards(days_back=7)
"""

from __future__ import annotations

import datetime
import logging
import time
from typing import Dict, List, Optional

import requests

log = logging.getLogger(__name__)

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


MAX_RETRIES = 3          # transient failures (dropped connections, 429, 5xx) are retried
RETRY_BACKOFF = 1.0      # seconds; doubles each attempt (1s, 2s, 4s)
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def _post(endpoint: str, payload: dict, timeout: int = 20) -> dict:
    """
    POST to the API with retries for transient failures. Raises
    USAspendingUnavailable once retries are exhausted or on a non-retryable error.
    (A single dropped connection used to send a whole live run to demo data.)
    """
    url = f"{BASE_URL}{endpoint}"
    last_error = None
    for attempt in range(MAX_RETRIES + 1):
        if attempt:
            wait = RETRY_BACKOFF * 2 ** (attempt - 1)
            log.info(f"[USAspending] {last_error} — retrying in {wait:.0f}s ({attempt}/{MAX_RETRIES})")
            time.sleep(wait)
        try:
            time.sleep(REQUEST_DELAY)
            r = requests.post(url, json=payload, headers=HEADERS, timeout=timeout)
            if r.status_code in _RETRYABLE_STATUS:
                last_error = f"HTTP {r.status_code} on {endpoint}"
                continue
            r.raise_for_status()
            return r.json()
        except requests.exceptions.HTTPError as e:
            body = ""
            try:
                body = e.response.json()
            except Exception:
                body = e.response.text[:300]
            raise USAspendingUnavailable(f"HTTP {e.response.status_code} on {endpoint}: {body}") from e
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
            last_error = f"request to {endpoint} failed: {e}"
        except Exception as e:
            raise USAspendingUnavailable(f"request to {endpoint} failed: {e}") from e
    raise USAspendingUnavailable(f"{last_error} (after {MAX_RETRIES} retries)")


def _get(endpoint: str, params: dict = None, timeout: int = 20) -> Optional[dict]:
    url = f"{BASE_URL}{endpoint}"
    try:
        time.sleep(REQUEST_DELAY)
        r = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        log.warning(f"[USAspending] Error on {endpoint}: {e}")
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
            log.warning(f"[USAspending] ⚠️  Page {page} failed ({e}) — keeping {len(all_results)} awards from earlier pages")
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
    log.info(f"[USAspending] Fetched {len(all_results)} awards ({window})")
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
        log.info(f"[USAspending] {e}")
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


# FPDS "Type of Contract Pricing" codes. (V is cost-plus-incentive-fee — it was
# previously mislabeled time-and-materials; Y/Z are T&M / labor-hours.)
_FIXED_PRICE_CODES = {"A", "B", "J", "K", "L", "M"}
_COST_PLUS_CODES = {"R", "S", "T", "U", "V"}
_TM_CODES = {"Y", "Z"}

# FPDS "Extent Competed" codes.
_SOLE_SOURCE_COMPETITION = {"B", "C", "G", "NDO"}      # not available / not competed / non-competitive DO
_COMPETED = {"A", "D", "E", "F", "CDO"}                 # full & open, after exclusion, follow-on, SAP, competitive DO


def pricing_category(code: Optional[str], description: str = "") -> Optional[str]:
    """Map an FPDS pricing code (or, failing that, description text) to a category."""
    c = (code or "").strip().upper()
    if c in _FIXED_PRICE_CODES:
        return "Fixed-Price"
    if c in _COST_PLUS_CODES:
        return "Cost-Plus"
    if c in _TM_CODES:
        return "T&M"
    if c:
        return "Other"
    dl = description.lower()
    if "firm-fixed-price" in dl or "firm fixed price" in dl or "ffp" in dl:
        return "Fixed-Price"
    if "cost-plus" in dl or "cost plus" in dl or "cpff" in dl or "cpaf" in dl:
        return "Cost-Plus"
    if "time-and-materials" in dl or "time and materials" in dl:
        return "T&M"
    return None


def usaspending_awards_to_contracts(raw_awards: List[Dict]) -> List[Dict]:
    """
    Normalize USAspending award-search dicts (legacy award-level mode) to the
    sample_contracts.json format. Note award-search "Award Amount" is the award's
    LIFETIME obligation; load_from_usaspending() uses transactions instead.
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
        normalized.append({
            "awardee_name": a.get("Recipient Name", "Unknown"),
            "contract_value": float(a.get("Award Amount", 0)) / 1_000_000,  # → millions
            "funded_amount": float(a.get("Award Amount", 0)) / 1_000_000,
            "contract_type": contract_type,
            "agency": a.get("Awarding Agency", ""),
            "branch": a.get("Awarding Sub Agency", ""),
            "description": desc[:1000],
            "location": a.get("Place of Performance State Code") or "",
            # "End Date" is the valid award-search field ("Period of Performance
            # Current End Date" is silently ignored by the API and always came back empty).
            "completion_date": a.get("End Date") or a.get("Period of Performance Current End Date"),
            "award_date": a.get("Base Obligation Date") or a.get("Last Modified Date"),
            "is_sole_source": is_sole,
            "is_competitive": is_comp,
            "is_idiq": is_idiq,
            "keywords": [],
            "pricing_type": pricing_category(a.get("Type of Contract Pricing"), desc),
            "_usaspending_id": a.get("generated_internal_id", ""),
        })
    return normalized


# ── Transaction-based fetch (default) ─────────────────────────────────────────
# Award search ranks awards by LIFETIME value and includes any award with activity
# in the window, so decade-old mega-contracts (a 2017 Electric Boat award at
# $35.7B) dominated every run. Transactions report the new obligations actually
# made in the window — the right measure of contract momentum.

DEFAULT_LOOKBACK_DAYS = 365   # DoD contract data is published with a ~90-day delay
LAST_FETCH_META: Dict = {}    # window and data-through date of the most recent fetch

_TXN_FIELDS = ["Award ID", "Recipient Name", "Action Date", "Transaction Amount",
               "Transaction Description", "Award Type", "Awarding Sub Agency", "Mod",
               "generated_internal_id"]
_AWARD_META_FIELDS = ["Award ID", "Award Amount", "Start Date", "End Date", "Base Obligation Date",
                      "NAICS", "PSC", "Contract Award Type", "Description", "generated_internal_id"]


def fetch_dod_transactions(start: datetime.date, end: datetime.date, limit: int = 100,
                           max_pages: int = 10) -> List[Dict]:
    """Largest DoD contract transactions (obligations) with action dates in [start, end]."""
    payload = {
        "filters": {
            "agencies": [{"type": "awarding", "tier": "toptier", "name": "Department of Defense"}],
            "time_period": [{"start_date": str(start), "end_date": str(end)}],
            "award_type_codes": ["A", "B", "C", "D"],
        },
        "fields": _TXN_FIELDS, "limit": limit, "sort": "Transaction Amount", "order": "desc",
    }
    rows: List[Dict] = []
    for page in range(1, max_pages + 1):
        try:
            data = _post("/search/spending_by_transaction/", {**payload, "page": page}, timeout=60)
        except USAspendingUnavailable as e:
            if page == 1:
                raise
            log.warning(f"[USAspending] ⚠️  Page {page} failed ({e}) — keeping {len(rows)} transactions")
            break
        results = data.get("results", [])
        rows.extend(results)
        if len(results) < limit or not data.get("page_metadata", {}).get("hasNext"):
            break
    return rows


def aggregate_transactions(rows: List[Dict], start: datetime.date) -> Dict[str, Dict]:
    """Sum obligations per award; keep the largest action's description and the latest date."""
    awards: Dict[str, Dict] = {}
    for r in rows:
        key = r.get("generated_internal_id") or r.get("Award ID")
        amt = float(r.get("Transaction Amount") or 0)
        a = awards.setdefault(key, {
            "award_id": r.get("Award ID"), "generated_id": key, "recipient": r.get("Recipient Name"),
            "obligated": 0.0, "actions": 0, "latest_action": None, "largest": -1e18,
            "description": "", "award_type": r.get("Award Type"), "sub_agency": r.get("Awarding Sub Agency"),
            "new_in_window": False,
        })
        a["obligated"] += amt
        a["actions"] += 1
        d = r.get("Action Date")
        if d and (a["latest_action"] is None or d > a["latest_action"]):
            a["latest_action"] = d
        if amt > a["largest"]:
            a["largest"] = amt
            a["description"] = r.get("Transaction Description") or a["description"]
        if str(r.get("Mod") or "").strip() in ("0", ""):
            a["new_in_window"] = True
    return awards


def fetch_award_metadata(award_ids: List[str], batch: int = 100) -> Dict[str, Dict]:
    """End date, NAICS/PSC, lifetime value etc. for award IDs (PIIDs), keyed by PIID."""
    meta: Dict[str, Dict] = {}
    for i in range(0, len(award_ids), batch):
        chunk = award_ids[i:i + batch]
        payload = {
            "filters": {"award_ids": chunk, "award_type_codes": ["A", "B", "C", "D"],
                        "agencies": [{"type": "awarding", "tier": "toptier", "name": "Department of Defense"}]},
            "fields": _AWARD_META_FIELDS, "limit": 100, "page": 1, "sort": "Award Amount", "order": "desc",
        }
        try:
            data = _post("/search/spending_by_award/", payload, timeout=60)
        except USAspendingUnavailable as e:
            log.warning(f"[USAspending] ⚠️  Award metadata lookup failed ({e}) — continuing without it")
            continue
        for r in data.get("results", []):
            meta[r.get("Award ID")] = r
    return meta


def transactions_to_contracts(awards: Dict[str, Dict], meta: Dict[str, Dict],
                              min_amount_millions: float) -> List[Dict]:
    """Normalize aggregated awards to the sample_contracts.json format (values in $M)."""
    out = []
    for a in awards.values():
        obligated_m = a["obligated"] / 1_000_000
        if obligated_m < min_amount_millions:
            continue
        m = meta.get(a["award_id"], {})
        award_type = (m.get("Contract Award Type") or a.get("award_type") or "").strip().upper()
        if a["new_in_window"]:
            contract_type = _AWARD_TYPE_MAP.get(award_type, "New Award")
        else:
            contract_type = "Modification" if award_type == "DEFINITIVE CONTRACT" else _AWARD_TYPE_MAP.get(award_type, "Modification")
        psc = (m.get("PSC") or {}).get("description") or ""
        naics = (m.get("NAICS") or {}).get("description") or ""
        texts = [a["description"], m.get("Description") or ""]
        texts = [t for i, t in enumerate(texts) if t and t.strip().upper() not in
                 {x.strip().upper() for x in texts[:i]}]  # drop a repeated award description
        desc = " | ".join(texts + [x for x in [f"PSC: {psc}" if psc else "", f"NAICS: {naics}" if naics else ""] if x])
        lifetime = m.get("Award Amount")
        out.append({
            "awardee_name": a["recipient"] or "Unknown",
            "contract_value": round(obligated_m, 3),          # new obligations in the window
            "funded_amount": round(obligated_m, 3),           # obligations are funded money
            "lifetime_value_millions": round(lifetime / 1e6, 1) if lifetime else None,
            "contract_type": contract_type,
            "agency": a["sub_agency"] or "Department of Defense",
            "branch": a["sub_agency"] or "",
            "description": desc[:1000],
            "completion_date": m.get("End Date"),
            "award_date": a["latest_action"],
            "is_sole_source": False,      # set from award detail (extent competed) after resolution
            "is_competitive": False,
            "is_idiq": "indefinite" in desc.lower() or "idiq" in desc.lower(),
            "keywords": [],
            "pricing_type": pricing_category(None, desc),
            "_usaspending_id": a["generated_id"],
            "_actions_in_window": a["actions"],
        })
    out.sort(key=lambda c: c["contract_value"], reverse=True)
    return out


def fetch_award_competition(generated_id: str) -> Optional[Dict]:
    """Pricing type and extent-competed for one award (award detail endpoint)."""
    ltd = None
    for attempt in range(2):  # one retry — these run concurrently and are optional
        try:
            time.sleep(REQUEST_DELAY + attempt * RETRY_BACKOFF)
            r = requests.get(f"{BASE_URL}/awards/{generated_id}/", headers=HEADERS, timeout=30)
            if r.status_code in _RETRYABLE_STATUS:
                continue
            if r.status_code != 200:
                return None
            ltd = r.json().get("latest_transaction_contract_data") or {}
            break
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            continue
        except Exception:
            return None
    if ltd is None:
        return None
    comp = (ltd.get("extent_competed") or "").strip().upper()
    return {
        "pricing_type": pricing_category(ltd.get("type_of_contract_pricing")),
        "is_sole_source": comp in _SOLE_SOURCE_COMPETITION,
        "is_competitive": comp in _COMPETED,
        "offers": ltd.get("number_of_offers_received"),
    }


def load_from_usaspending(days_back: Optional[int] = None, min_amount_millions: float = 5.0) -> List[Dict]:
    """
    Main entry: DoD contract obligations from USAspending, one record per award.

    Window: the last `days_back` days (default 365). DoD procurement data is
    published with a ~90-day delay, so the most recent quarter is always thin —
    a fiscal-year-to-date window was nearly empty from October to December.
    Each record's contract_value is the money obligated on that award *within the
    window* (summed over its transactions), not the award's lifetime total.

    Raises USAspendingUnavailable on a network/API failure or zero results.
    """
    days = days_back or DEFAULT_LOOKBACK_DAYS
    end = datetime.date.today()
    start = end - datetime.timedelta(days=days)
    log.info(f"[USAspending] Fetching DoD contract obligations ({start} → {end}, ≥${min_amount_millions:.0f}M per award)")
    rows = fetch_dod_transactions(start, end)
    if not rows:
        raise USAspendingUnavailable(
            f"0 transactions returned for {start} → {end} (usually an outage, or the ~90-day DoD "
            "publication delay with a short --days window)"
        )
    awards = aggregate_transactions(rows, start)
    meta = fetch_award_metadata([a["award_id"] for a in awards.values() if a["award_id"]])
    contracts = transactions_to_contracts(awards, meta, min_amount_millions)
    data_through = max((r.get("Action Date") or "" for r in rows), default="") or None
    LAST_FETCH_META.clear()
    LAST_FETCH_META.update({"start": str(start), "end": str(end), "data_through": data_through,
                            "transactions": len(rows), "awards": len(contracts)})
    log.info(f"[USAspending] {len(rows)} transactions → {len(contracts)} awards "
          f"(data through {data_through or 'unknown'})")
    if not contracts:
        raise USAspendingUnavailable(f"no awards with ≥${min_amount_millions:.0f}M obligated in {start} → {end}")
    return contracts


def fetch_recipient_obligations(start: datetime.date, end: datetime.date, limit: int = 100,
                                max_pages: int = 10) -> List[tuple]:
    """
    Total DoD contract obligations per recipient in [start, end] — ALL awards, not
    just the largest transactions. Returns [(recipient_name, $ millions)], largest first.
    """
    payload = {
        "filters": {
            "agencies": [{"type": "awarding", "tier": "toptier", "name": "Department of Defense"}],
            "time_period": [{"start_date": str(start), "end_date": str(end)}],
            "award_type_codes": ["A", "B", "C", "D"],
        },
        "category": "recipient", "limit": limit,
    }
    out: List[tuple] = []
    for page in range(1, max_pages + 1):
        try:
            data = _post("/search/spending_by_category/recipient/", {**payload, "page": page}, timeout=60)
        except USAspendingUnavailable as e:
            log.warning(f"[USAspending] ⚠️  Recipient totals page {page} failed ({e})")
            break
        results = data.get("results", [])
        out.extend((r.get("name") or "", float(r.get("amount") or 0) / 1e6) for r in results)
        if len(results) < limit or not data.get("page_metadata", {}).get("hasNext"):
            break
    return out


def obligations_by_ticker(recipients: List[tuple]) -> Dict[str, float]:
    """Sum recipient obligation totals by resolved public ticker (curated map only — fast)."""
    from dod_agent.entity_resolution import resolve_ticker
    totals: Dict[str, float] = {}
    for name, amount_m in recipients:
        ticker, _, _ = resolve_ticker(name, use_edgar=False)
        if ticker:
            totals[ticker] = totals.get(ticker, 0.0) + amount_m
    return {t: round(v, 1) for t, v in totals.items()}


# Competition status and pricing type are fixed when an award is made, so award-detail
# lookups are cached on disk: repeat runs then make almost no detail requests (they
# were ~300 per run, enough to get rate-limited by USAspending).
DETAIL_CACHE_TTL_DAYS = 30


def _detail_cache_path():
    from dod_agent.config import DATA_DIR
    return DATA_DIR / "award_detail_cache.json"


def _load_detail_cache() -> Dict[str, Dict]:
    import json
    try:
        cache = json.loads(_detail_cache_path().read_text())
    except Exception:
        return {}
    cutoff = (datetime.date.today() - datetime.timedelta(days=DETAIL_CACHE_TTL_DAYS)).isoformat()
    return {k: v for k, v in cache.items() if v.get("fetched", "") >= cutoff}


def _save_detail_cache(cache: Dict[str, Dict]) -> None:
    import json
    try:
        _detail_cache_path().write_text(json.dumps(cache))
    except Exception as e:
        log.warning(f"[USAspending] ⚠️  Could not save award detail cache: {e}")


def enrich_competition(contracts, max_per_ticker: int = 10, workers: int = 4) -> int:
    """
    Fill pricing type and sole-source / competed status from the award detail
    endpoint for each public company's largest awards (description text almost
    never says "sole source"). Returns the number of awards enriched.
    """
    from collections import defaultdict
    from concurrent.futures import ThreadPoolExecutor
    by_ticker = defaultdict(list)
    for c in contracts:
        if c.ticker and c.usaspending_id:
            by_ticker[c.ticker].append(c)
    targets = [c for cs in by_ticker.values()
               for c in sorted(cs, key=lambda x: x.contract_value or 0, reverse=True)[:max_per_ticker]]
    if not targets:
        return 0
    cache = _load_detail_cache()
    missing = [c for c in targets if c.usaspending_id not in cache]
    if missing:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            fetched = list(pool.map(lambda c: fetch_award_competition(c.usaspending_id), missing))
        today = datetime.date.today().isoformat()
        for c, d in zip(missing, fetched, strict=True):
            if d:
                cache[c.usaspending_id] = {**d, "fetched": today}
        _save_detail_cache(cache)
    details = [cache.get(c.usaspending_id) for c in targets]
    n = 0
    for c, d in zip(targets, details, strict=True):
        if not d:
            continue
        n += 1
        c.competition_known = True
        c.is_sole_source = d["is_sole_source"]
        c.is_competitive = d["is_competitive"]
        if d["pricing_type"]:
            c.pricing_type = d["pricing_type"]
    return n
