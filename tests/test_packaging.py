"""Packaging: single-sourced version and a working console entry point."""
import pytest

import main as main_module

tomllib = pytest.importorskip("tomllib")  # stdlib on Python 3.11+
from config import BASE_DIR


def test_version_is_single_sourced_from_main():
    meta = tomllib.loads((BASE_DIR / "pyproject.toml").read_text())
    assert "version" not in meta["project"] and "version" in meta["project"]["dynamic"]
    assert meta["tool"]["setuptools"]["dynamic"]["version"] == {"attr": "main.__version__"}


def test_console_script_points_at_cli():
    meta = tomllib.loads((BASE_DIR / "pyproject.toml").read_text())
    assert meta["project"]["scripts"]["dod-agent"] == "main:cli"
    assert callable(main_module.cli)


def test_cli_returns_exit_code(capsys):
    assert main_module.cli(["--source", "mock", "--no-live", "--no-report", "--top", "1"]) == 0
