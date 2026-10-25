"""
JSON / CSV exports (src/export.py) through the real CLI on offline mock data.
"""
import csv
import json
import subprocess
import sys
from pathlib import Path

from src.export import CSV_COLUMNS

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run(*args):
    r = subprocess.run([sys.executable, "main.py", "--source", "mock", "--no-live", "--no-report", *args],
                       cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r


def test_json_and_csv_agree(tmp_path):
    jp, cp = tmp_path / "s.json", tmp_path / "s.csv"
    _run("--json", str(jp), "--csv", str(cp))
    doc = json.loads(jp.read_text())
    with open(cp) as fh:
        rows = list(csv.DictReader(fh))

    assert list(rows[0].keys()) == CSV_COLUMNS
    assert len(rows) == len(doc["companies"]) > 0
    for row, rec in zip(rows, doc["companies"]):
        assert row["ticker"] == rec["ticker"]
        assert row["action"] == rec["deployment"]["action"] != ""
        assert float(row["final_score"]) == rec["final_score"]


def test_json_records_run_provenance(tmp_path):
    jp = tmp_path / "s.json"
    _run("--json", str(jp))
    run = json.loads(jp.read_text())["run"]
    assert run["fundamentals"] == "mock (offline)"
    assert run["change_tracking"] is False
    assert run["data_source_fallback"] is None


def test_display_filters_do_not_change_position_sizes(tmp_path):
    full, top = tmp_path / "full.json", tmp_path / "top.json"
    _run("--json", str(full))
    _run("--json", str(top), "--top", "3")
    sizes_full = {c["ticker"]: c["deployment"]["position_size_pct"] for c in json.loads(full.read_text())["companies"]}
    top_companies = json.loads(top.read_text())["companies"]
    assert len(top_companies) == 3
    for c in top_companies:
        assert c["deployment"]["position_size_pct"] == sizes_full[c["ticker"]]
