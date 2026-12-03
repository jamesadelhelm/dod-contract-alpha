"""
Keeps docs/USAGE.md's stated data/ticker_map.yaml entry counts in sync with the
actual file. This drifted once already (README said "210-entry ... 161
public tickers, 49 private suppressions" while the file had grown to 228
entries / 179 public / 49 private) after later commits added entries without
updating the docs. This test doesn't prevent the count from changing — it
just makes sure docs/USAGE.md is updated in the same PR that changes the map.
"""
import yaml

from dod_agent.config import BASE_DIR, TICKER_MAP_PATH

USAGE_PATH = BASE_DIR / "docs" / "USAGE.md"


def _counts():
    d = yaml.safe_load(TICKER_MAP_PATH.read_text())
    total = len(d)
    public = sum(1 for v in d.values() if isinstance(v, dict) and v.get("ticker") not in (None, "null"))
    private = total - public
    return total, public, private


def test_usage_guide_matches_ticker_map_entry_counts():
    total, public, private = _counts()
    usage = USAGE_PATH.read_text()

    assert f"{total}-entry curated subsidiary map" in usage, (
        f"Usage guide's How it works table says a different entry count than the actual "
        f"{total}-entry data/ticker_map.yaml — update docs/USAGE.md when the map changes."
    )
    assert f"{total}-entry `data/ticker_map.yaml`: {public} public tickers, {private} explicit private suppressions" in usage, (
        f"Usage guide's Ticker Resolution section doesn't match the actual counts "
        f"(total={total}, public={public}, private={private})."
    )
