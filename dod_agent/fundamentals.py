"""
Fundamentals loader.

Priority chain (per ticker):
  1. yfinance  — live market data, income statement, balance sheet
  2. mock_fundamentals.json — curated overrides (gov revenue %, backlog, moat, ROIC)
  3. stub — all None, scores conservatively

The mock file acts as an *overlay* on top of yfinance, filling fields
yfinance doesn't provide (gov revenue %, DoD %, backlog/rev, moat rating, ROIC).
This gives us the best of both: live prices/multiples + curated strategic context.

Usage:
    from dod_agent.fundamentals import get_fundamentals_or_stub
    f = get_fundamentals_or_stub("BWXT")           # auto mode
    f = get_fundamentals_or_stub("BWXT", live=True) # force yfinance
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Dict, Optional

from dod_agent.config import CURATED_GOV_REVENUE_PCT, MOCK_FUNDAMENTALS_PATH
from dod_agent.models import CompanyFundamentals, MacroContext

log = logging.getLogger(__name__)

# ── Mock cache ────────────────────────────────────────────────────────────────
_MOCK_CACHE: Dict[str, dict] = {}        # raw dicts from JSON
_LIVE_CACHE: Dict[str, CompanyFundamentals] = {}  # yfinance results


def _load_mock_raw() -> Dict[str, dict]:
    global _MOCK_CACHE
    if not _MOCK_CACHE:
        with open(MOCK_FUNDAMENTALS_PATH) as f:
            _MOCK_CACHE = json.load(f)
    return _MOCK_CACHE


# ── yfinance fetcher ──────────────────────────────────────────────────────────

def get_fundamentals_from_yfinance(ticker: str) -> Optional[CompanyFundamentals]:
    """
    Fetch live fundamentals. Extracts every useful field yfinance exposes,
    then overlays curated fields from mock_fundamentals.json for anything
    yfinance doesn't reliably provide (gov revenue %, ROIC, backlog, moat).
    """
    try:
        import yfinance as yf
    except ImportError:
        log.warning("[yfinance] Not installed. Run: pip install yfinance")
        return None

    try:
        stock = yf.Ticker(ticker)
        info  = stock.info or {}

        if not info or info.get("regularMarketPrice") is None and info.get("currentPrice") is None:
            log.warning(f"[yfinance] No data returned for {ticker}")
            return None

        # ── Basic size ────────────────────────────────────────────────────────
        mc  = info.get("marketCap")
        rev = info.get("totalRevenue")
        mc_m  = _m(mc)
        rev_m = _m(rev)

        # ── Margins ───────────────────────────────────────────────────────────
        op_margin = _pct(info.get("operatingMargins"))
        fcf_margin = _derive_fcf_margin(info, stock)

        # ── ROIC: derive from yfinance cash flow / balance sheet ──────────────
        roic = _derive_roic(stock, info)

        # ── FCF yield ─────────────────────────────────────────────────────────
        # Use same cashflow-derived FCF as _derive_fcf_margin for consistency
        fcf_yield = None
        fcf = info.get("freeCashflow")
        if fcf is None:
            try:
                cf = stock.cashflow
                if cf is not None and not cf.empty:
                    fcf = _row(cf, ["Free Cash Flow", "FreeCashFlow", "Free Cash Flow"], cf.columns[0])
            except Exception:
                pass
        mc_raw = info.get("marketCap")
        if fcf and mc_raw and mc_raw > 0:
            fcf_yield = round(fcf / mc_raw * 100, 2)

        # ── Valuation ─────────────────────────────────────────────────────────
        pe       = info.get("trailingPE")
        fwd_pe   = info.get("forwardPE")
        ev_ebitda = info.get("enterpriseToEbitda")
        pb       = info.get("priceToBook")

        # Sanity-cap absurd yfinance PE values
        if pe and (pe > 2000 or pe < 0):
            pe = None
        if fwd_pe and (fwd_pe > 2000 or fwd_pe < 0):
            fwd_pe = None

        # ── Balance sheet ─────────────────────────────────────────────────────
        de             = _de_ratio(info)
        current_ratio  = info.get("currentRatio")
        net_debt_m     = _net_debt(info)
        debt_ebitda    = _debt_ebitda(info)
        interest_cov   = _interest_coverage(info, stock)

        # ── Earnings stability: count profitable years from financials ────────
        earn_stability = _earnings_stability(stock)

        # ── Ownership ─────────────────────────────────────────────────────────
        insider_pct = _pct(info.get("heldPercentInsiders"))

        # Net insider buying (last 6 months) — % of held shares net purchased.
        # Positive = insiders buying on open market; negative = net selling.
        # yfinance.insider_purchases has a summary row "% Net Shares Purchased (Sold)".
        insider_net_pct = None
        try:
            _ip = stock.insider_purchases
            if _ip is not None and not _ip.empty:
                _mask = _ip.iloc[:, 0].astype(str).str.strip() == "% Net Shares Purchased (Sold)"
                if _mask.any():
                    _v = _ip[_mask].iloc[0, 1]
                    import pandas as _pd
                    if _pd.notna(_v):
                        insider_net_pct = round(float(_v), 4)  # already a fraction (0.273 = 27.3%)
        except Exception:
            pass

        # Share count and price for DCF
        shares_m = None
        price = info.get("currentPrice") or info.get("regularMarketPrice")
        shares_out = info.get("sharesOutstanding")
        if shares_out:
            shares_m = round(shares_out / 1_000_000, 1)
        elif mc_m and price and price > 0:
            shares_m = round(mc_m / price, 1)

        # Gross margin — reliable from yfinance info
        gross_margin_raw = info.get("grossMargins")
        gross_margin = round(float(gross_margin_raw) * 100, 1) if gross_margin_raw is not None else None

        # Revenue growth (1yr YoY) — from yfinance info; fall back to income stmt
        rev_growth_raw = info.get("revenueGrowth")
        if rev_growth_raw is not None:
            revenue_growth_1yr = round(float(rev_growth_raw) * 100, 1)
        else:
            revenue_growth_1yr = _derive_revenue_growth(stock)
        revenue_cagr_3yr = _derive_3yr_revenue_cagr(stock)

        # Forward revenue growth — analyst consensus (avg of current-year and next-year estimates)
        revenue_growth_forward = None
        try:
            rev_est = stock.revenue_estimate
            if rev_est is not None and not rev_est.empty:
                growth_vals = []
                for period in ["0y", "+1y"]:
                    if period in rev_est.index:
                        g = rev_est.loc[period, "growth"]
                        if g is not None and not (isinstance(g, float) and g != g):  # not NaN
                            growth_vals.append(float(g) * 100)
                if growth_vals:
                    revenue_growth_forward = round(sum(growth_vals) / len(growth_vals), 1)
        except Exception:
            pass

        # Staleness check — warn if most recent filing > 180 days old
        stale_note = ""
        most_recent_ts = info.get("mostRecentQuarter") or info.get("lastFiscalYearEnd")
        if most_recent_ts:
            from datetime import datetime as _dt
            days_old = (_dt.now().timestamp() - most_recent_ts) / 86400
            if days_old > 180:
                stale_note = f" ⚠️ STALE: most recent filing ~{int(days_old / 30)}mo ago — verify current data."

        # ── Analyst consensus ─────────────────────────────────────────────────
        analyst_count = info.get("numberOfAnalystOpinions")
        analyst_target = info.get("targetMeanPrice")
        analyst_rec    = info.get("recommendationKey")
        upside_to_target = None
        if analyst_target and price and price > 0:
            upside_to_target = round((analyst_target - price) / price * 100, 1)

        # ── Price momentum ────────────────────────────────────────────────────
        high_52w = info.get("fiftyTwoWeekHigh")
        low_52w  = info.get("fiftyTwoWeekLow")
        pct_off_high = None
        if high_52w and price and high_52w > 0:
            pct_off_high = round((price - high_52w) / high_52w * 100, 1)
        return_1yr = _pct(info.get("52WeekChange"))

        # ── Short interest ────────────────────────────────────────────────────
        short_pct_float = _pct(info.get("shortPercentOfFloat"))
        short_ratio     = info.get("shortRatio")  # days to cover (float)
        if isinstance(short_ratio, (int, float)) and short_ratio > 200:
            short_ratio = None  # yfinance sometimes returns junk values

        # ── Liquidity ─────────────────────────────────────────────────────────
        avg_vol = info.get("averageVolume10days") or info.get("averageVolume")
        avg_vol = float(avg_vol) if isinstance(avg_vol, (int, float)) and avg_vol > 0 else None

        # ── Capital return ────────────────────────────────────────────────────
        # yfinance has two dividend yield fields:
        #   trailingAnnualDividendYield — consistently fractional (0.025 = 2.5%); preferred
        #   dividendYield               — inconsistent format; some tickers return 0.09 for 9%,
        #                                 others return 0.09 for 0.09% (TXT bug: actual 0.088%)
        # Prefer trailingAnnualDividendYield; fall back to dividendYield with heuristic.
        # Cap at 20% — defense/industrial yields above that are data errors.
        _trailing_dy = info.get("trailingAnnualDividendYield")
        _dy_raw      = info.get("dividendYield")
        if _trailing_dy is not None:
            _tdy = float(_trailing_dy) * 100  # fractional → percent
            div_yield = round(_tdy, 2) if 0 <= _tdy <= 20 else None
        elif _dy_raw is not None:
            _dy = float(_dy_raw)
            div_yield = round(_dy if _dy > 0.3 else _dy * 100, 2)
            div_yield = div_yield if div_yield <= 20 else None
        else:
            div_yield = None
        payout_rat  = _pct(info.get("payoutRatio"))
        shares_chg  = _derive_shares_change(stock)

        # ── Next earnings date ────────────────────────────────────────────────
        next_earn = _get_next_earnings(info, stock)

        # ── Margin trends (YoY delta in percentage points) ────────────────────
        op_margin_delta = None
        gross_margin_delta_val = None
        try:
            _inc = stock.income_stmt
            if _inc is not None and not _inc.empty and len(_inc.columns) >= 2:
                c0, c1 = _inc.columns[0], _inc.columns[1]
                r0 = _row(_inc, ["Total Revenue", "Revenue"], c0)
                r1 = _row(_inc, ["Total Revenue", "Revenue"], c1)
                if r0 and r1 and r0 > 0 and r1 > 0:
                    o0 = _row(_inc, ["Operating Income", "EBIT", "Operating Profit"], c0)
                    o1 = _row(_inc, ["Operating Income", "EBIT", "Operating Profit"], c1)
                    g0 = _row(_inc, ["Gross Profit"], c0)
                    g1 = _row(_inc, ["Gross Profit"], c1)
                    if o0 is not None and o1 is not None:
                        op_margin_delta = round(o0 / r0 * 100 - o1 / r1 * 100, 1)
                    if g0 is not None and g1 is not None:
                        gross_margin_delta_val = round(g0 / r0 * 100 - g1 / r1 * 100, 1)
        except Exception:
            pass

        f_live = CompanyFundamentals(
            ticker=ticker,
            company_name=info.get("longName", ticker),
            market_cap_millions=mc_m,
            annual_revenue_millions=rev_m,
            current_price=price,
            shares_millions=shares_m,
            # These need overlay from curated data — yfinance doesn't have them
            government_revenue_pct=None,
            dod_revenue_pct=None,
            backlog_to_revenue=None,
            moat_rating=None,
            # Live fields
            roe=_pct(info.get("returnOnEquity")),
            roic=roic,
            free_cash_flow_margin=fcf_margin,
            operating_margin=op_margin,
            gross_margin=gross_margin,
            revenue_growth_1yr=revenue_growth_1yr,
            revenue_growth_forward=revenue_growth_forward,
            pe_ratio=pe,
            forward_pe=fwd_pe,
            ev_ebitda=ev_ebitda,
            price_to_book=pb,
            fcf_yield=fcf_yield,
            debt_equity=de,
            current_ratio=current_ratio,
            interest_coverage=interest_cov,
            net_debt_millions=net_debt_m,
            debt_ebitda=debt_ebitda,
            insider_ownership_pct=insider_pct,
            insider_net_pct_6m=insider_net_pct,
            earnings_stability_years=earn_stability,
            data_source="yfinance",
            data_notes=(f"Live yfinance data. MarketCap=${mc_m:.0f}M." if mc_m else "Live yfinance data.") + stale_note,
            analyst_count=analyst_count,
            analyst_target_price=analyst_target,
            analyst_recommendation=analyst_rec,
            upside_to_target=upside_to_target,
            price_52w_high=high_52w,
            price_52w_low=low_52w,
            pct_off_52w_high=pct_off_high,
            return_1yr=return_1yr,
            operating_margin_delta=op_margin_delta,
            gross_margin_delta=gross_margin_delta_val,
            short_pct_of_float=short_pct_float,
            short_ratio_days=short_ratio,
            dividend_yield=div_yield,
            payout_ratio=payout_rat,
            shares_chg_1yr_pct=shares_chg,
            next_earnings_date=next_earn,
            revenue_cagr_3yr=revenue_cagr_3yr,
            avg_daily_volume=avg_vol,
        )

        # ── Overlay curated fields from mock ──────────────────────────────────
        mock_raw = _load_mock_raw().get(ticker.upper(), {})
        if mock_raw:
            _overlay(f_live, mock_raw)
            f_live.data_source = "yfinance+overlay"
            f_live.data_notes += " Curated overlay: gov_rev%, DoD%, backlog, moat, ROIC."

        # ── Fallback: config.CURATED_GOV_REVENUE_PCT ──────────────────────────
        # That table holds TOTAL U.S.-government revenue % (DoD + civil + CMS…), so it
        # may only fill government_revenue_pct. It used to be written into
        # dod_revenue_pct, which would count e.g. Medicare revenue as DoD exposure.
        _apply_gov_revenue_table(f_live)

        return f_live

    except Exception as e:
        log.warning(f"[yfinance] Error fetching {ticker}: {e}")
        return None


def _apply_gov_revenue_table(f: CompanyFundamentals) -> None:
    """Fill government_revenue_pct (never dod_revenue_pct) from config's total-gov table."""
    if f.government_revenue_pct is None:
        curated = CURATED_GOV_REVENUE_PCT.get(f.ticker.upper())
        if curated is not None:
            f.government_revenue_pct = curated


