"""
JSON / CSV exports (dod_agent/export.py) through the real CLI on offline mock data.
"""
import csv
import json
import subprocess
import sys
from pathlib import Path

from dod_agent.export import CSV_COLUMNS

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
    for row, rec in zip(rows, doc["companies"], strict=True):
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


def test_compare_detects_config_change(tmp_path):
    from dod_agent.export import compare_exports, load_export
    before, after = tmp_path / "before.json", tmp_path / "after.json"
    _run("--json", str(before))
    # Simulate a config edit: raise the PA+ threshold so fewer names qualify.
    code = (
        "import sys; from dod_agent import config; config.VERDICT_THRESHOLDS['potentially_attractive'] = 75; "
        "from dod_agent import cli as main; sys.argv = ['main.py', '--source', 'mock', '--no-live', '--no-report', '--json', sys.argv[1]]; "
        "main.run_pipeline(main.parse_args(sys.argv[1:]))"
    )
    r = subprocess.run([sys.executable, "-c", code, str(after)], cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    diff = compare_exports(load_export(str(before)), load_export(str(after)))
    gd = next(l for l in diff.splitlines() if l.startswith("GD "))
    assert "verdict Potentially Attractive → Watchlist" in gd
    assert "Deployed: 12.0% →" in diff


def test_compare_flags_filter_differences(tmp_path):
    from dod_agent.export import compare_exports, load_export
    full, top = tmp_path / "full.json", tmp_path / "top.json"
    _run("--json", str(full))
    _run("--json", str(top), "--top", "3")
    diff = compare_exports(load_export(str(full)), load_export(str(top)))
    assert "Gone:" in diff and "different display filters" in diff


def test_compare_cli_rejects_old_format(tmp_path):
    bad = tmp_path / "old.json"
    bad.write_text("[]")
    r = subprocess.run([sys.executable, "main.py", "--compare", str(bad), str(bad)],
                       cwd=REPO_ROOT, capture_output=True, text=True, timeout=30)
    assert r.returncode == 2 and "not a schema-v2" in r.stdout
