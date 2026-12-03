"""
Material-change alerts must compare this run with the PREVIOUS run.

The pipeline writes the current run to data/last_scores.json near its end.
--watch once loaded "last scores" after the run finished — reading back the run
that had just happened — so every comparison was a run against itself and no
alert could ever fire. Alerts are now computed inside run_pipeline() from the
snapshot it loaded before saving, and --watch reuses them.
"""
from unittest.mock import patch

from dod_agent import cli as main_module


def test_alerts_compare_against_previous_snapshot_before_it_is_overwritten():
    calls = []
    real = main_module._check_material_changes

    def spy(scores, last, fmap):
        calls.append(("check", dict(last)))
        return real(scores, last, fmap)

    def fake_save(scores, fmap, *a):
        calls.append(("save", None))

    # Pretend HII was Potentially Attractive last run and LDOS was too.
    prev = {"LDOS": {"score": 75.0, "verdict": "Potentially Attractive", "bear_mos": 10.0}}
    with patch.object(main_module, "_check_material_changes", side_effect=spy), \
         patch.object(main_module, "_tracking_status", return_value=(True, None)), \
         patch.object(main_module, "_load_last_scores", return_value=prev), \
         patch.object(main_module, "_load_score_history", return_value={}), \
         patch.object(main_module, "_save_last_scores", side_effect=fake_save), \
         patch.object(main_module, "_update_score_history"):
        result = main_module.run_pipeline(main_module.parse_args(["--source", "mock", "--no-live", "--no-report"]))

    assert [c[0] for c in calls] == ["check", "save"]
    assert calls[0][1] == prev
    # LDOS is Watchlist in the mock data → a REDUCE alert against the prior PA+ verdict
    assert any("REDUCE LDOS" in a for a in result.alerts)


def test_watch_loop_uses_pipeline_alerts():
    sent = []
    result = main_module.RunResult([object()], {}, tracking=True, alerts=["🟠 REDUCE X"])
    args = type("Args", (), {"watch_interval": 60, "alert_email": "a@b.c", "smtp_from": None,
                             "smtp_server": "smtp.example.com"})()
    with patch.object(main_module, "run_pipeline", return_value=result), \
         patch.object(main_module, "_send_alert_email", side_effect=lambda a, **k: sent.append(a)), \
         patch("time.sleep", side_effect=KeyboardInterrupt):
        main_module._run_watch_loop(args)
    assert sent == [["  🟠 REDUCE X"]]


def test_untracked_runs_produce_no_alerts():
    result = main_module.run_pipeline(main_module.parse_args(["--source", "mock", "--no-live", "--no-report"]))
    assert result.tracking is False and result.alerts == []


def test_earnings_alert_fires_once_per_event():
    import datetime as dt
    from types import SimpleNamespace as NS

    from dod_agent.models import CompanyFundamentals, Verdict
    soon = (dt.date.today() + dt.timedelta(days=4)).isoformat()
    s = NS(ticker="GD", verdict=Verdict.POTENTIALLY_ATTRACTIVE, final_score=77.0, dcf=NS(bear_mos=14.0))
    fmap = {"GD": CompanyFundamentals(ticker="GD", next_earnings_date=soon)}
    base = {"score": 77.0, "verdict": "Potentially Attractive", "bear_mos": 14.0}

    first = main_module._check_material_changes([s], {"GD": dict(base)}, fmap)
    assert any("EARNINGS GD" in a for a in first)

    repeat = main_module._check_material_changes(
        [s], {"GD": dict(base, next_earnings_date=soon, earnings_alerted=True)}, fmap)
    assert not any("EARNINGS" in a for a in repeat)

    rescheduled = (dt.date.today() + dt.timedelta(days=6)).isoformat()
    fmap["GD"].next_earnings_date = rescheduled
    moved = main_module._check_material_changes(
        [s], {"GD": dict(base, next_earnings_date=soon, earnings_alerted=True)}, fmap)
    assert any("EARNINGS GD" in a for a in moved)
