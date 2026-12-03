"""
Console output.

Progress messages, warnings and the run's console report go through the
"dod_agent" logger, which the CLI writes to stdout as plain text. `--quiet`
raises the level to WARNING, so only problems and the compact summary show.
"""

import logging
import sys


class _StdoutHandler(logging.StreamHandler):
    """Writes to whatever sys.stdout is at emit time, so redirection and test capture work."""

    def __init__(self) -> None:
        super().__init__(sys.stdout)

    @property
    def stream(self):
        return sys.stdout

    @stream.setter
    def stream(self, _value) -> None:
        pass


def configure_logging(quiet: bool = False) -> None:
    """Send the package's log records to stdout as bare messages; INFO, or WARNING when quiet."""
    logger = logging.getLogger("dod_agent")
    logger.handlers = [h for h in logger.handlers if not isinstance(h, _StdoutHandler)]
    handler = _StdoutHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.WARNING if quiet else logging.INFO)
    logger.propagate = False
