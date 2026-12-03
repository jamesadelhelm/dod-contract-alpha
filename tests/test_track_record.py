"""Signal log (open/close on allocation) and the Signal Track Record section."""
from datetime import date
from types import SimpleNamespace

from dod_agent.models import CompanyFundamentals, Verdict
from dod_agent.track_record import track_record_lines, update_signal_log


def _s(ticker, size, action="BUY", score=72.0, verdict=Verdict.POTENTIALLY_ATTRACTIVE):
    return SimpleNamespace(ticker=ticker, position_size_pct=size, action=action, final_score=score, verdict=verdict)


def _f(price):
    return CompanyFundamentals(ticker="X", current_price=price)


def test_signal_opens_on_first_allocation_and_stays_single():
    log = update_signal_log({}, [_s("GD", 6.0)], {"GD": _f(100.0)}, "2026-01-01")
    log = update_signal_log(log, [_s("GD", 6.0)], {"GD": _f(110.0)}, "2026-01-02")
    assert len(log["GD"]) == 1
    assert log["GD"][0]["open_price"] == 100.0 and log["GD"][0]["closed"] is None


def test_signal_closes_when_allocation_drops_to_zero():
    log = update_signal_log({}, [_s("GD", 6.0)], {"GD": _f(100.0)}, "2026-01-01")
    log = update_signal_log(log, [_s("GD", 0.0, action="Wait for entry")], {"GD": _f(125.0)}, "2026-03-01")
    e = log["GD"][0]
    assert e["closed"] == "2026-03-01" and e["close_price"] == 125.0 and "Wait for entry" in e["close_reason"]


def test_reopens_as_new_signal():
    log = update_signal_log({}, [_s("GD", 6.0)], {"GD": _f(100.0)}, "2026-01-01")
    log = update_signal_log(log, [_s("GD", 0.0)], {"GD": _f(120.0)}, "2026-02-01")
    log = update_signal_log(log, [_s("GD", 3.0)], {"GD": _f(90.0)}, "2026-03-01")
    assert len(log["GD"]) == 2 and log["GD"][1]["open_price"] == 90.0


def test_unallocated_names_never_logged():
    assert update_signal_log({}, [_s("BA", 0.0, action="Pass")], {"BA": _f(200.0)}, "2026-01-01") == {}


def test_missing_from_run_keeps_signal_open():
    log = update_signal_log({}, [_s("GD", 6.0)], {"GD": _f(100.0)}, "2026-01-01")
    log = update_signal_log(log, [], {}, "2026-02-01")
    assert log["GD"][0]["closed"] is None


def test_track_record_section_returns_and_summary():
    log = {
        "GD": [{"opened": "2026-01-01", "open_price": 100.0, "open_score": 72, "action": "BUY",
                "closed": "2026-03-01", "close_price": 120.0, "close_reason": "Pass"}],
        "HII": [{"opened": "2026-02-01", "open_price": 200.0, "open_score": 76, "action": "BUY",
                 "closed": None, "close_price": None, "close_reason": None}],
    }
    lines = track_record_lines(log, {"HII": _f(180.0)}, today=date(2026, 4, 1))
    text = "\n".join(lines)
    assert "Closed signals (realized):** 1 · mean +20.0%" in text
    assert "Open signals (marked to today's price):** 1 · mean -10.0%" in text
    assert "| GD | 2026-01-01 | $100.00 | BUY | closed 2026-03-01 @ $120.00 | 59 | +20.0% |" in text


def test_no_log_no_section():
    assert track_record_lines({}, {}) == []
