#!/usr/bin/env bash
# ============================================================
# DoD Contract Intelligence Agent — setup
# Installs dependencies (into the active virtualenv, if any) and
# prints example commands. Safe to re-run.
# ============================================================

set -e
cd "$(dirname "$0")"

echo ""
echo "=================================================="
echo "  DoD Contract Agent — installing dependencies"
echo "=================================================="

python3 -m pip install -r requirements.txt --upgrade -q

echo ""
echo "  Checking the offline pipeline..."
python3 main.py --source mock --no-live --no-report > /dev/null && echo "  ✅ Offline demo runs."

echo ""
echo "=================================================="
echo "  Ready. Example commands:"
echo "=================================================="
echo ""
echo "  # Live run: USAspending DoD obligations (trailing 12 months) + live yfinance fundamentals"
echo "  python3 main.py"
echo ""
echo "  # Only awards from the last 60 days"
echo "  python3 main.py --days 60"
echo ""
echo "  # Specialist tier only (mid-cap, high DoD concentration), top 10, with JSON + CSV exports"
echo "  python3 main.py --specialist-only --top 10 --json --csv"
echo ""
echo "  # One-page executive summary"
echo "  python3 main.py --brief"
echo ""
echo "  # Same-day awards from the latest war.gov (formerly defense.gov) announcement"
echo "  python3 main.py --source live"
echo ""
echo "  # Fully offline demo (bundled contracts + curated fundamentals)"
echo "  python3 main.py --source mock --no-live"
echo ""
echo "  Reports are saved to reports/report_YYYYMMDD_HHMM.md — see README.md and docs/REPORT_GUIDE.md."
echo ""
