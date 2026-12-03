"""
SEC EDGAR scraper for 10-K filings.

Extracts from annual reports:
  - U.S. government / DoD revenue % and dollar amounts
  - Backlog by segment
  - Recompete risk language
  - Pension obligation size
  - Key government program names

Uses EDGAR full-text search API (free, no key) and EDGAR company filings API.

Primary endpoints:
  https://efts.sec.gov/LATEST/search-index?q=...&dateRange=custom&...  (full-text search)
  https://data.sec.gov/submissions/CIK{cik}.json                       (filing list)
  https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/...         (actual filing)

All parsing is regex-based on the filing text — no XML/XBRL dependency.
Falls back gracefully when filings can't be parsed.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

import requests

if TYPE_CHECKING:
    from dod_agent.models import CompanyFundamentals

from dod_agent.config import SEC_USER_AGENT

# The SEC's fair-access policy requires a User-Agent that identifies you
# ("Name contact@domain"); set DOD_AGENT_SEC_USER_AGENT (see config.py).
HEADERS = {
    "User-Agent": SEC_USER_AGENT,
    "Accept-Encoding": "gzip, deflate",
    "Host": "data.sec.gov",
}
SEARCH_HEADERS = {
    "User-Agent": SEC_USER_AGENT,
}
RATE_LIMIT = 0.12   # EDGAR asks for max 10 req/s
_STALE_AFTER_YEARS = 3  # XBRL revenue older than this gives unreliable ratios

_TICKER_CIK_CACHE: Dict[str, str] = {}  # SEC ticker→CIK map, downloaded once per run


# ── Result dataclass ──────────────────────────────────────────────────────────

@dataclass
class EdgarResult:
    ticker: str
    cik: Optional[str] = None
    filing_date: Optional[str] = None
    filing_url: Optional[str] = None

    # Revenue breakdown
    us_government_revenue_pct: Optional[float] = None
    dod_revenue_pct: Optional[float] = None
    us_government_revenue_millions: Optional[float] = None
    total_revenue_millions: Optional[float] = None

    # Backlog
    total_backlog_millions: Optional[float] = None
    funded_backlog_millions: Optional[float] = None
    backlog_to_revenue: Optional[float] = None

    # Risk flags
    recompete_risk_mentioned: bool = False
    recompete_excerpts: List[str] = field(default_factory=list)
    pension_liability_millions: Optional[float] = None
    concentration_risk_mentioned: bool = False

    # Key programs mentioned
    key_programs: List[str] = field(default_factory=list)

    # Data quality
    extraction_confidence: str = "low"   # low / medium / high
    parse_notes: List[str] = field(default_factory=list)
    raw_snippets: Dict[str, str] = field(default_factory=dict)


# ── Main entry point ──────────────────────────────────────────────────────────

def fetch_edgar_data(ticker: str) -> EdgarResult:
    """
    Fetch and parse 10-K data for a ticker from SEC EDGAR.
    Returns EdgarResult with whatever could be extracted.
    Fails gracefully — never raises.
    """
    result = EdgarResult(ticker=ticker)
    try:
        # Step 1: Resolve ticker → CIK
        cik = _get_cik(ticker)
        if not cik:
            result.parse_notes.append(f"Could not resolve CIK for {ticker}")
            return result
        result.cik = cik

        # Step 2: Get most recent 10-K filing URL
        filing_url, filing_date, accession = _get_latest_10k(cik)
        if not filing_url:
            result.parse_notes.append("No 10-K filing found in EDGAR")
            return result
        result.filing_url = filing_url
        result.filing_date = filing_date

        # Step 3: Fetch filing text
        text = _fetch_filing_text(filing_url)
        if not text:
            result.parse_notes.append("Could not fetch filing text")
            return result

        # Step 4: Extract fields
        _extract_revenue_breakdown(text, result)
        _extract_backlog(text, result)
        _extract_recompete_risk(text, result)
        _extract_pension(text, result)
        _extract_key_programs(text, result)

        _derive_and_validate(result)

        # Assess confidence
        filled = sum(1 for v in [
            result.us_government_revenue_pct,
            result.dod_revenue_pct,
            result.total_backlog_millions,
        ] if v is not None)
        result.extraction_confidence = ["low", "medium", "high"][min(filled, 2)]

    except Exception as e:
        result.parse_notes.append(f"Extraction error: {e}")

    return result


def _derive_and_validate(result: EdgarResult) -> None:
    """
    Fill derived ratios and drop values that fail sanity or consistency checks.
    A stated percentage beats one derived from two separately regex-matched
    dollar figures, and every derived ratio is range-checked.
    """
    if (result.us_government_revenue_pct is None
            and result.us_government_revenue_millions and result.total_revenue_millions):
        pct = result.us_government_revenue_millions / result.total_revenue_millions * 100
        if 5 <= pct <= 100:
            result.us_government_revenue_pct = round(pct, 1)
        else:
            result.parse_notes.append(f"Derived gov revenue {pct:.0f}% out of range — ignored")
    if result.total_backlog_millions and result.total_revenue_millions:
        ratio = result.total_backlog_millions / result.total_revenue_millions
        if 0.1 <= ratio <= 15:
            result.backlog_to_revenue = round(ratio, 2)
        else:
            result.parse_notes.append(f"Backlog/revenue {ratio:.2f}× out of range — ignored")
    # DoD revenue is a subset of total U.S. government revenue
    if (result.dod_revenue_pct is not None and result.us_government_revenue_pct is not None
            and result.dod_revenue_pct > result.us_government_revenue_pct + 1):
        result.parse_notes.append(
            f"DoD {result.dod_revenue_pct:.0f}% > U.S. government {result.us_government_revenue_pct:.0f}% — "
            "inconsistent, DoD figure dropped"
        )
        result.dod_revenue_pct = None


# ── CIK resolution ────────────────────────────────────────────────────────────

def _get_cik(ticker: str) -> Optional[str]:
    """Resolve ticker to CIK using EDGAR's company_tickers.json (authoritative)."""
    # Primary: EDGAR's official ticker→CIK map — most reliable, no scraping.
    # The file is ~1MB and identical for every ticker, so fetch it once per run.
    ticker_upper = ticker.upper()
    if not _TICKER_CIK_CACHE:
        try:
            time.sleep(RATE_LIMIT)
            r = requests.get(
                "https://www.sec.gov/files/company_tickers.json",
                headers={"User-Agent": SEC_USER_AGENT},
                timeout=10,
            )
            for entry in r.json().values():
                t = str(entry.get("ticker", "")).upper()
                if t:
                    _TICKER_CIK_CACHE[t] = str(entry["cik_str"]).zfill(10)
        except Exception:
            pass
    if ticker_upper in _TICKER_CIK_CACHE:
        return _TICKER_CIK_CACHE[ticker_upper]

    # Secondary: browse-edgar CGI atom feed (may fail if EDGAR changes format)
    try:
        time.sleep(RATE_LIMIT)
        r = requests.get(
            "https://www.sec.gov/cgi-bin/browse-edgar",
            params={"company": "", "CIK": ticker, "type": "10-K",
                    "dateb": "", "owner": "include", "count": "1",
                    "search_text": "", "action": "getcompany", "output": "atom"},
            headers={"User-Agent": SEC_USER_AGENT},
            timeout=10,
        )
        cik_match = re.search(r'/cgi-bin/browse-edgar\?action=getcompany&CIK=(\d+)', r.text)
        if cik_match:
            return cik_match.group(1).zfill(10)
    except Exception:
        pass

    return None




