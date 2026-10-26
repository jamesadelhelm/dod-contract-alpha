"""
Run-to-run tracking integrity (data/last_scores.json + data/score_history.json).

Only live runs may be compared with — or saved into — the history. A mock or
offline run diffed against live history produces bogus SELL/REDUCE signals, and
saving it would poison the next live comparison. Filtered runs (--top etc.)
must persist the full universe, not the filtered subset.
"""
from types import SimpleNamespace
from unittest.mock import patch

import main as main_module
from src.models import Verdict
from src.report import assess_position


def _args(**kw):
    base = dict(source="usaspending", no_live=False)
    base.update(kw)
    return SimpleNamespace(**base)


class TestTrackingStatus:
    def test_live_run_is_tracked(self):
        assert main_module._tracking_status(_args(), live=True, data_source_fallback=None) == (True, None)

    def test_offline_fundamentals_not_tracked(self):
        tracking, why = main_module._tracking_status(_args(no_live=True), live=False, data_source_fallback=None)
        assert not tracking and "--no-live" in why

    def test_mock_contracts_not_tracked(self):
        tracking, why = main_module._tracking_status(_args(source="mock"), live=True, data_source_fallback=None)
        assert not tracking and "--source mock" in why

    def test_fallback_run_not_tracked(self):
        tracking, why = main_module._tracking_status(_args(), live=True, data_source_fallback="fetch failed")
        assert not tracking and "demo contracts" in why


class TestPipelinePersistence:
    def test_mock_run_never_writes_history(self, tmp_path):
        with patch.object(main_module, "_save_last_scores") as save_last, \
             patch.object(main_module, "_update_score_history") as save_hist:
            main_module.main(["--source", "mock", "--no-live", "--no-report"])
        save_last.assert_not_called()
        save_hist.assert_not_called()

    def test_filtered_run_persists_full_universe(self):
        captured = {}

        def fake_save(scores, fmap):
            captured["n"] = len(scores)

        with patch.object(main_module, "_tracking_status", return_value=(True, None)), \
             patch.object(main_module, "_load_last_scores", return_value={}), \
             patch.object(main_module, "_load_score_history", return_value={}), \
             patch.object(main_module, "_save_last_scores", side_effect=fake_save), \
             patch.object(main_module, "_update_score_history"):
            result = main_module.run_pipeline(main_module.parse_args(
                ["--source", "mock", "--no-live", "--no-report", "--top", "3"]))
        assert len(result.scores) == 3
        assert captured["n"] > 3, "history must store the unfiltered universe"


def _score(verdict, final=70.0, bear=5.0):
    return SimpleNamespace(verdict=verdict, final_score=final, dcf=SimpleNamespace(bear_mos=bear))


class TestAssessPosition:
    POS = {"thesis_verdict": "Potentially Attractive", "thesis_score": 72.0, "thesis_bear_mos": 8.0}

    def test_intact(self):
        status, alert = assess_position(self.POS, _score(Verdict.POTENTIALLY_ATTRACTIVE, 71.5, 6.0))
        assert status.startswith("✅") and alert is None

    def test_collapse_to_ignore_is_sell(self):
        status, alert = assess_position(self.POS, _score(Verdict.IGNORE, 40.0, -50.0))
        assert "SELL" in status and alert

    def test_downgrade_is_reduce(self):
        status, _ = assess_position(self.POS, _score(Verdict.WATCHLIST, 62.0, 2.0))
        assert "REDUCE" in status

    def test_bear_flip_is_review(self):
        status, _ = assess_position(self.POS, _score(Verdict.POTENTIALLY_ATTRACTIVE, 71.0, -4.0))
        assert "REVIEW" in status

    def test_score_decay_is_watch(self):
        status, _ = assess_position(self.POS, _score(Verdict.POTENTIALLY_ATTRACTIVE, 68.5, 3.0))
        assert "WATCH" in status

    def test_missing_from_run(self):
        status, alert = assess_position(self.POS, None)
        assert "not in this run" in status and alert is None


def test_daily_announcement_source_not_tracked():
    tracking, why = main_module._tracking_status(_args(source="live"), live=True, data_source_fallback=None)
    assert not tracking and "--source live" in why
