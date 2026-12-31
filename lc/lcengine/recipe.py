"""Recipes: deps/<name>.toml, validated into typed dataclasses.

A recipe is data. Strings in [check], [binary] and [source] may use {version}, {majmin}, {arch} and {goarch};
nothing else is expanded, so shell snippets keep their own $VARS. Code, if a recipe needs any, goes in an
optional deps/<name>.py next to it (see hooks.py).
"""
from __future__ import annotations

import platform
import re
from dataclasses import dataclass, field
from pathlib import Path

from .log import LcError
from .settings import Pin, Settings
from .tomlfile import Table, check_keys, load, merge
from .versions import Constraint, Requirement, Version

PROVIDER_NAMES_HINT = "distro binary source local"
TOP_KEYS = {"description", "min", "providers", "quiet", "requires", "needs", "needs_for",
            "check", "binary", "source", "stage_hook", "post", "enabled"}
CHECK_KEYS = {"cmd", "pkgconfig", "find", "version_cmd", "version_regex"}
BINARY_KEYS = {"url", "kind", "strip", "into", "script", "bins"}
SOURCE_KEYS = {"url", "type", "subdir", "tag_prefix", "tag", "opts", "extra_opts", "install_opts",
               "pkgconfig", "groups", "build_deps", "upstream", "tag_filter"}
BINARY_KINDS = {"tar", "zip", "script", "file"}

ARCH = platform.machine()
GOARCH = {"x86_64": "amd64", "aarch64": "arm64"}.get(ARCH, ARCH)
_PLACEHOLDER = re.compile(r"\{(version|majmin|arch|goarch)\}")