def _overlay(f: CompanyFundamentals, mock: dict) -> None:
    """
    Fill in fields from the curated overlay dict.

    Two categories:
    - overlay_if_none: only apply when yfinance returned nothing (live data wins)
    - always_override: curated value always wins because yfinance is unreliable
      (e.g. earnings_stability_years — yfinance is capped at 4 years of history)
    """
    overlay_if_none = [
        "government_revenue_pct", "dod_revenue_pct", "backlog_to_revenue",
        "moat_rating", "roic",
        # DCF growth-blend anchors (40% / 35% weights) — yfinance often lacks them
        "revenue_cagr_3yr", "revenue_growth_forward",
    ]
    for fld in overlay_if_none:
        if getattr(f, fld) is None and fld in mock:
            setattr(f, fld, mock[fld])

    # free_cash_flow_margin: yfinance TTM FCF can be distorted by capex cycles or
    # one-time operating cash items. The curated overlay stores a 5-year normalized
    # FCF/revenue average from 10-K data — that value is used when present.
    # annual_revenue_override: set to true in the overlay when yfinance systematically
    # returns wrong revenue (e.g., fiscal year timing issues, segment-only data).
    # shares_chg_1yr_pct: a curated buyback/dilution figure beats yfinance's
    # diluted-share delta, which jumps on M&A share issuance and split timing.
    always_override = ["earnings_stability_years", "free_cash_flow_margin", "shares_chg_1yr_pct"]
    for fld in always_override:
        if fld in mock and mock[fld] is not None:
            setattr(f, fld, mock[fld])

    if mock.get("curated_as_of"):
        f.curated_as_of = mock["curated_as_of"]

    if mock.get("annual_revenue_override") and "annual_revenue_millions" in mock:
        f.annual_revenue_millions = mock["annual_revenue_millions"]


