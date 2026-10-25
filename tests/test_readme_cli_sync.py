"""
Every command-line flag must be documented in README.md, and the README must
not document flags that don't exist. setup_live.sh once shipped example
commands using a `--live` flag that never existed; this keeps the docs honest.
"""
import re

from config import BASE_DIR
import main as main_module

README = (BASE_DIR / "README.md").read_text()


def _parser_flags():
    flags = set()
    for action in main_module.build_parser()._actions:
        flags.update(o for o in action.option_strings if o.startswith("--"))
    return flags - {"--help"}


def test_every_flag_is_documented():
    missing = sorted(f for f in _parser_flags() if f"`{f}" not in README)
    assert not missing, f"flags missing from README.md: {missing}"


def test_readme_documents_no_phantom_flags():
    documented = set(re.findall(r"`(--[a-z][a-z-]*)", README))
    phantom = sorted(documented - _parser_flags())
    assert not phantom, f"README.md documents flags that don't exist: {phantom}"


def test_setup_script_uses_real_flags():
    script = (BASE_DIR / "setup_live.sh").read_text()
    used = set(re.findall(r"main\.py[^\n]*?((?:--[a-z-]+[^\n]*)?)$", script, flags=re.M))
    flags = set(re.findall(r"(--[a-z][a-z-]*)", " ".join(used)))
    phantom = sorted(flags - _parser_flags())
    assert not phantom, f"setup_live.sh uses flags that don't exist: {phantom}"
