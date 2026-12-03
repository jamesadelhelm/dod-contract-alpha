"""
Keeps docs/USAGE.md's stated data/mock_fundamentals.json entry count in sync
with the actual file. The pipeline diagram said "44-entry" / "44 defense
and adjacent companies" while the Customization section correctly said
"46-entry" a few hundred lines later — the file itself has 46 entries, so
the pipeline diagram had drifted out of sync with a later, correct update
elsewhere in the same document.
"""
import json

from dod_agent.config import BASE_DIR, MOCK_FUNDAMENTALS_PATH

USAGE_PATH = BASE_DIR / "docs" / "USAGE.md"


def test_usage_guide_matches_mock_fundamentals_entry_count():
    count = len(json.loads(MOCK_FUNDAMENTALS_PATH.read_text()))
    usage = USAGE_PATH.read_text()

    assert f"{count}-entry database" in usage, (
        f"Usage guide's How it works table's overlay entry count doesn't match the actual "
        f"{count}-entry data/mock_fundamentals.json — update docs/USAGE.md when entries are added/removed."
    )
    assert f"{count}-entry curated database" in usage, (
        f"Usage guide's Customization section overlay entry count doesn't match the actual "
        f"{count}-entry data/mock_fundamentals.json."
    )