# ── ROIC derivation ───────────────────────────────────────────────────────────

def _derive_roic(stock, info: dict) -> Optional[float]:
    """
    ROIC = NOPAT / Invested Capital
    NOPAT  ≈ Operating Income × (1 - tax rate)
    IC     ≈ Total Assets - Current Liabilities - Cash
    Uses annual financials from yfinance.
    """
    try:
        bs  = stock.balance_sheet     # columns = dates
        inc = stock.income_stmt

        if bs is None or inc is None or bs.empty or inc.empty:
            return None

        # Most recent column
        bs_col  = bs.columns[0]
        inc_col = inc.columns[0]

        op_income = _row(inc, ["Operating Income", "EBIT", "Operating Profit"], inc_col)
        total_assets = _row(bs, ["Total Assets"], bs_col)
        current_liab = _row(bs, ["Current Liabilities", "Total Current Liabilities"], bs_col)
        cash         = _row(bs, ["Cash And Cash Equivalents", "Cash", "Cash And Short Term Investments"], bs_col)

        if op_income is None or total_assets is None:
            return None

        tax_rate = 0.21  # US statutory; good enough for screening
        nopat    = op_income * (1 - tax_rate)
        ic       = total_assets - (current_liab or 0) - (cash or 0)
        if ic <= 0:
            return None

        roic = round(nopat / ic * 100, 1)
        return roic if -50 < roic < 200 else None  # sanity bounds

    except Exception:
        return None


