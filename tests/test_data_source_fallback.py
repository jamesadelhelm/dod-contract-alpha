"""
Live contract-source failure handling and USAspending request shaping.

The report's "DATA SOURCE FALLBACK" banner only works if a failed live fetch
actually reaches load_and_enrich() as a failure. These tests pin that: network
errors, HTTP errors, and empty result sets must all produce a fallback note
(not a silent swap to demo data), and --days must actually change the query.
"""
import datetime

import pytest

from dod_agent import fetch_usaspending as fu
from dod_agent import parse_contracts as pc
from dod_agent.models import ContractType


def _award(**overrides):
    a = {
        "Award ID": "N0001",
        "generated_internal_id": "CONT_AWD_N0001",
        "Recipient Name": "ELECTRIC BOAT CORPORATION",
        "Award Amount": 250_000_000,
        "Description": "Virginia-class submarine construction",
        "Awarding Agency": "Department of Defense",
        "Awarding Sub Agency": "Department of the Navy",
        "Contract Award Type": "DEFINITIVE CONTRACT",
        "Type of Contract Pricing": "",
        "Period of Performance Current End Date": "2031-06-30",
    }
    a.update(overrides)
    return a


def _txn(**overrides):
    t = {
        "Award ID": "N0001", "generated_internal_id": "CONT_AWD_N0001",
        "Recipient Name": "ELECTRIC BOAT CORPORATION", "Action Date": "2026-05-01",
        "Transaction Amount": 250_000_000, "Transaction Description": "Virginia-class submarine construction",
        "Award Type": "DEFINITIVE CONTRACT", "Awarding Sub Agency": "Department of the Navy", "Mod": "P00012",
    }
    t.update(overrides)
    return t


def _fake_api(transactions, award_meta=None, capture=None):
    """_post stand-in that serves the transaction search and the award-metadata lookup."""
    def post(endpoint, payload, **k):
        if capture is not None:
            capture.setdefault(endpoint, []).append(payload)
        if endpoint == "/search/spending_by_transaction/":
            return {"results": transactions if payload.get("page", 1) == 1 else [],
                    "page_metadata": {"hasNext": False}}
        return {"results": award_meta or []}
    return post


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(fu, "REQUEST_DELAY", 0)
    monkeypatch.setattr(fu, "RETRY_BACKOFF", 0)
    # never hit the award-detail endpoint from tests
    monkeypatch.setattr(fu, "fetch_award_competition", lambda gid: None)


class TestUSAspendingFallback:
    def test_network_error_sets_fallback_note(self, monkeypatch):
        def boom(*a, **k):
            raise fu.USAspendingUnavailable("request failed: connection refused")
        monkeypatch.setattr(fu, "_post", boom)

        contracts, note = pc.load_and_enrich(source="usaspending")
        assert note is not None and "USAspending fetch failed" in note
        assert contracts, "should still fall back to the bundled sample contracts"

    def test_requests_exception_is_wrapped(self, monkeypatch):
        import requests

        def raise_conn(*a, **k):
            raise requests.exceptions.ConnectionError("no route to host")
        monkeypatch.setattr(fu.requests, "post", raise_conn)

        with pytest.raises(fu.USAspendingUnavailable):
            fu._post("/search/spending_by_award/", {})

    def test_zero_results_sets_fallback_note(self, monkeypatch):
        monkeypatch.setattr(fu, "_post", _fake_api([]))
        contracts, note = pc.load_and_enrich(source="usaspending")
        assert note is not None and "0 transactions" in note

    def test_clean_fetch_has_no_fallback_note(self, monkeypatch):
        monkeypatch.setattr(fu, "_post", _fake_api([_txn()]))
        contracts, note = pc.load_and_enrich(source="usaspending")
        assert note is None
        assert len(contracts) == 1
        assert contracts[0].ticker == "GD"

    def test_later_page_failure_keeps_earlier_pages(self, monkeypatch):
        calls = {"n": 0}

        def flaky(endpoint, payload, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"results": [_award(**{"generated_internal_id": f"id{i}"}) for i in range(100)]}
            raise fu.USAspendingUnavailable("timeout")
        monkeypatch.setattr(fu, "_post", flaky)

        awards = fu.fetch_recent_dod_awards()
        assert len(awards) == 100

    def test_defense_gov_scrape_failure_sets_fallback_note(self, monkeypatch):
        def boom(*a, **k):
            raise ConnectionError("403 Forbidden")
        monkeypatch.setattr(pc, "parse_from_dod_html", boom)
        contracts, note = pc.load_and_enrich(source="live")
        assert note is not None and "defense.gov" in note
        assert contracts


