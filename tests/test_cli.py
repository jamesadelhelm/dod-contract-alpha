"""
Command-line interface: argument validation, --tickers, --portfolio PATH, and
the console ranking table.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from dod_agent import cli as main_module

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run(*args):
    return subprocess.run([sys.executable, "main.py", *args], cwd=REPO_ROOT,
                          capture_output=True, text=True, timeout=60)


class TestArgumentValidation:
    @pytest.mark.parametrize("argv", [
        ["--top", "0"],
        ["--days", "-5"],
        ["--min-score", "-1"],
        ["--watch", "--watch-interval", "5"],
        ["--portfolio-size", "0"],
        ["--brief", "--no-report"],
        ["--tickers", " , "],
    ])
    def test_rejects_bad_values(self, argv):
        with pytest.raises(SystemExit) as exc:
            main_module.parse_args(argv)
        assert exc.value.code == 2

    def test_tickers_are_normalized(self):
        assert main_module.parse_args(["--tickers", "gd, hii ,LDOS"]).tickers == ["GD", "HII", "LDOS"]

    def test_optional_path_flags(self):
        args = main_module.parse_args(["--json", "--csv", "out.csv"])
        assert args.json == "" and args.csv == "out.csv"
        assert main_module.parse_args([]).json is None

    def test_version(self, capsys):
        with pytest.raises(SystemExit):
            main_module.parse_args(["--version"])
        assert main_module.__version__ in capsys.readouterr().out

    def test_help_lists_examples(self):
        assert "examples:" in main_module.build_parser().format_help()


class TestTickerFilter:
    def test_only_requested_tickers_are_shown(self):
        r = _run("--source", "mock", "--no-live", "--no-report", "--tickers", "GD,HII,ZZZZ")
        assert r.returncode == 0, r.stderr
        table = r.stdout.split("[4/4] Results", 1)[1]
        rows = [l for l in table.splitlines() if l[:3].strip().isdigit()]
        assert {l.split()[1] for l in rows} == {"GD", "HII"}
        assert "no contracts in this run for ZZZZ" in r.stdout


class TestPortfolio:
    def test_load_strips_comments_and_normalizes(self, tmp_path):
        p = tmp_path / "pf.json"
        p.write_text(json.dumps({"_comment": "x", "gd": {"shares": 1, "cost_basis": 100}}))
        assert set(main_module._load_portfolio(p, explicit=True)) == {"GD"}

    def test_missing_explicit_file_warns(self, tmp_path, capsys):
        assert main_module._load_portfolio(tmp_path / "nope.json", explicit=True) == {}
        assert "not found" in capsys.readouterr().out

    def test_holding_outside_contract_universe_still_gets_a_price(self, tmp_path):
        # BA has curated fundamentals but no contract in the bundled sample data.
        p = tmp_path / "pf.json"
        p.write_text(json.dumps({
            "GD": {"shares": 10, "cost_basis": 250.0, "thesis_verdict": "Potentially Attractive"},
            "BA": {"shares": 5, "cost_basis": 150.0},
        }))
        r = _run("--source", "mock", "--no-live", "--no-report", "--portfolio", str(p))
        assert r.returncode == 0, r.stderr
        review = r.stdout.split("PORTFOLIO REVIEW", 1)[1]
        ba_row = next(l for l in review.splitlines() if l.startswith("BA "))
        assert "$195.00" in ba_row                # current price filled in (mock BA price)
        assert "not in this run" in ba_row        # but not scored


class TestPrefetch:
    def test_live_fetches_run_concurrently_and_keep_order(self, monkeypatch):
        import threading
        import time

        from dod_agent.models import CompanyFundamentals
        active, peak = {"n": 0}, {"n": 0}
        lock = threading.Lock()

        def slow_fetch(ticker, name="", live=False):
            with lock:
                active["n"] += 1
                peak["n"] = max(peak["n"], active["n"])
            time.sleep(0.05)
            with lock:
                active["n"] -= 1
            return CompanyFundamentals(ticker=ticker, company_name=name)

        monkeypatch.setattr(main_module, "get_fundamentals_or_stub", slow_fetch)
        names = {f"T{i}": f"Co {i}" for i in range(8)}
        start = time.time()
        out = main_module._prefetch_fundamentals(names, live=True)
        assert list(out) == list(names)
        assert all(out[t].company_name == names[t] for t in names)
        assert peak["n"] > 1 and time.time() - start < 0.05 * 8

    def test_offline_fetch_is_sequential(self, monkeypatch):
        seen = []
        monkeypatch.setattr(main_module, "get_fundamentals_or_stub",
                            lambda t, n="", live=False: seen.append(t) or object())
        main_module._prefetch_fundamentals({"A": "a", "B": "b"}, live=False)
        assert seen == ["A", "B"]


class TestHistoryCommand:
    def test_prints_history_and_signals(self, capsys):
        main_module._SCORE_HISTORY_PATH.write_text(json.dumps({"GD": [
            {"date": "2026-01-01", "score": 72.0, "verdict": "Potentially Attractive",
             "bear_mos": -0.3, "price": 280.0, "action": "BUY"}]}))
        main_module._SIGNAL_LOG_PATH.write_text(json.dumps({"GD": [
            {"opened": "2026-01-01", "open_price": 280.0, "open_score": 72.0, "action": "BUY",
             "closed": None, "close_price": None, "close_reason": None}]}))
        assert main_module.cli(["--history", "gd"]) == 0
        out = capsys.readouterr().out
        assert "GD — score history (1 live run)" in out
        assert "$280.00" in out and "+0%" in out and "opened 2026-01-01" in out

    def test_unknown_ticker(self, capsys):
        assert main_module.cli(["--history", "ZZZZ"]) == 1
        assert "No saved history" in capsys.readouterr().out


class TestQuiet:
    def test_quiet_output_is_compact(self, capsys, tmp_path):
        main_module.cli(["--source", "mock", "--no-live", "-q", "--output", str(tmp_path / "r.md")])
        out = capsys.readouterr().out
        assert "[1/4]" not in out and "Results" not in out
        assert "companies scored" in out and "HII" in out and "BUY" in out
        assert f"→ {tmp_path / 'r.md'}" in out
        assert len(out.splitlines()) < 15

    def test_quiet_never_hides_a_data_fallback(self, capsys, monkeypatch, tmp_path):
        real = main_module.load_and_enrich

        def fallback(source, days_back=None):
            contracts, _ = real("mock")
            return contracts, "USAspending fetch failed (test)"
        monkeypatch.setattr(main_module, "load_and_enrich", fallback)
        main_module.cli(["--no-live", "-q", "--no-report"])
        assert "DATA SOURCE FALLBACK: USAspending fetch failed (test)" in capsys.readouterr().out


def test_short_days_window_warns_about_publication_delay(capsys):
    main_module.parse_args(["--days", "30"])
    assert "published ~90 days late" in capsys.readouterr().out
    main_module.parse_args(["--days", "365"])
    assert "90 days late" not in capsys.readouterr().out