def _derive_revenue_growth(stock) -> Optional[float]:
    """YoY revenue growth from the two most recent annual income statements."""
    try:
        inc = stock.income_stmt
        if inc is None or inc.empty or len(inc.columns) < 2:
            return None
        cols = inc.columns
        rev_current = _row(inc, ["Total Revenue", "Revenue"], cols[0])
        rev_prior   = _row(inc, ["Total Revenue", "Revenue"], cols[1])
        if rev_current and rev_prior and rev_prior > 0:
            return round((rev_current - rev_prior) / rev_prior * 100, 1)
    except Exception:
        pass
    return None


def _derive_3yr_revenue_cagr(stock) -> Optional[float]:
    """
    3-year revenue CAGR from income statement history.
    yfinance provides up to 4 years — index 0 = most recent, index 3 = 3 years ago.
    Returns None when fewer than 4 years of data are available.
    """
    try:
        inc = stock.income_stmt
        if inc is None or inc.empty or len(inc.columns) < 4:
            return None
        cols = inc.columns
        rev_current = _row(inc, ["Total Revenue", "Revenue"], cols[0])
        rev_3yr_ago = _row(inc, ["Total Revenue", "Revenue"], cols[3])
        if rev_current and rev_3yr_ago and rev_3yr_ago > 0 and rev_current > 0:
            cagr = ((rev_current / rev_3yr_ago) ** (1 / 3) - 1) * 100
            # Sanity bounds: >100% or <-40% 3yr CAGR is likely a merger/divestiture artifact
            return round(cagr, 1) if -40 < cagr < 100 else None
    except Exception:
        pass
    return None


