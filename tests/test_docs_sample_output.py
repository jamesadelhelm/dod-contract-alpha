"""
The usage guide's "Terminal ranking (offline demo)" sample must match what the
offline demo actually prints, so the example a new user reads isn't stale.
"""
import re
import subprocess
import sys

from dod_agent.config import BASE_DIR


def test_usage_guide_sample_rows_match_offline_demo():
    usage = (BASE_DIR / "docs" / "USAGE.md").read_text()
    sample = usage.split("### Terminal ranking (offline demo)", 1)[1].split("```", 2)[1]
    sample_rows = [l for l in sample.splitlines() if re.match(r"^\d+\s+[A-Z]", l)]
    assert len(sample_rows) >= 5

    out = subprocess.run([sys.executable, "main.py", "--source", "mock", "--no-live", "--no-report"],
                         cwd=BASE_DIR, capture_output=True, text=True, timeout=60).stdout
    actual = {l.split()[1]: " ".join(l.split()) for l in out.splitlines() if re.match(r"^\d+\s+[A-Z]", l)}
    for row in sample_rows:
        ticker = row.split()[1]
        assert " ".join(row.split()) == actual.get(ticker), (
            f"Usage-guide sample row for {ticker} is stale — re-copy it from "
            "`python3 main.py --source mock --no-live --no-report`"
        )
