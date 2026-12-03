"""
EDGAR company-index fallback when the SEC can't be reached.

Regression: a stale cached index + failed refresh raised on every lookup, so a
live run with ~340 unmatched awardees retried the 30-second download ~340 times
and ignored the perfectly usable cached copy.
"""
import json

from dod_agent import edgar_company_lookup as ecl


def _boom(*a, **k):
    raise ConnectionError("network unavailable")


def test_failed_refresh_uses_stale_cache_and_downloads_once(tmp_path, monkeypatch):
    idx = tmp_path / "index.json"
    idx.write_text(json.dumps([{"ticker": "KTOS", "title": "Kratos Defense & Security Solutions",
                                "norm": "kratos defense security solutions", "compact": "kratos defense security solutions"}]))
    calls = {"n": 0}

    def counting_boom(*a, **k):
        calls["n"] += 1
        raise ConnectionError("network unavailable")

    monkeypatch.setattr(ecl, "INDEX_PATH", idx)
    monkeypatch.setattr(ecl, "RESOLVE_CACHE_PATH", tmp_path / "resolved.json")
    monkeypatch.setattr(ecl, "_is_stale", lambda p: True)
    monkeypatch.setattr(ecl.requests, "get", counting_boom)
    monkeypatch.setattr(ecl, "_INDEX", None)

    for name in ("Alpha Widgets Inc", "Beta Fabrication LLC", "Gamma Systems Group"):
        ecl.lookup_ticker_from_edgar(name)
    assert calls["n"] == 1
    assert ecl._get_index(), "stale cached index should be used"


def test_no_index_does_not_cache_misses(tmp_path, monkeypatch):
    monkeypatch.setattr(ecl, "INDEX_PATH", tmp_path / "missing.json")
    monkeypatch.setattr(ecl, "RESOLVE_CACHE_PATH", tmp_path / "resolved.json")
    monkeypatch.setattr(ecl.requests, "get", _boom)
    monkeypatch.setattr(ecl, "_INDEX", None)

    assert ecl.lookup_ticker_from_edgar("Delta Aerospace Corp") == (None, None, 0.0)
    cache = json.loads((tmp_path / "resolved.json").read_text()) if (tmp_path / "resolved.json").exists() else {}
    assert "delta aerospace corp" not in cache