def _row(df, names: list, col) -> Optional[float]:
    import math
    for name in names:
        if name in df.index:
            val = df.loc[name, col]
            try:
                result = float(val)
                if math.isnan(result) or math.isinf(result):
                    continue
                return result
            except (TypeError, ValueError):
                continue
    return None


# ── Balance sheet helpers ─────────────────────────────────────────────────────

def _de_ratio(info: dict) -> Optional[float]:
    de = info.get("debtToEquity")
    if de is not None and de >= 0:
        # yfinance consistently returns debtToEquity as a percentage
        # (e.g., 176.9 = 176.9% = 1.769x ratio; 19.3 = 19.3% = 0.193x ratio).
        # Always divide by 100 — the old threshold of >20 mis-classified values
        # between 0 and 20 as direct ratios (e.g., AVAV 19.3% D/E → showed as 19.3x).
        return round(de / 100, 2)
    return None


def _net_debt(info: dict) -> Optional[float]:
    total_debt = info.get("totalDebt", 0) or 0
    cash       = info.get("totalCash", 0) or 0
    if total_debt or cash:
        return round((total_debt - cash) / 1_000_000, 1)
    return None


def _debt_ebitda(info: dict) -> Optional[float]:
    total_debt = info.get("totalDebt")
    ebitda     = info.get("ebitda")
    if total_debt and ebitda and ebitda > 0:
        return round(total_debt / ebitda, 2)
    return None