class TestFetchWindow:
    def test_legacy_window_default_is_fiscal_year_to_date(self):
        start, end = fu.fetch_window(None)
        assert start.month == 10 and start.day == 1
        assert end == datetime.date.today()
        assert (end - start).days < 366

    def test_days_back_is_rolling_window(self):
        start, end = fu.fetch_window(14)
        assert (end - start).days == 14

    def test_days_reaches_the_api_payload(self, monkeypatch):
        calls = {}
        monkeypatch.setattr(fu, "_post", _fake_api([_txn()], capture=calls))
        fu.load_from_usaspending(days_back=21)
        tp = calls["/search/spending_by_transaction/"][0]["filters"]["time_period"][0]
        start = datetime.date.fromisoformat(tp["start_date"])
        end = datetime.date.fromisoformat(tp["end_date"])
        assert (end - start).days == 21


class TestAwardTypeMapping:
    @pytest.mark.parametrize("raw, expected", [
        ("DEFINITIVE CONTRACT", ContractType.NEW_AWARD),
        ("D", ContractType.NEW_AWARD),
        ("PURCHASE ORDER", ContractType.NEW_AWARD),
        ("DELIVERY ORDER", ContractType.DELIVERY_ORDER),
        ("C", ContractType.DELIVERY_ORDER),
        ("BPA CALL", ContractType.TASK_ORDER),
    ])
    def test_award_type_codes_and_labels(self, raw, expected):
        normalized = fu.usaspending_awards_to_contracts([_award(**{"Contract Award Type": raw})])
        contract = pc.parse_from_json_list(normalized)[0]
        assert contract.contract_type == expected

    def test_definitive_contract_is_not_a_modification(self):
        # Regression: code "D" (definitive contract) used to map to "Modification".
        normalized = fu.usaspending_awards_to_contracts([_award(**{"Contract Award Type": "D"})])
        assert normalized[0]["contract_type"] != "Modification"


class TestTransactionFetch:
    """Default USAspending mode: obligations in the window, not lifetime award totals."""

    def test_default_window_is_trailing_year(self, monkeypatch):
        calls = {}
        monkeypatch.setattr(fu, "_post", _fake_api([_txn()], capture=calls))
        fu.load_from_usaspending()
        tp = calls["/search/spending_by_transaction/"][0]["filters"]["time_period"][0]
        span = datetime.date.fromisoformat(tp["end_date"]) - datetime.date.fromisoformat(tp["start_date"])
        assert span.days == fu.DEFAULT_LOOKBACK_DAYS == 365

    def test_obligations_are_summed_per_award_not_lifetime(self, monkeypatch):
        txns = [_txn(**{"Transaction Amount": 100e6, "Mod": "P00003"}),
                _txn(**{"Transaction Amount": 60e6, "Mod": "P00004", "Action Date": "2026-06-30"}),
                _txn(**{"Award ID": "W2", "generated_internal_id": "CONT_W2", "Transaction Amount": 2e6})]
        meta = [{"Award ID": "N0001", "Award Amount": 35_700e6, "End Date": "2036-06-02",
                 "Contract Award Type": "DEFINITIVE CONTRACT",
                 "PSC": {"description": "COMBAT SHIPS AND LANDING VESSELS"}, "NAICS": {"description": "SHIP BUILDING"}}]
        monkeypatch.setattr(fu, "_post", _fake_api(txns, meta))
        out = fu.load_from_usaspending()
        assert len(out) == 1                                 # W2 below the $5M floor
        c = out[0]
        assert c["contract_value"] == pytest.approx(160.0)   # window obligations, $M
        assert c["lifetime_value_millions"] == pytest.approx(35_700.0)
        assert c["completion_date"] == "2036-06-02"          # valid "End Date" field
        assert c["contract_type"] == "Modification"          # no base award in the window
        assert "PSC: COMBAT SHIPS" in c["description"]
        assert c["award_date"] == "2026-06-30"
        assert fu.LAST_FETCH_META["data_through"] == "2026-06-30"

    def test_base_award_in_window_is_new_award(self, monkeypatch):
        monkeypatch.setattr(fu, "_post", _fake_api([_txn(Mod="0")]))
        assert fu.load_from_usaspending()[0]["contract_type"] == "New Award"

    @pytest.mark.parametrize("code, category", [
        ("J", "Fixed-Price"), ("L", "Fixed-Price"), ("U", "Cost-Plus"), ("V", "Cost-Plus"),
        ("Y", "T&M"), ("Z", "T&M"), ("1", "Other"),
    ])
    def test_pricing_codes(self, code, category):
        # V is cost-plus-incentive-fee (it used to be mislabeled T&M)
        assert fu.pricing_category(code) == category

    def test_competition_enrichment_sets_sole_source(self, monkeypatch):
        from dod_agent.models import Contract
        detail = {"pricing_type": "Cost-Plus", "is_sole_source": True, "is_competitive": False, "offers": "1"}
        monkeypatch.setattr(fu, "fetch_award_competition", lambda gid: detail)
        c = Contract(awardee_name="EB", ticker="GD", contract_value=100.0, usaspending_id="CONT_AWD_X")
        assert fu.enrich_competition([c]) == 1
        assert c.is_sole_source and c.pricing_type == "Cost-Plus"


