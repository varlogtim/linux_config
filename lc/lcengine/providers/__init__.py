"""Providers: the ways a dep can be made available. One class each; `register` adds it to the registry.

Built in: distro, binary, source, local. Extra providers (a future `mise` one, a self-hosted apt/pacman repo)
are plain Python files in <repo>/plugins/ that define a Provider subclass decorated with @register; recipes
and layers then list the new name in `providers = [...]`. See plugins/README.md.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from .base import REGISTRY, Plan, Provider, Readiness, register
from . import binary, distro, local, source  # noqa: F401  (registers the built-ins)

__all__ = ["REGISTRY", "Plan", "Provider", "Readiness", "register", "load_plugins"]


def load_plugins(directory: Path) -> None:
    for path in sorted(directory.glob("*.py")):
        spec = importlib.util.spec_from_file_location(f"lc_plugin_{path.stem}", path)
        assert spec and spec.loader
        spec.loader.exec_module(importlib.util.module_from_spec(spec))
