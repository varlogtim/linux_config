"""Terminal output. Everything goes to stderr except command results meant for pipes (version, plan, doctor)."""
from __future__ import annotations

import os
import sys

_COLOR = sys.stderr.isatty() and not os.environ.get("NO_COLOR")


def _paint(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _COLOR else text


class LcError(Exception):
    """A failure the user should read. The CLI prints it as FAIL and exits 1."""


def say(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def ok(msg: str) -> None:
    say(f"{_paint('32', ' ok ')} {msg}")


def warn(msg: str) -> None:
    say(f"{_paint('33', 'WARN')} {msg}")


def fail_line(msg: str) -> None:
    say(f"{_paint('31', 'FAIL')} {msg}")