# ── Filing list ───────────────────────────────────────────────────────────────

def _get_latest_10k(cik: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Most recent annual report for a CIK, preferring an original 10-K over a 10-K/A
    (amendments are often Part III only). Returns (primary_document_url,
    filing_date, accession_without_dashes).
    """
    time.sleep(RATE_LIMIT)
    try:
        url = f"https://data.sec.gov/submissions/CIK{cik}.json"
        r = requests.get(url, headers={"User-Agent": SEC_USER_AGENT, "Host": "data.sec.gov"}, timeout=10)
        filings = r.json().get("filings", {}).get("recent", {})
        forms = filings.get("form", [])
        for wanted in ("10-K", "10-K/A"):
            for i, form in enumerate(forms):
                if form != wanted:
                    continue
                acc = filings["accessionNumber"][i].replace("-", "")
                doc = (filings.get("primaryDocument") or [None] * len(forms))[i]
                if not doc:
                    continue
                return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc}/{doc}",
                        filings["filingDate"][i], acc)
    except Exception:
        pass
    return None, None, None


# ── Fetch filing text ─────────────────────────────────────────────────────────

_MAX_FILING_BYTES = 12_000_000  # inline-XBRL 10-Ks run 10–30 MB of HTML


def _html_to_text(raw: str) -> str:
    import html as _html
    raw = re.sub(r"(?is)<ix:header>.*?</ix:header>", " ", raw)       # hidden XBRL facts block
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    text = re.sub(r"<[^>]+>", " ", raw)
    text = _html.unescape(text).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text)


def _fetch_filing_text(doc_url: str) -> Optional[str]:
    """Text of a 10-K's primary document (first ~12 MB of HTML, tags stripped)."""
    try:
        time.sleep(RATE_LIMIT)
        r = requests.get(doc_url, headers={"User-Agent": SEC_USER_AGENT}, timeout=40, stream=True)
        if r.status_code != 200:
            return None
        chunks, total = [], 0
        for chunk in r.iter_content(chunk_size=262_144):
            chunks.append(chunk)
            total += len(chunk)
            if total > _MAX_FILING_BYTES:
                break
        return _html_to_text(b"".join(chunks).decode("utf-8", errors="ignore"))
    except Exception:
        return None


# ── Revenue breakdown ─────────────────────────────────────────────────────────

# Dollar patterns: "$1.2 billion", "$450 million", "$1,234", "1,234.5"
_DOLLAR_PAT = re.compile(
    r'\$\s*([\d,]+(?:\.\d+)?)\s*(billion|million|thousand)?'
    r'|(\b[\d,]+(?:\.\d+)?)\s*(billion|million)',
    re.IGNORECASE
)

_PCT_PAT = re.compile(r'(\d{1,3}(?:\.\d{1,2})?)\s*%')


def _parse_dollar(text: str) -> Optional[float]:
    """Extract first dollar amount from text snippet, in millions."""
    m = _DOLLAR_PAT.search(text)
    if not m:
        return None
    if m.group(1):
        val = float(m.group(1).replace(",", ""))
        unit = (m.group(2) or "").lower()
    else:
        val = float(m.group(3).replace(",", ""))
        unit = (m.group(4) or "").lower()

    if "billion" in unit:
        return round(val * 1000, 1)
    if "thousand" in unit:
        return round(val / 1000, 1)
    return round(val, 1)


# A percentage next to these words describes a *change* ("a 10% increase in DoD
# funding"), not a share of revenue.
_CHANGE_WORDS = re.compile(
    r"increas|decreas|grew|growth|grow|declin|budget|compared|change|rate|margin|tax|interest",
    re.IGNORECASE,
)
# A percentage of *government revenue* split by contract type or segment is not a
# share of total revenue ("Of our U.S. government revenue, fixed-price contracts
# accounted for 51%"; "Defense Systems represented 13% of total revenues").
_NOT_A_CUSTOMER_SHARE = re.compile(
    r"fixed[- ]price|cost[- ]reimburs|cost[- ]plus|time[- ]and[- ]materials|contract type|"
    r"\bsegment\b|\bsystems represented\b|\bof our u\.?s\.? government revenue|"
    r"international (?:sales|customers|revenue)|internationally|foreign customers|commercial customers|"
    # customer-concentration thresholds, not shares: "no other customer accounted for more than 5%"
    r"no other customer|(?:more|less|greater) than \d",
    re.IGNORECASE,
)


class _Share:
    """A matched share-of-revenue percentage (value + span for snippets)."""
    def __init__(self, value: float, m: re.Match):
        self.value, self._m = value, m

    def start(self):
        return self._m.start()

    def end(self):
        return self._m.end()


def _first_share_match(patterns: List[str], text: str, exclude: Optional[str] = None) -> Optional["_Share"]:
    """
    First match of any pattern whose sentence context reads as a share of total revenue.
    For year lists ("68%, 67% and 69% of total revenues in 2025, 2024 and 2023") the
    FIRST percentage is the current year's.
    """
    for pat in patterns:
        for m in re.finditer(pat, text):
            context = text[max(0, m.start() - 60):m.end() + 20]
            if _CHANGE_WORDS.search(m.group(0)) or _NOT_A_CUSTOMER_SHARE.search(context):
                continue
            if exclude and re.search(exclude, text[max(0, m.start() - 40):m.end() + 25]):
                continue
            if not re.search(r"revenue|sales", context, re.IGNORECASE):
                continue
            val = float(m.group(1))  # patterns capture the first figure of a "68%, 67% and 69%" list
            if 5 <= val < 100:  # 100% is a table's total row, not a customer share
                return _Share(val, m)
    return None


def _extract_revenue_breakdown(text: str, result: EdgarResult) -> None:
    # The patterns stay within one sentence via [^.]; the periods in "U.S." would
    # otherwise end it early ("The DoD, our principal U.S. government customer, …").
    text = re.sub(r"\bU\.S\.(?=\s|$|[A-Za-z])", "US ", text)
    """
    Find government / DoD revenue disclosures in 10-K text.
    Common patterns:
      "U.S. government revenue was $X.X billion, or XX% of total revenue"
      "revenues from the U.S. government ... approximately XX%"
      "Department of Defense ... $X billion"
    """
    # Government revenue percentage patterns
    gov_pct_patterns = [
        # "Revenue from the US Government, including FMS …, was 75%"
        # …"the percentage of our revenue that was derived from sales to US Government customers, …, was 75%"
        r'(?:[Rr]evenues?|[Ss]ales)[^.%]{0,40}?(?:derived\s+from|from)\s+(?:sales\s+to\s+)?(?:the\s+)?'
        r'[Uu]\.?[Ss]\.?\s*[Gg]overnment[^.%]{0,200}?'
        r'(?:was|were|represented|accounted\s+for)\s+(?:approximately\s+)?(\d{1,3}(?:\.\d)?)\s*%',
        r'[Uu]\.?[Ss]\.?\s*[Gg]overnment[^.]{0,80}?(\d{1,3}(?:\.\d)?)\s*%(?:,?\s*(?:and\s*)?\d{1,3}(?:\.\d)?\s*%)*\s*of\s*(?:our\s*)?(?:total\s*)?(?:net\s*)?revenue',
        r'(\d{1,3}(?:\.\d)?)\s*%\s*of\s*(?:our\s*)?(?:total\s*)?(?:consolidated\s*)?(?:net\s*)?(?:revenues?|sales)[^.]{0,60}?[Uu]\.?[Ss]\.?\s*[Gg]overnment',
        r'[Gg]overnment\s+(?:revenues?|sales?)[^.]{0,80}?(\d{1,3}(?:\.\d)?)\s*%',
        r'approximately\s+(\d{1,3}(?:\.\d)?)\s*%[^.]{0,80}?[Uu]\.?[Ss]\.?\s*[Gg]overnment',
        r'[Uu]\.?[Ss]\.?\s*[Gg]overnment\s+(?:contracts?|customers?)[^.]{0,80}?(\d{1,3}(?:\.\d)?)\s*%',
    ]
    # A sentence whose subject is the DoD ("The DoD, our principal U.S. government
    # customer, accounted for 63%") states the DoD share, not total government.
    m = _first_share_match(gov_pct_patterns, text, exclude=r"\b(?:DoD|DoW)\b|Department of (?:Defense|War)")
    if m:
        result.us_government_revenue_pct = m.value
        result.raw_snippets["gov_revenue_pct"] = text[max(0, m.start()-50):m.end()+50].strip()

    # DoD revenue percentage
    # "Department of War" is the post-2025 name used in recent filings
    dod_pct_patterns = [
        # agency first: needs a linking verb and no other percentage in between, so
        # "…attributable to the Department of War, while 46% were attributable to
        # Intelligence…" doesn't take the next clause's figure
        r'[Dd]epartment\s+of\s+(?:[Dd]efense|[Ww]ar)[^.%]{0,60}?(?:accounted\s+for|represented|comprised|'
        r'generated|contributed)[^.%]{0,25}?(\d{1,3}(?:\.\d)?)\s*%',
        # (?:(?!\d\s*%)[^.]) — no other percentage between the number and the agency name
        r'(\d{1,3}(?:\.\d)?)\s*%(?:(?!\d\s*%)[^.]){0,80}?[Dd]epartment\s+of\s+(?:[Dd]efense|[Ww]ar)',
        r'\b(?:DoD|DoW)\b[^.]{0,80}?(\d{1,3}(?:\.\d)?)\s*%\s*of\s*(?:our\s*)?(?:total\s*)?(?:net\s*)?revenue',
        r'(\d{1,3}(?:\.\d)?)\s*%(?:(?!\d\s*%)[^.]){0,60}?\b(?:DoD|DoW)\b',
    ]
    # "DoW and IC customers" combines DoD with the intelligence community — not a DoD share
    m = _first_share_match(dod_pct_patterns, text,
                           exclude=r"\b(?:DoD|DoW)\s+and\s+(?:IC|intelligence)|intelligence community and")
    if m:
        result.dod_revenue_pct = m.value
        result.raw_snippets["dod_revenue_pct"] = text[max(0, m.start()-50):m.end()+50].strip()

    # Government revenue in dollars
    gov_dollar_patterns = [
        r'[Uu]\.?[Ss]\.?\s*[Gg]overnment[^.]{0,120}?(\$[\d,]+(?:\.\d+)?\s*(?:billion|million))',
        r'revenues?\s+from\s+(?:the\s+)?[Uu]\.?[Ss]\.?\s*[Gg]overnment[^.]{0,100}?(\$[\d,]+(?:\.\d+)?\s*(?:billion|million))',
    ]
    for pat in gov_dollar_patterns:
        m = re.search(pat, text)
        if m:
            val = _parse_dollar(m.group(1))
            if val and val > 0:
                result.us_government_revenue_millions = val
                break

    # Total revenue (look near "total revenues" or "net revenues")
    rev_patterns = [
        r'[Tt]otal\s+(?:net\s+)?revenues?\s+(?:were|of|was)\s+(\$[\d,.]+\s*(?:billion|million))',
        r'[Nn]et\s+revenues?\s+(?:were|of|was|totaled)\s+(\$[\d,.]+\s*(?:billion|million))',
        r'revenues?\s+(?:were|of|totaled)\s+(\$[\d,.]+\s*(?:billion|million))',
    ]
    for pat in rev_patterns:
        m = re.search(pat, text)
        if m:
            val = _parse_dollar(m.group(1))
            if val and val > 10:  # sanity: >$10M
                result.total_revenue_millions = val
                break


# ── Backlog extraction ────────────────────────────────────────────────────────

def _extract_backlog(text: str, result: EdgarResult) -> None:
    """Extract total backlog and funded backlog."""
    backlog_patterns = [
        r'[Tt]otal\s+backlog[^.]{0,100}?(\$[\d,.]+\s*(?:billion|million))',
        r'backlog\s+(?:of|was|totaled|at)\s+(\$[\d,.]+\s*(?:billion|million))',
        r'(\$[\d,.]+\s*(?:billion|million))\s+(?:in\s+)?(?:total\s+)?backlog',
        r'[Rr]emaining\s+performance\s+obligations[^.]{0,80}?(\$[\d,.]+\s*(?:billion|million))',
        r'[Oo]rder\s+backlog[^.]{0,80}?(\$[\d,.]+\s*(?:billion|million))',
    ]
    found = False
    for pat in backlog_patterns:
        for m in re.finditer(pat, text):
            # Table rows ("Total backlog $ 18,380 $ 4,242 $ 22,622" — funded / unfunded /
            # total columns) are ambiguous; prefer a prose statement.
            if len(re.findall(r"\$\s*[\d,]{3,}", text[m.start():m.end() + 40])) > 1:
                continue
            # Components and segments aren't total backlog: "$2.2 billion (or 9.5% of total
            # backlog)", "defense backlog of $107 billion", "funded backlog of …", and a
            # segment acronym's total ("BCA total backlog of $567,290 million" at Boeing)
            window = text[max(0, m.start() - 25):m.end() + 30]
            if re.search(r"%\s*of\s*(?:our\s*)?(?:total\s*)?backlog", window, re.IGNORECASE) or \
               re.search(r"\b(?:defense|commercial|funded|unfunded|segment|international|services|products)\s+backlog",
                         text[max(0, m.start() - 25):m.end()], re.IGNORECASE) or \
               re.search(r"\b[A-Z]{2,5}\s+(?:[Tt]otal\s+)?$", text[max(0, m.start() - 14):m.start()]):
                continue
            val = _parse_dollar(m.group(1))
            if val and val > 0:
                result.total_backlog_millions = val
                result.raw_snippets["backlog"] = text[max(0, m.start()-30):m.end()+80].strip()
                found = True
                break
        if found:
            break

    funded_patterns = [
        r'[Ff]unded\s+backlog[^.]{0,80}?(\$[\d,.]+\s*(?:billion|million))',
        r'(\$[\d,.]+\s*(?:billion|million))\s+(?:in\s+)?funded\s+backlog',
    ]
    for pat in funded_patterns:
        m = re.search(pat, text)
        if m:
            val = _parse_dollar(m.group(1))
            if val and val > 0:
                result.funded_backlog_millions = val
                break


# ── Recompete risk ────────────────────────────────────────────────────────────

def _extract_recompete_risk(text: str, result: EdgarResult) -> None:
    """Look for recompete, rebid, and contract concentration risk language."""
    recompete_patterns = [
        r'[Rr]ecompet[^.]{0,200}',
        r'[Rr]e-compet[^.]{0,200}',
        r'[Cc]ontract\s+(?:must\s+be\s+)?rebid[^.]{0,150}',
        r'[Oo]ption\s+(?:period|year)s?\s+(?:expire|expir)[^.]{0,150}',
        r'[Cc]ontract\s+expir[^.]{0,150}',
    ]
    excerpts = []
    for pat in recompete_patterns:
        for m in re.finditer(pat, text):
            excerpt = m.group(0).strip()[:200]
            if excerpt not in excerpts:
                excerpts.append(excerpt)
            if len(excerpts) >= 3:
                break

    if excerpts:
        result.recompete_risk_mentioned = True
        result.recompete_excerpts = excerpts[:3]

    # Concentration risk
    conc_patterns = [
        r'(?:significant|substantial|material)\s+portion[^.]{0,100}?(?:government|DoD|federal)',
        r'[Cc]oncentration\s+(?:of\s+)?(?:revenue|sales|business)[^.]{0,100}?(?:government|federal)',
        r'loss\s+of\s+(?:one|a)\s+(?:or\s+more\s+)?(?:significant|major|key)\s+(?:government\s+)?contract',
    ]
    for pat in conc_patterns:
        if re.search(pat, text):
            result.concentration_risk_mentioned = True
            break


# ── Pension ───────────────────────────────────────────────────────────────────

def _extract_pension(text: str, result: EdgarResult) -> None:
    """Extract pension/OPEB liability size."""
    pension_patterns = [
        r'[Pp]ension[^.]{0,120}?(\$[\d,.]+\s*(?:billion|million))[^.]{0,60}?(?:liability|obligation|deficit)',
        r'[Pp]ension\s+(?:benefit\s+)?obligation[^.]{0,80}?(\$[\d,.]+\s*(?:billion|million))',
        r'(?:underfunded|unfunded)[^.]{0,60}?pension[^.]{0,80}?(\$[\d,.]+\s*(?:billion|million))',
    ]
    for pat in pension_patterns:
        m = re.search(pat, text)
        if m:
            val = _parse_dollar(m.group(1))
            if val and val > 0:
                result.pension_liability_millions = val
                break


# ── Key programs ──────────────────────────────────────────────────────────────

# Known major DoD program names to look for
_PROGRAM_NAMES = [
    "F-35", "B-21", "Virginia-class", "Columbia-class", "THAAD", "Patriot",
    "C-130", "V-22", "CH-53", "UH-60", "Black Hawk", "Aegis", "DDG-51",
    "CVN", "SSBN", "SSN", "LPD", "LHD", "KC-46", "T-7A",
    "Sentinel", "GBSD", "LGM-35", "IVAS", "Army Vantage",
    "TRICARE", "JLTV", "Stryker", "Abrams", "Paladin",
    "GPS III", "SBIRS", "Next Gen OPIR", "WGS",
    "HIMARS", "Javelin", "Stinger", "ATACMS",
    "Electron", "Neutron", "Falcon 9",
]

def _extract_key_programs(text: str, result: EdgarResult) -> None:
    found = []
    for prog in _PROGRAM_NAMES:
        if re.search(re.escape(prog), text, re.IGNORECASE):
            found.append(prog)
    result.key_programs = found[:15]  # cap at 15


# ── Overlay into CompanyFundamentals ─────────────────────────────────────────

def overlay_edgar_into_fundamentals(
    f: "CompanyFundamentals",
    edgar: EdgarResult,
) -> None:
    """
    Write EDGAR-extracted values into CompanyFundamentals.
    Only overwrites fields that are currently None (EDGAR supplements, not replaces).
    Live yfinance data takes priority for financial ratios;
    EDGAR takes priority for government revenue % and backlog (it's the primary source).
    """
    # Regex extraction from free text is only trusted to REPLACE curated values when
    # it found at least two corroborating fields (medium/high confidence). A
    # low-confidence hit only fills fields that are empty.
    if (edgar.backlog_to_revenue is None and edgar.total_backlog_millions
            and f.annual_revenue_millions and f.annual_revenue_millions > 0):
        ratio = edgar.total_backlog_millions / f.annual_revenue_millions
        if 0.1 <= ratio <= 15:
            edgar.backlog_to_revenue = round(ratio, 2)
    trusted = edgar.extraction_confidence in ("medium", "high")
    # DoD revenue is a subset of U.S.-government revenue. A filed government share below
    # the DoD share being kept usually counts only *direct* sales (e.g. GE's 10% vs. its
    # defense work through primes) — a definition mismatch, so don't apply it.
    dod_after = edgar.dod_revenue_pct if edgar.dod_revenue_pct is not None else f.dod_revenue_pct
    if (edgar.us_government_revenue_pct is not None and dod_after is not None
            and edgar.us_government_revenue_pct + 1 < dod_after):
        f.data_notes = (f.data_notes + f" EDGAR government share {edgar.us_government_revenue_pct:g}% "
                        f"not applied: below the DoD share ({dod_after:g}%), likely direct sales only.").strip()
        edgar.us_government_revenue_pct = None
    replaced = []
    for fld, val in (("government_revenue_pct", edgar.us_government_revenue_pct),
                     ("dod_revenue_pct", edgar.dod_revenue_pct),
                     ("backlog_to_revenue", edgar.backlog_to_revenue)):
        if val is None:
            continue
        current = getattr(f, fld)
        if current is None or trusted:
            if current is not None and abs(current - val) > 1e-9:
                replaced.append(f"{fld} {current:g}→{val:g}")
            setattr(f, fld, val)
    if replaced:
        f.data_notes = (f.data_notes + " EDGAR replaced: " + ", ".join(replaced) + ".").strip()

    # Revenue sanity check — if EDGAR total revenue is within 20% of yfinance, trust yfinance
    if edgar.total_revenue_millions and f.annual_revenue_millions is None:
        f.annual_revenue_millions = edgar.total_revenue_millions

    # Update data notes
    if edgar.extraction_confidence in ("medium", "high"):
        note_parts = [f"EDGAR 10-K ({edgar.filing_date or 'date unknown'}, confidence={edgar.extraction_confidence})."]
        if edgar.us_government_revenue_pct:
            note_parts.append(f"Gov rev: {edgar.us_government_revenue_pct:.0f}%.")
        if edgar.dod_revenue_pct:
            note_parts.append(f"DoD rev: {edgar.dod_revenue_pct:.0f}%.")
        if edgar.total_backlog_millions:
            note_parts.append(f"Backlog: ${edgar.total_backlog_millions:.0f}M.")
        f.data_notes = (f.data_notes + " " + " ".join(note_parts)).strip()

    # Flag pension risk in data notes
    if edgar.pension_liability_millions and edgar.pension_liability_millions > 500:
        f.data_notes += f" ⚠️ Pension liability: ${edgar.pension_liability_millions:.0f}M."


# ── XBRL structured data (fast, no HTML scraping) ────────────────────────────

def fetch_xbrl_financials(ticker: str) -> Dict[str, any]:
    """
    Fetch structured financial data from EDGAR's XBRL API.
    Much faster and more reliable than HTML scraping.
    Returns a dict with primary-source annual financials.
    Never raises — returns empty dict on failure.

    Key outputs:
      revenues        [(year_str, dollars)] last 5 FY
      backlog         float | None  (most recent FY, dollars)
      op_cash_flows   [(year_str, dollars)] last 5 FY
      capex           [(year_str, dollars)] last 5 FY (payments, positive)
      backlog_to_rev  float | None  (backlog / most_recent_revenue)
      fcf_margin_3yr  float | None  (3-yr avg FCF / revenue, in % form)
      rev_cagr_3yr    float | None  (3yr CAGR in %, e.g. 5.2 = 5.2%)
      latest_rev      float | None  (dollars)
    """
    cik = _get_cik(ticker)
    if not cik:
        return {}

    try:
        time.sleep(RATE_LIMIT)
        r = requests.get(
            f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json",
            headers={"User-Agent": SEC_USER_AGENT},
            timeout=25,
        )
        if r.status_code != 200:
            return {}

        facts = r.json().get("facts", {}).get("us-gaap", {})

        def get_fy_values(concept: str, units: str = "USD") -> list:
            data = facts.get(concept, {}).get("units", {}).get(units, [])
            annual = [x for x in data
                      if x.get("form") in ("10-K", "10-K/A") and x.get("fp") == "FY"]
            return sorted(annual, key=lambda x: x["end"])

        def dedup_by_year(rows: list) -> list:
            """For each fiscal year, keep the entry with the largest value.
            Handles amended 10-K/A filings and companies with non-Dec fiscal years
            that sometimes generate duplicate year-end entries."""
            by_year: dict[str, int] = {}
            for x in rows:
                yr = x["end"][:4]
                if yr not in by_year or x["val"] > by_year[yr]:
                    by_year[yr] = x["val"]
            return sorted(by_year.items())  # [(year_str, value), ...]

        # Revenue — try all concepts, pick the one with the most recent data.
        # `or` short-circuits on non-empty lists, so a concept with stale 2009
        # data blocks the fallback that has current 2025 data (e.g. HON).
        _rev_candidates = [
            get_fy_values("Revenues"),
            get_fy_values("RevenueFromContractWithCustomerExcludingAssessedTax"),
            get_fy_values("SalesRevenueNet"),
            get_fy_values("SalesRevenueGoodsNet"),
        ]
        def _latest_year(rows: list) -> int:
            return max((int(x["end"][:4]) for x in rows), default=0)
        rev_rows = max(_rev_candidates, key=_latest_year) if any(_rev_candidates) else []
        revenues = dedup_by_year(rev_rows)[-5:] if rev_rows else []

        # Backlog (Remaining Performance Obligations = contractual backlog)
        rpo_rows = get_fy_values("RevenueRemainingPerformanceObligation")
        backlog = rpo_rows[-1]["val"] if rpo_rows else None

        # Operating cash flow
        ocf_rows = get_fy_values("NetCashProvidedByUsedInOperatingActivities")
        op_cash_flows = dedup_by_year(ocf_rows)[-5:] if ocf_rows else []

        # Capex — merge both standard concepts; dedup picks max per year so the
        # more recent (and usually larger) "productive assets" figure wins for LMT.
        capex_rows = (
            get_fy_values("PaymentsToAcquirePropertyPlantAndEquipment") +
            get_fy_values("PaymentsToAcquireProductiveAssets")
        )
        capex_vals = dedup_by_year(capex_rows)[-5:] if capex_rows else []

        # Derived: backlog / revenue
        latest_rev = revenues[-1][1] if revenues else None
        latest_year = int(revenues[-1][0]) if revenues else 0
        import datetime as _dt
        _stale = latest_year < _dt.date.today().year - _STALE_AFTER_YEARS
        backlog_to_rev = (backlog / latest_rev) if (backlog and latest_rev and latest_rev > 0 and not _stale) else None

        # Derived: 3-year normalized FCF margin (skip if data is stale)
        fcf_margin_3yr = None
        if not _stale and op_cash_flows and capex_vals and revenues:
            ocf_by_yr = dict(op_cash_flows)
            cap_by_yr = dict(capex_vals)
            rev_by_yr = dict(revenues)
            margins = []
            for yr, rev in sorted(rev_by_yr.items())[-3:]:
                if yr in ocf_by_yr and yr in cap_by_yr and rev > 0:
                    fcf = ocf_by_yr[yr] - cap_by_yr[yr]
                    margins.append(fcf / rev * 100)
            if margins:
                fcf_margin_3yr = sum(margins) / len(margins)

        # Derived: 3-year revenue CAGR using actual year span (skip if data is stale)
        rev_cagr_3yr = None
        if not _stale and len(revenues) >= 4:
            yr_start, r_start = revenues[-4]
            yr_end,   r_end   = revenues[-1]
            n_years = int(yr_end) - int(yr_start)
            # Require the span to be 2-4 years (guard against M&A / XBRL gaps)
            if r_start > 0 and r_end > 0 and 2 <= n_years <= 4:
                rev_cagr_3yr = ((r_end / r_start) ** (1 / n_years) - 1) * 100

        return {
            "cik": cik,
            "revenues": revenues,
            "backlog": backlog,
            "op_cash_flows": op_cash_flows,
            "capex": capex_vals,
            "backlog_to_rev": backlog_to_rev,
            "fcf_margin_3yr": fcf_margin_3yr,
            "rev_cagr_3yr": rev_cagr_3yr,
            "latest_rev": latest_rev,
        }

    except Exception:
        return {}


def overlay_xbrl_into_fundamentals(f: "CompanyFundamentals", xbrl: Dict) -> None:
    """
    Overlay XBRL-derived primary-source data into CompanyFundamentals.
    XBRL is authoritative for backlog and 3-year normalized FCF.
    """
    if not xbrl:
        return

    # Backlog — EDGAR XBRL is primary source
    if xbrl.get("backlog_to_rev") is not None:
        f.backlog_to_revenue = xbrl["backlog_to_rev"]

    # 3-year normalized FCF margin — more reliable than TTM
    if xbrl.get("fcf_margin_3yr") is not None:
        f.free_cash_flow_margin = xbrl["fcf_margin_3yr"]

    # 3-year revenue CAGR as narrative context signal.
    # Guard: suppress extreme negative CAGRs that result from corporate restructuring
    # (e.g. GE Aerospace after Vernova spinoff: old GE revenue ~$74B → ~$38B = -15.7% CAGR
    # with no organic decline). If CAGR < -12% the signal is likely a spinoff/divestiture
    # artifact and would corrupt the "why it might not matter" narrative.
    cagr = xbrl.get("rev_cagr_3yr")
    if cagr is not None and hasattr(f, "revenue_cagr_3yr"):
        if cagr >= -12.0:
            f.revenue_cagr_3yr = cagr

    # Revenue sanity check
    if xbrl.get("latest_rev") and f.annual_revenue_millions is None:
        f.annual_revenue_millions = xbrl["latest_rev"] / 1e6
