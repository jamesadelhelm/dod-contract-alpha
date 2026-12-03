"""Packaging: single-sourced version and a working console entry point."""
import pytest

import main as main_module
from config import BASE_DIR


def _toml():
    return pytest.importorskip("tomllib")  # stdlib on Python 3.11+


def test_version_is_single_sourced_from_main():
    meta = _toml().loads((BASE_DIR / "pyproject.toml").read_text())
    assert "version" not in meta["project"] and "version" in meta["project"]["dynamic"]
    assert meta["tool"]["setuptools"]["dynamic"]["version"] == {"attr": "main.__version__"}


def test_console_script_points_at_cli():
    meta = _toml().loads((BASE_DIR / "pyproject.toml").read_text())
    assert meta["project"]["scripts"]["dod-agent"] == "main:cli"
    assert callable(main_module.cli)


def test_cli_returns_exit_code(capsys):
    assert main_module.cli(["--source", "mock", "--no-live", "--no-report", "--top", "1"]) == 0


def test_sources_parse_with_python_39_grammar():
    # requires-python is >=3.9; keep 3.10+ syntax (match, parenthesized context
    # managers, …) out of the codebase.
    import ast
    files = [*BASE_DIR.glob("*.py"), *(BASE_DIR / "src").glob("*.py"), *(BASE_DIR / "tests").glob("*.py")]
    for path in files:
        ast.parse(path.read_text(), filename=str(path), feature_version=(3, 9))
