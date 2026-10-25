"""
Live contract-source failure handling and USAspending request shaping.

The report's "DATA SOURCE FALLBACK" banner only works if a failed live fetch
actually reaches load_and_enrich() as a failure. These tests pin that: network
errors, HTTP errors, and empty result sets must all produce a fallback note
(not a silent swap to demo data), and --days must actually change the query.
"""
import datetime

import pytest

from src import fetch_usaspending as fu
from src import parse_contracts as pc
from src.models import ContractType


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


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(fu, "REQUEST_DELAY", 0)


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
        monkeypatch.setattr(fu, "_post", lambda *a, **k: {"results": []})
        contracts, note = pc.load_and_enrich(source="usaspending")
        assert note is not None and "0 awards" in note

    def test_clean_fetch_has_no_fallback_note(self, monkeypatch):
        monkeypatch.setattr(fu, "_post", lambda *a, **k: {"results": [_award()]})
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
    def test_default_is_fiscal_year_to_date(self):
        start, end = fu.fetch_window(None)
        assert start.month == 10 and start.day == 1
        assert end == datetime.date.today()
        assert (end - start).days < 366

    def test_days_back_is_rolling_window(self):
        start, end = fu.fetch_window(14)
        assert (end - start).days == 14

    def test_days_reaches_the_api_payload(self, monkeypatch):
        captured = {}

        def capture(endpoint, payload, **k):
            captured.update(payload)
            return {"results": [_award()]}
        monkeypatch.setattr(fu, "_post", capture)

        fu.load_from_usaspending(days_back=21)
        tp = captured["filters"]["time_period"][0]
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
