from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from ..engine import Engine
    from ..recipe import Recipe


class Readiness(Enum):
    READY = "ready"        # can install now
    PENDING = "pending"    # selected, but needs `make bootstrap` (system packages / build groups) first
    SKIP = "skip"          # not applicable; `reason` says why


@dataclass
class Plan:
    state: Readiness
    reason: str = ""
    packages: list[str] = field(default_factory=list)    # distro packages bootstrap should install
    groups: list[str] = field(default_factory=list)      # bootstrap groups (build -dev libraries)

    @classmethod
    def skip(cls, reason: str) -> "Plan":
        return cls(Readiness.SKIP, reason)

    @property
    def pending_text(self) -> str:
        if self.packages:
            return " ".join(self.packages)
        return f"build groups [{' '.join(self.groups)}] ({self.reason})"


class Provider(ABC):
    name: ClassVar[str]
    managed: ClassVar[bool] = True          # produces an opt/<app>/<version> tree (distro packages do not)
    links_requires: ClassVar[bool] = False  # resolve the recipe's `requires` before installing (we link them)

    def __init__(self, engine: "Engine"):
        self.engine = engine

    @abstractmethod
    def plan(self, recipe: "Recipe") -> Plan: ...

    def install(self, recipe: "Recipe", stage: Path, chosen: dict[str, str]) -> tuple[Path, Path] | None:
        """Fill `stage` (a DESTDIR) so that stage/<opt>/<app>/<version> holds the tree.
        Returns (source checkout, build dir) for hooks when there are any."""
        raise NotImplementedError


REGISTRY: dict[str, type[Provider]] = {}


def register(cls: type[Provider]) -> type[Provider]:
    REGISTRY[cls.name] = cls
    return cls