def _as_list(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(value.split())
    return tuple(str(v) for v in value)  # type: ignore[union-attr]


@dataclass(frozen=True)
class Check:
    cmd: tuple[str, ...] = ()
    pkgconfig: tuple[str, ...] = ()
    find: str | None = None
    version_cmd: str | None = None
    version_regex: str | None = None


@dataclass(frozen=True)
class BinarySpec:
    url: str
    kind: str = "tar"
    strip: int = 0
    into: str = "."
    script: str | None = None
    bins: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceSpec:
    url: str
    type: str
    subdir: str = "."
    tag_prefix: str = ""
    tag: str | None = None
    opts: tuple[str, ...] = ()
    install_opts: tuple[str, ...] = ()
    pkgconfig: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()
    build_deps: tuple[str, ...] = ()


@dataclass(frozen=True)
class Recipe:
    name: str
    description: str
    min: str | None
    providers: tuple[str, ...]
    quiet: bool
    requires: tuple[str, ...]
    needs: dict[str, tuple[Requirement, ...]]
    needs_for: tuple[str, ...]
    check: Check
    binary: BinarySpec | None
    source: SourceSpec | None
    stage_hook: str | None
    post: str | None
    pin: Pin | None
    upstream: str | None
    tag_prefix: str
    tag_filter: str | None
    hooks_file: Path | None = None
    sha256: dict[str, str] = field(default_factory=dict)      # arch -> hash, for the pinned version
    commit: str | None = None

    @property
    def version(self) -> str | None:
        return self.pin.version if self.pin else None

    @property
    def tag(self) -> str:
        if self.source and self.source.tag:
            return self.source.tag
        return f"{self.tag_prefix}{self.version}"

    def needs_now(self) -> tuple[Requirement, ...]:
        """Constraints for the pinned version: most specific "x.y" entry, else "default"."""
        if self.version and (hit := self.needs.get(Version.parse(self.version).major_minor)) is not None:
            return hit
        return self.needs.get("default", ())

    def constraint_on(self, dep: str) -> Constraint:
        return next((r.constraint for r in self.needs_now() if r.name == dep), Constraint())


def _expand(value: object, vars_: dict[str, str]) -> object:
    if isinstance(value, str):
        return _PLACEHOLDER.sub(lambda m: vars_[m.group(1)], value)
    if isinstance(value, list):
        return [_expand(v, vars_) for v in value]
    if isinstance(value, dict):
        return {k: _expand(v, vars_) for k, v in value.items()}
    return value


class RecipeBook:
    """All deps/*.toml, plus per-dep overrides from the settings layers."""

    def __init__(self, deps_dir: Path):
        self.dir = deps_dir
        self.raw: dict[str, Table] = {p.stem: load(p) for p in sorted(deps_dir.glob("*.toml"))}

    @property
    def names(self) -> list[str]:
        return list(self.raw)

    def get(self, name: str, settings: Settings, *, min_override: str | None = None,
            pin_override: str | None = None) -> Recipe:
        if name not in self.raw:
            raise LcError(f"unknown dep {name!r} (no deps/{name}.toml)")
        data = merge(self.raw[name], settings.deps.get(name, {}))
        where = f"deps/{name}.toml"
        check_keys(data, TOP_KEYS, where)
        pin = settings.pin(name)
        if pin_override:
            pin = Pin(pin_override, pin.ref if pin and pin.version == pin_override else None)
        version = pin.version if pin else ""
        vars_ = {"version": version, "majmin": Version.parse(version).major_minor if version else "",
                 "arch": ARCH, "goarch": GOARCH}
        data = _expand(data, vars_)  # type: ignore[assignment]

        check = data.get("check", {})
        check_keys(check, CHECK_KEYS, f"{where} [check]")
        binary = source = None
        if "binary" in data:
            b = data["binary"]
            check_keys(b, BINARY_KEYS, f"{where} [binary]")
            if b.get("kind", "tar") not in BINARY_KINDS:
                raise LcError(f"{where} [binary] kind must be one of {', '.join(sorted(BINARY_KINDS))}")
            binary = BinarySpec(url=b["url"], kind=b.get("kind", "tar"), strip=int(b.get("strip", 0)),
                                into=b.get("into", "."), script=b.get("script"), bins=_as_list(b.get("bins")))
        src = data.get("source", {})
        check_keys(src, SOURCE_KEYS, f"{where} [source]")
        if "url" in src:
            source = SourceSpec(
                url=src["url"], type=src["type"], subdir=src.get("subdir", "."),
                tag_prefix=src.get("tag_prefix", ""), tag=src.get("tag"),
                opts=_as_list(src.get("opts")) + _as_list(src.get("extra_opts")),
                install_opts=_as_list(src.get("install_opts")), pkgconfig=_as_list(src.get("pkgconfig")),
                groups=_as_list(src.get("groups")), build_deps=_as_list(src.get("build_deps")))
        needs_table = data.get("needs", {})
        needs = {k: tuple(Requirement.parse(s) for s in v) for k, v in needs_table.items()}
        hooks = self.dir / f"{name}.py"
        return Recipe(
            name=name, description=data.get("description", ""),
            min=str(min_override or data.get("min") or "") or None,
            providers=_as_list(data.get("providers", ["distro"])),
            quiet=bool(data.get("quiet", False)),
            requires=_as_list(data.get("requires")),
            needs=needs, needs_for=_as_list(data.get("needs_for", ["source"])),
            check=Check(cmd=_as_list(check.get("cmd")), pkgconfig=_as_list(check.get("pkgconfig")),
                        find=check.get("find"), version_cmd=check.get("version_cmd"),
                        version_regex=check.get("version_regex")),
            binary=binary, source=source,
            stage_hook=data.get("stage_hook"), post=data.get("post"), pin=pin,
            upstream=src.get("upstream") or src.get("url"),
            tag_prefix=src.get("tag_prefix", ""), tag_filter=src.get("tag_filter"),
            hooks_file=hooks if hooks.exists() else None,
            sha256=settings.sha256.get(name, {}).get(version, {}),
            commit=settings.commits.get(name, {}).get(version),
        )
