"""
Shared test configuration.

Every test runs with the CLI's persisted-state paths (run snapshot, score
history, signal log, portfolio) redirected to a temp directory, so no test can
read or overwrite the user's real data/ files — even ones that force change
tracking on.
"""
import pytest


@pytest.fixture(autouse=True)
def _console_logging():
    """Tests see console output exactly as the CLI prints it (logger → stdout)."""
    from dod_agent.console import configure_logging
    configure_logging()


@pytest.fixture(autouse=True)
def _isolate_persisted_state(tmp_path, monkeypatch):
    from dod_agent import cli as main_module
    for attr, name in (("_LAST_SCORES_PATH", "last_scores.json"),
                       ("_SCORE_HISTORY_PATH", "score_history.json"),
                       ("_SIGNAL_LOG_PATH", "signal_log.json"),
                       ("_PORTFOLIO_PATH", "portfolio.json")):
        monkeypatch.setattr(main_module, attr, tmp_path / name)
    import dod_agent.fetch_usaspending as fu
    monkeypatch.setattr(fu, "_detail_cache_path", lambda: tmp_path / "award_detail_cache.json")
