"""
Report navigation and structure: table of contents, heading order, and
collapsible long tables. Runs the real mock pipeline end to end.
"""
import re
import subprocess
import sys
from pathlib import Path

import pytest

from dod_agent.report.formatting import _insert_toc, _slug

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    out = tmp_path_factory.mktemp("report") / "r.md"
    result = subprocess.run(
        [sys.executable, "main.py", "--source", "mock", "--no-live", "--output", str(out)],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return out.read_text()


def _all_anchors(markdown: str) -> set:
    seen, anchors = {}, set()
    for line in markdown.splitlines():
        m = re.match(r"^(#{1,6}) (.*)$", line)
        if m:
            anchors.add(_slug(m.group(2), seen))
    return anchors


class TestTableOfContents:
    def test_contents_section_present_near_top(self, report):
        assert report.index("## Contents") < report.index("## Executive Summary")

    def test_every_toc_link_resolves_to_a_heading(self, report):
        toc = report.split("## Contents", 1)[1].split("\n---", 1)[0]
        links = re.findall(r"\]\(#([^)]+)\)", toc)
        assert len(links) > 10
        anchors = _all_anchors(report)
        missing = [l for l in links if l not in anchors]
        assert not missing, f"TOC links with no matching heading: {missing}"

    def test_deep_dive_jump_list(self, report):
        toc = report.split("## Contents", 1)[1].split("\n---", 1)[0]
        assert "[HII](#" in toc and "[GD](#" in toc

    def test_slug_matches_github_rules(self):
        seen = {}
        assert _slug("1. Action Summary", seen) == "1-action-summary"
        assert _slug("🟡 HII — Huntington Ingalls Industries", seen) == "-hii--huntington-ingalls-industries"
        assert _slug("Score Breakdown", seen) == "score-breakdown"
        assert _slug("Score Breakdown", seen) == "score-breakdown-1"

    def test_no_sections_is_noop(self):
        assert _insert_toc(["just text"]) == ["just text"]


class TestSectionOrder:
    def test_section_11_header_precedes_its_tables(self, report):
        assert report.index("## 11. Data Quality") < report.index("### Data Completeness by Company")

    def test_numbered_sections_in_order(self, report):
        positions = [report.index(f"## {n}. ") for n in range(1, 12)]
        assert positions == sorted(positions)

    def test_peer_sections_have_distinct_titles(self, report):
        # 1d keeps "Sector Peer Comparison"; Section 10 is the peer-median view
        assert report.count("Sector Peer Comparison") == 1
        assert "## 10. Sector Valuation vs. Peer Median" in report


class TestCollapsibleTables:
    def test_short_tables_are_not_collapsed(self, report):
        # 21 mock contracts < 25-row threshold
        assert "<details>" not in report.split("## 9. Contract Awards", 1)[1].split("## 10.", 1)[0]

    def test_long_tables_collapse(self):
        from dod_agent.report.formatting import _close_collapsible, _open_collapsible
        assert _open_collapsible(1000, "contract awards")[0].startswith("<details><summary>Show all 1000")
        assert _close_collapsible(1000)[-1] == "</details>"
        assert _open_collapsible(5, "x") == [] and _close_collapsible(5) == []


class TestDeepDiveScope:
    def _run(self, tmp_path, mode):
        out = tmp_path / f"{mode}.md"
        r = subprocess.run([sys.executable, "main.py", "--source", "mock", "--no-live",
                            "--deep-dives", mode, "--output", str(out)],
                           cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        return out.read_text()

    def test_actionable_omits_low_conviction_and_ignore(self, tmp_path):
        report = self._run(tmp_path, "actionable")
        dives = report.split("## 7. Company Deep Dives", 1)[1].split("## 8.", 1)[0]
        assert "### 🟡 HII" in dives and "### 🔵 CACI" in dives
        assert "### 🔴 RKLB" not in dives
        assert "Deep dives omitted" in dives and "RKLB" in dives

    def test_none_keeps_toc_valid(self, tmp_path):
        report = self._run(tmp_path, "none")
        toc = report.split("## Contents", 1)[1].split("\n---", 1)[0]
        anchors = _all_anchors(report)
        assert all(l in anchors for l in re.findall(r"\]\(#([^)]+)\)", toc))


def test_fmt_usd_keeps_cents_for_small_values():
    from dod_agent.report import fmt_usd
    assert fmt_usd(0.84) == "$0.84" and fmt_usd(7.249) == "$7.25"
    assert fmt_usd(349.4) == "$349" and fmt_usd(1234.5) == "$1,234" and fmt_usd(None) == "—"


def test_sole_source_rate_uses_only_checked_awards():
    from dod_agent.models import CompanyFundamentals, Contract, Sector
    from dod_agent.report import ReportInputs, generate_report
    from dod_agent.scoring import score_company
    cs = [Contract(awardee_name="X", ticker="X", contract_value=100.0, is_sole_source=True, competition_known=True),
          Contract(awardee_name="X", ticker="X", contract_value=90.0, is_sole_source=False, competition_known=True),
          Contract(awardee_name="X", ticker="X", contract_value=10.0),   # never looked up
          Contract(awardee_name="X", ticker="X", contract_value=5.0)]
    f = CompanyFundamentals(ticker="X")
    s = score_company("X", "X", cs, f=f, sector=Sector.AEROSPACE)
    out = generate_report(ReportInputs([s], [], cs, run_date="x", live=True, fundamentals_map={"X": f}))
    assert "**50% sole-source** (1/2 checked of 4)" in out


def test_transaction_descriptions_are_not_repeated(monkeypatch):
    from dod_agent import fetch_usaspending as fu
    aw = {"k": {"award_id": "A1", "generated_id": "k", "recipient": "X", "obligated": 50e6, "actions": 1,
                "latest_action": "2026-01-01", "largest": 50e6, "description": "FY26 PRODUCTION BUY",
                "award_type": "DELIVERY ORDER", "sub_agency": "Department of the Army", "new_in_window": False}}
    meta = {"A1": {"Description": "fy26 production buy", "PSC": {"description": "GUIDED MISSILES"}}}
    c = fu.transactions_to_contracts(aw, meta, 5.0)[0]
    assert c["description"] == "FY26 PRODUCTION BUY | PSC: GUIDED MISSILES"
    assert c["agency"] == c["branch"] == "Department of the Army"


def _table_errors(markdown: str):
    lines, errors, cols = markdown.split("\n"), [], None
    for i, line in enumerate(lines):
        if line.startswith("|") and i + 1 < len(lines) and lines[i + 1].startswith("|--"):
            cols = line.count("|")
        elif line.startswith("|") and not line.startswith("|--") and cols is not None:
            if line.count("|") != cols:
                errors.append((i + 1, line[:100]))
        elif not line.startswith("|"):
            cols = None
    return errors


def test_every_table_row_has_header_column_count(report):
    # Regression: checklist details contained " | " and split cells on live data.
    assert _table_errors(report) == []


def test_formatting_helpers_signs():
    from dod_agent.report import fmt_pct, fmt_usd
    assert fmt_usd(-2.58) == "-$2.58" and fmt_usd(-178.2) == "-$178"
    assert fmt_pct(-0.4) == "+0%" and fmt_pct(-17.2) == "-17%" and fmt_pct(None) == "—"