class TestRecipientObligations:
    def test_totals_sum_subsidiaries_by_ticker(self, monkeypatch):
        rows = [{"name": "ELECTRIC BOAT CORPORATION", "amount": "12900000000"},
                {"name": "BATH IRON WORKS CORPORATION", "amount": "1100000000"},
                {"name": "SOME PRIVATE LLC", "amount": "500000000"}]
        monkeypatch.setattr(fu, "_post", lambda e, p, **k: {"results": rows if p["page"] == 1 else [],
                                                            "page_metadata": {"hasNext": False}})
        totals = fu.obligations_by_ticker(fu.fetch_recipient_obligations(datetime.date(2025, 1, 1),
                                                                         datetime.date(2026, 1, 1)))
        assert totals == {"GD": 14000.0}


class TestRetries:
    def test_transient_connection_error_is_retried(self, monkeypatch):
        import requests
        monkeypatch.setattr(fu, "RETRY_BACKOFF", 0)
        calls = {"n": 0}

        class Ok:
            status_code = 200
            def raise_for_status(self): pass
            def json(self): return {"results": []}

        def flaky(*a, **k):
            calls["n"] += 1
            if calls["n"] < 3:
                raise requests.exceptions.ConnectionError("Remote end closed connection without response")
            return Ok()
        monkeypatch.setattr(fu.requests, "post", flaky)
        assert fu._post("/x/", {}) == {"results": []}
        assert calls["n"] == 3

    def test_retries_exhausted_raises(self, monkeypatch):
        import requests
        monkeypatch.setattr(fu, "RETRY_BACKOFF", 0)

        def down(*a, **k):
            raise requests.exceptions.ConnectionError("down")
        monkeypatch.setattr(fu.requests, "post", down)
        with pytest.raises(fu.USAspendingUnavailable, match="after 3 retries"):
            fu._post("/x/", {})

    def test_503_is_retried_then_succeeds(self, monkeypatch):
        monkeypatch.setattr(fu, "RETRY_BACKOFF", 0)
        responses = iter([503, 200])

        class R:
            def __init__(self, code): self.status_code = code
            def raise_for_status(self): pass
            def json(self): return {"ok": True}
        monkeypatch.setattr(fu.requests, "post", lambda *a, **k: R(next(responses)))
        assert fu._post("/x/", {}) == {"ok": True}


class TestDetailCache:
    def test_award_details_are_cached_between_runs(self, monkeypatch):
        from dod_agent.models import Contract
        calls = []
        detail = {"pricing_type": "Fixed-Price", "is_sole_source": False, "is_competitive": True, "offers": "3"}
        monkeypatch.setattr(fu, "fetch_award_competition", lambda gid: calls.append(gid) or detail)
        mk = lambda: [Contract(awardee_name="X", ticker="GD", contract_value=10.0, usaspending_id="CONT_A")]
        assert fu.enrich_competition(mk()) == 1
        cs = mk()
        assert fu.enrich_competition(cs) == 1
        assert calls == ["CONT_A"]                         # second run served from cache
        assert cs[0].is_competitive and cs[0].competition_known
