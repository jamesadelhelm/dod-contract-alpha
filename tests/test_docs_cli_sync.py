"""
Every command-line flag must be documented in the usage guide (docs/USAGE.md),
and no doc may mention a flag that doesn't exist. setup_live.sh once shipped example
commands using a `--live` flag that never existed; this keeps the docs honest.
"""
import re

from dod_agent import cli as main_module
from dod_agent.config import BASE_DIR

USAGE = (BASE_DIR / "docs" / "USAGE.md").read_text()
DOCS = {p.relative_to(BASE_DIR): p.read_text()
        for p in [BASE_DIR / "README.md", *(BASE_DIR / "docs").glob("*.md")]}


def _parser_flags():
    flags = set()
    for action in main_module.build_parser()._actions:
        flags.update(o for o in action.option_strings if o.startswith("--"))
    return flags - {"--help"}


def test_every_flag_is_documented():
    missing = sorted(f for f in _parser_flags() if f"`{f}" not in USAGE)
    assert not missing, f"flags missing from docs/USAGE.md: {missing}"


def test_docs_mention_no_phantom_flags():
    for path, text in DOCS.items():
        phantom = sorted(set(re.findall(r"`(--[a-z][a-z-]*)", text)) - _parser_flags())
        assert not phantom, f"{path} documents flags that don't exist: {phantom}"


def test_setup_script_uses_real_flags():
    script = (BASE_DIR / "setup_live.sh").read_text()
    used = set(re.findall(r"main\.py[^\n]*?((?:--[a-z-]+[^\n]*)?)$", script, flags=re.M))
    flags = set(re.findall(r"(--[a-z][a-z-]*)", " ".join(used)))
    phantom = sorted(flags - _parser_flags())
    assert not phantom, f"setup_live.sh uses flags that don't exist: {phantom}"
