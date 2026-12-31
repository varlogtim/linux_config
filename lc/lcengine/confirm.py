"""The one "ask before changing the machine" helper, shared by bootstrap, login-tty and the plan step.

YES=1 skips the question. Anything but y/yes cancels, and so does end-of-input: with stdin not a terminal
(cron, a pipe with nothing in it) the answer is "no" unless YES=1.
"""
from __future__ import annotations

from .log import LcError


def confirm(yes: bool, question: str = "Proceed? [y/N] ", what: str = "cancelled") -> None:
    """Return if the user agreed (or YES=1); raise LcError otherwise."""
    if yes:
        return
    try:
        answer = input(question)
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        raise LcError(f"{what} (YES=1 skips the question)")