def _interest_coverage(info: dict, stock) -> Optional[float]:
    """
    EBIT / |Interest Expense| from income statement.
    Positive = EBIT covers interest; negative = operating loss cannot service debt.
    yfinance stores interest expense as a negative number (expense convention), so we
    divide by abs(int_exp) to get the correct signed coverage ratio.
    """
    try:
        inc = stock.income_stmt
        if inc is None or inc.empty:
            return None
        col = inc.columns[0]
        ebit    = _row(inc, ["EBIT", "Operating Income"], col)
        int_exp = _row(inc, ["Interest Expense", "Interest Expense Non Operating"], col)
        if ebit is not None and int_exp is not None and int_exp != 0:
            return round(ebit / abs(int_exp), 1)
    except Exception:
        pass
    return None


def _earnings_stability(stock) -> Optional[int]:
    """
    Count consecutive years of positive net income.

    LIMITATION: yfinance returns at most 4 years of income statement history.
    The maximum this function can return is 4, regardless of actual track record.
    Companies with 20+ year records score identically to 4-year-old companies
    unless overridden via mock_fundamentals.json (earnings_stability_years field).
    Always provide this field in the curated overlay for established defense primes.
    """
    try:
        inc = stock.income_stmt
        if inc is None or inc.empty:
            return None
        count = 0
        for col in inc.columns:
            ni = _row(inc, ["Net Income", "Net Income Common Stockholders"], col)
            if ni is not None and ni > 0:
                count += 1
            else:
                break
        return count if count > 0 else 0
    except Exception:
        return None


def _derive_shares_change(stock) -> Optional[float]:
    """
    % change in diluted shares outstanding YoY.
    Negative = buyback (good), Positive = dilution (bad).
    """
    try:
        inc = stock.income_stmt
        if inc is None or inc.empty or len(inc.columns) < 2:
            return None
        c0, c1 = inc.columns[0], inc.columns[1]
        s0 = _row(inc, ["Diluted Average Shares", "Basic Average Shares"], c0)
        s1 = _row(inc, ["Diluted Average Shares", "Basic Average Shares"], c1)
        if s0 and s1 and s1 > 0:
            chg = round((s0 - s1) / s1 * 100, 1)
            # Sanity bounds: >25% change either way is likely a split/merger, not organic
            return chg if -25 < chg < 25 else None
    except Exception:
        pass
    return None


def _get_next_earnings(info: dict, stock) -> Optional[str]:
    """Return next upcoming earnings date as 'YYYY-MM-DD' string, or None."""
    from datetime import datetime as _dt
    ts = info.get("earningsTimestamp")
    if ts:
        try:
            dt = _dt.fromtimestamp(int(ts))
            if dt > _dt.now():
                return dt.strftime("%Y-%m-%d")
        except Exception:
            pass
    try:
        cal = stock.calendar
        if cal is not None and isinstance(cal, dict):
            dates = cal.get("Earnings Date", [])
            if not hasattr(dates, "__iter__"):
                dates = [dates]
            for ed in dates:
                try:
                    if hasattr(ed, "to_pydatetime"):
                        ed = ed.to_pydatetime()
                    if ed > _dt.now():
                        return ed.strftime("%Y-%m-%d")
                except Exception:
                    continue
    except Exception:
        pass
    return None


# ── Margin helpers ────────────────────────────────────────────────────────────

def _derive_fcf_margin(info: dict, stock=None) -> Optional[float]:
    fcf = info.get("freeCashflow")
    rev = info.get("totalRevenue")
    # Fallback: read directly from the cashflow statement when info omits it
    # (yfinance's freeCashflow field is sometimes None even when data exists, e.g. LHX)
    if fcf is None and stock is not None:
        try:
            cf = stock.cashflow
            if cf is not None and not cf.empty:
                col = cf.columns[0]
                fcf_raw = _row(cf, ["Free Cash Flow", "FreeCashFlow", "Free Cash Flow"], col)
                if fcf_raw is not None:
                    fcf = fcf_raw
        except Exception:
            pass
    if fcf and rev and rev > 0:
        return round(fcf / rev * 100, 2)
    return None


