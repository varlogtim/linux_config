"""Reading the TOML data files (stdlib tomllib) and merging override layers."""
from __future__ import annotations

import copy
import tomllib
from pathlib import Path
from typing import Any

from .log import LcError

Table = dict[str, Any]


def load(path: Path, *, required: bool = True) -> Table:
    if not path.exists():
        if required:
            raise LcError(f"missing file {path}")
        return {}
    try:
        with path.open("rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise LcError(f"{path}: {e}") from None


def merge(base: Table, over: Table) -> Table:
    """Deep-merge `over` into a copy of `base`. Tables merge; lists and scalars replace."""
    out = copy.deepcopy(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def check_keys(table: Table, allowed: set[str], where: str) -> None:
    unknown = sorted(set(table) - allowed)
    if unknown:
        raise LcError(f"{where}: unknown key(s) {', '.join(unknown)} (allowed: {', '.join(sorted(allowed))})")
