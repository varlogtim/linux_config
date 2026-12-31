"""Version strings and constraints.

`Version` orders like `sort -V` (1.10 > 1.9) and ignores trailing zeros (1.2 == 1.2.0).
`Constraint` is a comma-separated list such as ">=0.20,<0.21".
`Requirement` is a name plus a constraint: "wlroots>=0.20,<0.21".
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import total_ordering

_FIRST_VERSION = re.compile(r"\d+(?:\.\d+)+")
_CHUNK = re.compile(r"\d+|[A-Za-z]+")
_OPS = (">=", "<=", "==", ">", "<", "=")


def normalize(raw: str) -> str:
    """Strip packaging noise: epoch ("1:"), a leading "v", and -rev / +dfsg / ~pre suffixes.

    >>> normalize("1:2.4.120-1ubuntu1")
    '2.4.120'
    """
    v = raw.strip()
    epoch, sep, rest = v.partition(":")
    if sep and epoch.isdigit():
        v = rest
    v = v.removeprefix("v").removeprefix("V")
    return re.split(r"[-+~]", v, maxsplit=1)[0]


def extract(output: str, regex: str | None = None) -> str | None:
    """Pull a version out of a tool's --version output (first x.y[.z], or group 1 of `regex`)."""
    if regex:
        m = re.search(regex, output, re.MULTILINE)
        return m.group(1) if m else None
    m = _FIRST_VERSION.search(output)
    return m.group(0) if m else None


@total_ordering
@dataclass(frozen=True)
class Version:
    text: str

    @classmethod
    def parse(cls, raw: str) -> "Version":
        return cls(normalize(raw))

    @property
    def key(self) -> tuple[tuple[int, int | str], ...]:
        parts: list[tuple[int, int | str]] = []
        for piece in self.text.split("."):
            for chunk in _CHUNK.findall(piece) or ["0"]:
                parts.append((1, int(chunk)) if chunk.isdigit() else (0, chunk))
        while parts and parts[-1] == (1, 0):          # 1.2.0 == 1.2
            parts.pop()
        return tuple(parts)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self.key < other.key

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Version) and self.key == other.key

    def __hash__(self) -> int:
        return hash(self.key)

    @property
    def major_minor(self) -> str:
        return ".".join(self.text.split(".")[:2])

    def __str__(self) -> str:
        return self.text


@dataclass(frozen=True)
class Clause:
    op: str
    version: Version

    def allows(self, v: Version) -> bool:
        match self.op:
            case ">=": return v >= self.version
            case ">": return v > self.version
            case "<=": return v <= self.version
            case "<": return v < self.version
            case _: return v == self.version

    def __str__(self) -> str:
        return f"{self.op}{self.version}"


@dataclass(frozen=True)
class Constraint:
    clauses: tuple[Clause, ...] = ()

    @classmethod
    def parse(cls, spec: str) -> "Constraint":
        clauses = []
        for raw in filter(None, (p.strip() for p in spec.split(","))):
            op = next((o for o in _OPS if raw.startswith(o)), "=")
            version = raw[len(op):].strip() if raw.startswith(op) else raw
            if not version or not version[0].isdigit():
                raise ValueError(f"bad version constraint {spec!r}")
            clauses.append(Clause("=" if op == "==" else op, Version.parse(version)))
        return cls(tuple(clauses))

    @classmethod
    def at_least(cls, minimum: str | None) -> "Constraint":
        return cls.parse(f">={minimum}") if minimum else cls()

    def allows(self, v: Version | str) -> bool:
        v = v if isinstance(v, Version) else Version.parse(v)
        return all(c.allows(v) for c in self.clauses)

    @property
    def lower_bound(self) -> str | None:
        """The x of the first '>=x' / '>x' clause: what to ask a provider for."""
        return next((str(c.version) for c in self.clauses if c.op in (">=", ">")), None)

    def __bool__(self) -> bool:
        return bool(self.clauses)

    def __str__(self) -> str:
        return ",".join(map(str, self.clauses))


@dataclass(frozen=True)
class Requirement:
    name: str
    constraint: Constraint

    @classmethod
    def parse(cls, spec: str) -> "Requirement":
        m = re.match(r"^\s*([A-Za-z0-9_.+-]+?)\s*((?:[<>=!].*)?)$", spec)
        if not m:
            raise ValueError(f"bad requirement {spec!r}")
        return cls(m.group(1), Constraint.parse(m.group(2)))

    def __str__(self) -> str:
        return f"{self.name}{self.constraint}"


def newest(versions: list[str]) -> str | None:
    return max(versions, key=Version.parse) if versions else None