def _pct(val) -> Optional[float]:
    if val is None:
        return None
    return round(float(val) * 100, 2)


def _m(val) -> Optional[float]:
    """Convert raw dollar value to millions."""
    if val is None:
        return None
    return round(val / 1_000_000, 1)


# ── Public interface ──────────────────────────────────────────────────────────

def get_fundamentals(ticker: str) -> Optional[CompanyFundamentals]:
    """Load from mock only (used for pure mock runs)."""
    raw = _load_mock_raw().get(ticker.upper())
    if raw is None:
        return None
    # Filter to only valid CompanyFundamentals fields; guards against stale JSON keys
    # that no longer exist in the dataclass (would raise TypeError on **raw).
    import dataclasses
    valid_fields = {f.name for f in dataclasses.fields(CompanyFundamentals)} - {"ticker", "data_source"}
    filtered = {k: v for k, v in raw.items() if k in valid_fields}
    return CompanyFundamentals(ticker=ticker, data_source="mock", **filtered)


def get_fundamentals_or_stub(
    ticker: str,
    company_name: str = "",
    live: bool = False,
) -> CompanyFundamentals:
    """
    Main entry point.
    live=True  → try yfinance first, fall back to mock then stub
    live=False → mock only, fall back to stub
    """
    if live:
        if ticker in _LIVE_CACHE:
            return _LIVE_CACHE[ticker]
        f = get_fundamentals_from_yfinance(ticker)
        if f:
            _LIVE_CACHE[ticker] = f
            return f
        # yfinance failed — fall through to mock
        log.warning(f"[fundamentals] yfinance failed for {ticker}, falling back to mock")

    # Mock
    f = get_fundamentals(ticker)
    if f:
        return f

    # Stub — unknown company, all None
    return CompanyFundamentals(
        ticker=ticker,
        company_name=company_name or ticker,
        data_source="none",
        data_notes="No data available. Scores are conservative floor estimates. Verify manually.",
    )


def get_macro_context(live: bool = True) -> MacroContext:
    """
    Fetch current macro environment data.
    Pulls 10-yr and 3-month Treasury yields from yfinance (^TNX, ^IRX).
    Falls back gracefully if offline or yfinance is unavailable.

    DCF baseline Rf = 4.5% (implied by 9% base WACC, beta~1, ERP~4.5%).
    iv_impact_pct starts as a rule-of-thumb estimate (~10.8% per 1pp: terminal
    value = 70% of IV, WACC=9%, terminal_g=2.5%); the report replaces it with the
    median exact impact from re-running each company's DCF at the live rate.
    """
    ctx = MacroContext()
    ctx.fetch_date = datetime.now().strftime("%Y-%m-%d")

    if not live:
        return ctx

    try:
        import yfinance as yf

        # 10-year Treasury yield — primary risk-free rate proxy
        tnx = yf.Ticker("^TNX")
        hist = tnx.history(period="5d")
        if not hist.empty:
            ctx.ten_year_yield = round(float(hist["Close"].iloc[-1]), 2)

        # 3-month T-Bill — yield curve shape / inversion signal
        irx = yf.Ticker("^IRX")
        hist3 = irx.history(period="5d")
        if not hist3.empty:
            ctx.three_month_yield = round(float(hist3["Close"].iloc[-1]), 2)

    except Exception as e:
        ctx.fetch_error = str(e)[:120]

    if ctx.ten_year_yield is not None:
        ctx.rate_delta_pp = round(ctx.ten_year_yield - ctx.dcf_baseline_rf, 2)
        # IV sensitivity: TV = 70% of total IV, WACC=9%, terminal_g=2.5%
        # dIV/IV ≈ -TV_pct / (WACC - g) × Δrate = -0.70/0.065 × Δrate ≈ -10.77× Δrate
        sensitivity = 0.70 / (0.09 - 0.025)
        ctx.iv_impact_pct = round(-sensitivity * (ctx.rate_delta_pp / 100) * 100, 1)

    return ctx
