"""
--brief one-pager: provenance line, shared executive summary, actionable-only
table, consistent actions/sizes, and readable risk lines.
"""
import subprocess
import sys
from pathlib import Path

import pytest

from dod_agent.report.formatting import _shorten

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def brief(tmp_path_factory):
    out = tmp_path_factory.mktemp("brief") / "b.md"
    r = subprocess.run([sys.executable, "main.py", "--source", "mock", "--no-live", "--brief",
                        "--output", str(out)], cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return out.read_text()


def test_states_data_provenance(brief):
    first_lines = "\n".join(brief.splitlines()[:3])
    assert "offline mock data" in first_lines and "contracts" in first_lines


def test_includes_situation_summary(brief):
    assert "## Situation" in brief and "Deployable:" in brief


def test_table_shows_only_actionable_verdicts(brief):
    table = brief.split("## Actionable Names", 1)[1].split("\n\n", 2)[1]
    assert "Ignore" not in table and "Low Conviction" not in table
    assert "Not shown — Low Conviction / Ignore" in brief


def test_wait_tier_names_have_no_size(brief):
    lmt_row = next(l for l in brief.splitlines() if l.startswith("| LMT |"))
    assert "Wait for entry" in lmt_row and "%)" not in lmt_row.split("|")[-2]


def test_omits_full_report_sections(brief):
    assert "## 2. Valuation Snapshot" not in brief and "## 9. Contract Awards" not in brief


def test_shorten_cuts_at_word_boundary():
    out = _shorten("alpha beta gamma delta epsilon", limit=14)
    assert out == "alpha beta…"
    assert _shorten("short", 50) == "short"
