"""Override layers: versions.toml < distros/<id>.toml < hosts/<host>.toml < command line.

Every layer may contain the same tables, so "where does this value come from" has one answer:

    [versions]       sway = "1.12"   or   juggler = { version = "0.0.0-git05eda04", ref = "<commit>" }
    [deps.<name>]    any recipe field, e.g. providers = ["source", "distro"], min = "1.9", [deps.waybar.source] extra_opts
    [packages]       dep name -> distro package name ("" = deliberately none)
    [type_deps]      build type -> deps it needs, e.g. meson = ["cc", "pkg-config", "meson", "ninja"]
    [profile]        axis = "choice" (default selection; PROFILE_<axis>=choice on the command line)
    [profiles.<axis>.<choice>]   a bundle of the tables above, applied when that choice is selected
    [settings]       local_mirror = "/srv/mirror"
    [config]         knobs for config generators, e.g. output_mode = "2560x1600@165Hz" (-> CFG_OUTPUT_MODE)

Command-line assignments keep the make-era names: SWAY_VERSION=1.11 PROVIDERS_sway="source distro"
MIN_sway=1.9 PROFILE_wayland=current LOCAL_MIRROR=dir, plus the flags in `Flags`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .log import LcError
from .tomlfile import Table, check_keys, load, merge

LAYER_KEYS = {"versions", "deps", "packages", "type_deps", "profile", "profiles", "settings",
              "distro", "bootstrap", "system_setup", "config"}


@dataclass(frozen=True)
class Pin:
    version: str
    ref: str | None = None        # commit for upstreams without tags (fetched instead of a tag)


@dataclass
class Flags:
    rebuild: bool = False
    force: bool = False
    strict: bool = False
    yes: bool = False
    version: str | None = None
    for_: list[str] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)     # extra bootstrap groups (build -dev libraries)
    group: str | None = None
    host: str | None = None
    distro: str | None = None
    dry_run: bool = False
    disable_dm: bool = False                           # login-tty: also disable the distro's display manager
    packages: dict[str, str] = field(default_factory=dict)   # lc new: arch=pkg ubuntu=pkg (distro package names)
    config_src: str | None = None                      # CONFIG_SRC: where the config sources (sway/, waybar/ ...) live
    skip: list[str] = field(default_factory=list)      # SKIP='juggler other': deps that group runs and deps leave out


@dataclass
class CommandLine:
    """NAME=VALUE words from the command line, split into flags and a settings layer."""
    flags: Flags
    layer: Table
    pinned_on_cli: set[str]

    @classmethod
    def parse(cls, words: list[str], dep_names: list[str]) -> "CommandLine":
        by_upper = {n.upper().replace("-", "_"): n for n in dep_names}
        flags, layer, pinned = Flags(), {}, set()

        def dep_of(name: str, what: str) -> str:
            dep = by_upper.get(name.upper().replace("-", "_"), name if name in dep_names else None)
            if dep is None:
                raise LcError(f"{what}: unknown dep {name!r}")
            return dep

        for word in words:
            key, _, value = word.partition("=")
            truthy = value not in ("", "0", "no", "false")
            if key == "REBUILD": flags.rebuild = truthy
            elif key == "FORCE": flags.force = truthy
            elif key == "STRICT": flags.strict = truthy
            elif key == "YES": flags.yes = truthy
            elif key == "DRY_RUN": flags.dry_run = truthy
            elif key == "DISABLE_DM": flags.disable_dm = truthy
            elif key == "VERSION": flags.version = value or None
            elif key == "for": flags.for_ = value.split()
            elif key == "groups": flags.groups = value.replace(",", " ").split()
            elif key == "GROUP": flags.group = value or None
            elif key == "HOST": flags.host = value or None
            elif key == "DISTRO": flags.distro = value or None
            elif key in ("arch", "ubuntu", "fedora"): flags.packages[key] = value
            elif key == "CONFIG_SRC": flags.config_src = value or None
            elif key == "SKIP": flags.skip = value.replace(",", " ").split()
            elif key == "LOCAL_MIRROR": layer = merge(layer, {"settings": {"local_mirror": value}})
            elif key.endswith("_VERSION"):
                dep = dep_of(key.removesuffix("_VERSION"), word)
                layer = merge(layer, {"versions": {dep: value}})
                pinned.add(dep)
            elif key.startswith("PROVIDERS_"):
                dep = dep_of(key.removeprefix("PROVIDERS_"), word)
                layer = merge(layer, {"deps": {dep: {"providers": value.replace(",", " ").split()}}})
            elif key.startswith("MIN_"):
                layer = merge(layer, {"deps": {dep_of(key.removeprefix("MIN_"), word): {"min": value}}})
            elif key.startswith("PROFILE_"):
                layer = merge(layer, {"profile": {key.removeprefix("PROFILE_"): value}})
            else:
                raise LcError(f"unknown setting {word!r} (see: lc help)")
        return cls(flags, layer, pinned)


@dataclass
class Settings:
    versions: dict[str, Pin]
    deps: dict[str, Table]            # per-dep recipe overrides, already merged across layers
    packages: dict[str, str]
    type_deps: dict[str, list[str]]
    local_mirror: str | None
    sha256: dict[str, dict[str, dict[str, str]]]   # app -> version -> arch -> hash
    commits: dict[str, dict[str, str]]             # app -> version -> commit a tag must resolve to
    profile: dict[str, str]
    distro_table: Table                            # the merged [distro]/[bootstrap]/[system_setup] tables
    config: dict[str, Any] = field(default_factory=dict)
    config_src: str | None = None                      # [settings] config_src; relative paths are from the lc directory

    def pin(self, dep: str) -> Pin | None:
        return self.versions.get(dep)


def _pins(table: Table) -> dict[str, Pin]:
    pins = {}
    for name, value in table.items():
        if isinstance(value, dict):
            check_keys(value, {"version", "ref"}, f"[versions] {name}")
            pins[name] = Pin(str(value["version"]), value.get("ref"))
        else:
            pins[name] = Pin(str(value))
    return pins


def _expand_profiles(layer: Table, choice: dict[str, str], where: str) -> Table:
    """A layer with its selected [profiles.<axis>.<choice>] bundles merged in (they beat the layer's own tables)."""
    base = {k: v for k, v in layer.items() if k != "profiles"}
    for axis, choices in layer.get("profiles", {}).items():
        picked = choice.get(axis)
        if picked is None:
            continue
        if picked not in choices:
            raise LcError(f"{where}: profile {axis}={picked!r} unknown (choices: {', '.join(choices)})")
        base = merge(base, choices[picked])
    return base


def assemble(root: Path, distro_id: str, host: str, cli: CommandLine) -> Settings:
    layers: list[tuple[str, Table]] = [
        ("versions.toml", load(root / "versions.toml")),
        (f"distros/{distro_id}.toml", load(root / "distros" / f"{distro_id}.toml", required=distro_id != "unknown")),
        (f"hosts/{host}.toml", load(root / "hosts" / f"{host}.toml", required=False)),
        ("command line", cli.layer),
    ]
    for where, layer in layers:
        check_keys(layer, LAYER_KEYS, where)
    choice: dict[str, str] = {}
    for _, layer in layers:
        choice.update(layer.get("profile", {}))
    merged: Table = {}
    for where, layer in layers:
        merged = merge(merged, _expand_profiles(layer, choice, where))

    checksums = load(root / "checksums.toml", required=False)
    return Settings(
        versions=_pins(merged.get("versions", {})),
        deps=merged.get("deps", {}),
        packages=merged.get("packages", {}),
        type_deps=merged.get("type_deps", {}),
        local_mirror=merged.get("settings", {}).get("local_mirror"),
        sha256=checksums.get("sha256", {}),
        commits=checksums.get("commits", {}),
        profile=choice,
        distro_table={k: merged.get(k, {}) for k in ("distro", "bootstrap", "system_setup")}
                     | {"packages": merged.get("packages", {})},
        config=merged.get("config", {}),
        config_src=merged.get("settings", {}).get("config_src"),
    )

