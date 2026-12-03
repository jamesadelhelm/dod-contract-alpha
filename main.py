"""Run from a source checkout: `python3 main.py [options]` (same as `python -m dod_agent`)."""
import sys

from dod_agent.cli import cli

if __name__ == "__main__":
    sys.exit(cli())
