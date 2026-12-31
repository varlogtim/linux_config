"""Which distro are we on, and how do we talk to its package manager.

A distro is pure data (distros/<id>.toml). The only code is one small adapter per package-manager
family (pacman, apt, dnf), so a new Arch- or Debian-like distro needs no Python at all.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .log import LcError
from .tomlfile import Table, check_keys


def os_release(path: Path = Path("/etc/os-release")) -> dict[str, str]:
    if not path.exists():
        return {}
    out: dict[str, str] = {}
    for line in path.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.startswith("#"):
            out[key.strip()] = shlex.split(value)[0] if value.strip() else ""
    return out


def detect(distros_dir: Path, release: dict[str, str] | None = None) -> tuple[str, str, str | None]:
    """First of ID, ID_LIKE... that has a distros/<id>.toml -> (id, VERSION_ID, derivative-of note)."""
    release = os_release() if release is None else release
    own_id = release.get("ID", "")
    for candidate in [own_id, *release.get("ID_LIKE", "").split()]:
        if candidate and (distros_dir / f"{candidate}.toml").exists():
            note = None if candidate == own_id else f"derivative:{own_id}"
            return candidate, release.get("VERSION_ID", "0"), note
    raise LcError(f"unsupported distro {own_id!r} (see /etc/os-release). "
                  f"Add distros/<id>.toml; distros/_template.toml shows the fields.")


def _run(cmd: list[str]) -> str:
    env = {**os.environ, "LC_ALL": "C"}
    try:
        return subprocess.run(cmd, capture_output=True, text=True, env=env).stdout
    except FileNotFoundError:
        return ""


class PackageManager:
    """What the engine needs from a package manager. Install itself is a plain command list in the TOML."""

    def candidate(self, package: str) -> str | None:
        """The version the repos would install (or have installed), or None."""
        raise NotImplementedError

    def owner(self, path: str) -> str | None:
        """The package owning a file, or None."""
        raise NotImplementedError

    def installed(self, package: str) -> str | None:
        """The installed version of a package (epoch dropped), or None. Used when a GUI tool's --version
        cannot run without a display."""
        return None


class UnknownPackageManager(PackageManager):
    """Stands in on a distro without distros/<id>.toml: commands that need no package manager still work."""

    def __init__(self, message: str):
        self.message = message

    def candidate(self, package: str) -> str | None:
        raise LcError(self.message)

    def owner(self, path: str) -> str | None:
        return None


class Pacman(PackageManager):
    def candidate(self, package: str) -> str | None:
        m = re.search(r"^Version\s*:\s*(\S+)", _run(["pacman", "-Si", package]), re.M)
        return m.group(1) if m else None

    def owner(self, path: str) -> str | None:
        lines = _run(["pacman", "-Qqo", "--", path]).split()
        return lines[0] if lines else None

    def installed(self, package: str) -> str | None:
        parts = _run(["pacman", "-Q", package]).split()
        return parts[1].split(":", 1)[-1] if len(parts) == 2 else None


class Apt(PackageManager):
    def candidate(self, package: str) -> str | None:
        m = re.search(r"^\s*Candidate:\s*(\S+)", _run(["apt-cache", "policy", package]), re.M)
        return m.group(1) if m and m.group(1) != "(none)" else None

    def owner(self, path: str) -> str | None:
        first = _run(["dpkg", "-S", path]).strip().splitlines()[:1]
        return first[0].split(":")[0] if first and "diversion" not in first[0] else None

    def installed(self, package: str) -> str | None:
        out = _run(["dpkg-query", "-W", "-f=${db:Status-Abbrev} ${Version}", package]).split()
        return out[1].split(":", 1)[-1] if len(out) == 2 and out[0] == "ii" else None


class Dnf(PackageManager):
    def candidate(self, package: str) -> str | None:
        m = re.search(r"^Version\s*:\s*(\S+)", _run(["dnf", "-q", "info", package]), re.M)
        return m.group(1) if m else None

    def owner(self, path: str) -> str | None:
        out = _run(["rpm", "-qf", "--qf", "%{NAME}\n", path]).strip()
        return out.splitlines()[0] if out and "not owned" not in out else None

    def installed(self, package: str) -> str | None:
        out = _run(["rpm", "-q", "--qf", "%{VERSION}", package]).strip()
        return out if out and "not installed" not in out else None


PACKAGE_MANAGERS: dict[str, type[PackageManager]] = {"pacman": Pacman, "apt": Apt, "dnf": Dnf}

_DISTRO_KEYS = {"package_manager", "install", "fallback_same_name", "system_libexec", "pam_dir",
                "display_manager"}


@dataclass
class Distro:
    id: str
    version_id: str
    note: str | None
    pm: PackageManager
    install_cmd: list[str]
    fallback_same_name: bool
    system_libexec: str
    pam_dir: str
    display_manager: str                   # service name without .service (login-tty DISABLE_DM=1); "" = none
    bootstrap_base: list[str]
    bootstrap_groups: dict[str, list[str]]
    packages: dict[str, str]
    system_setup: dict[str, str] = field(default_factory=dict)
    unknown: str | None = None             # set on an unknown distro: the error package-manager commands raise

    @classmethod
    def from_table(cls, ident: str, version_id: str, note: str | None, data: Table) -> "Distro":
        meta = data.get("distro", {})
        check_keys(meta, _DISTRO_KEYS, f"distros/{ident}.toml [distro]")
        kind = meta.get("package_manager")
        if ident != "unknown" and kind not in PACKAGE_MANAGERS:
            raise LcError(f"distros/{ident}.toml: package_manager must be one of {', '.join(PACKAGE_MANAGERS)}")
        boot = data.get("bootstrap", {})
        return cls(
            id=ident, version_id=version_id, note=note, pm=UnknownPackageManager("") if ident == "unknown" else PACKAGE_MANAGERS[kind](),
            install_cmd=list(meta.get("install", [])),
            fallback_same_name=bool(meta.get("fallback_same_name", False)),
            system_libexec=meta.get("system_libexec", "/usr/lib"),
            pam_dir=meta.get("pam_dir", "/etc/pam.d"),
            display_manager=str(meta.get("display_manager", "")).removesuffix(".service"),
            bootstrap_base=list(boot.get("base", [])),
            bootstrap_groups={k: list(v) for k, v in boot.get("groups", {}).items()},
            packages=dict(data.get("packages", {})),
            system_setup=dict(data.get("system_setup", {})),
        )

    def package_for(self, dep: str) -> str | None:
        """Mapped name; "" in the map means "deliberately none"; unmapped may fall back to the dep's own name."""
        if dep in self.packages:
            return self.packages[dep] or None
        return dep if self.fallback_same_name else None

    def group_packages(self, groups: list[str]) -> list[str]:
        missing = [g for g in groups if g not in self.bootstrap_groups]
        if missing:
            raise LcError(f"distros/{self.id}.toml has no bootstrap group(s): {', '.join(missing)}")
        return [p for g in groups for p in self.bootstrap_groups[g]]
