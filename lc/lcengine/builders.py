"""Source build types. Contract: install into DESTDIR=<stage> with prefix=<opt/app/version>.

Each builder is a function taking a `Build`; `TYPE_DEPS` lists the deps a type needs before it can run
(overridable per layer with [type_deps]).
"""
from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .log import LcError, say

TYPE_DEPS: dict[str, list[str]] = {
    "meson": ["cc", "pkg-config", "meson", "ninja"],
    "cmake": ["cc", "pkg-config", "cmake", "ninja"],
    "cargo": ["cc", "rust"],
    "go": ["go"],
    "autotools": ["cc", "pkg-config", "make"],
    "make": ["cc", "pkg-config", "make"],
}


@dataclass
class Build:
    app: str
    version: str
    src: Path                 # checkout root
    subdir: str
    prefix: Path              # final install prefix: opt/<app>/<version>
    stage: Path               # DESTDIR
    dir: Path                 # out-of-tree build directory
    opts: list[str]
    install_opts: list[str]
    env: dict[str, str]
    rpath: list[Path]         # lib dirs of the exact (maybe inactive) library versions we link

    @property
    def source_dir(self) -> Path:
        return self.src / self.subdir

    @property
    def staged_prefix(self) -> Path:
        return self.stage / self.prefix.relative_to("/")

    def run(self, *cmd: str | Path, cwd: Path | None = None) -> None:
        argv = [str(c) for c in cmd]
        say(f"  $ {' '.join(argv)}")
        try:
            subprocess.run(argv, cwd=cwd, env=self.env, check=True)
        except subprocess.CalledProcessError as e:
            raise LcError(f"{self.app} {self.version}: build step failed ({argv[0]} exit {e.returncode})") from None
        except FileNotFoundError:
            raise LcError(f"{self.app}: {argv[0]} not found") from None


def jobs() -> str:
    return str(os.cpu_count() or 2)


def meson(b: Build) -> None:
    # -Dwerror=false: release tags meet newer system headers than they were tested with
    # (sway 1.12 vs libinput 1.32's new enum failed -Werror=switch on Arch).
    wipe = ["--wipe"] if (b.dir / "meson-private").exists() else []
    b.run("meson", "setup", b.dir, b.source_dir, *wipe, f"--prefix={b.prefix}", "--libdir=lib",
          "--buildtype=release", "-Dwerror=false", *b.opts)
    b.run("meson", "compile", "-C", b.dir)
    b.run("meson", "install", "-C", b.dir, "--no-rebuild", "--destdir", b.stage, *b.install_opts)


def cmake(b: Build) -> None:
    b.run("cmake", "-S", b.source_dir, "-B", b.dir, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
          f"-DCMAKE_INSTALL_PREFIX={b.prefix}", f"-DCMAKE_INSTALL_RPATH={':'.join(map(str, b.rpath))}", *b.opts)
    b.run("cmake", "--build", b.dir, "-j", jobs())
    b.env["DESTDIR"] = str(b.stage)
    b.run("cmake", "--install", b.dir, *b.install_opts)


def autotools(b: Build) -> None:
    if not (b.source_dir / "configure").exists():
        b.run("autoreconf", "-fi", cwd=b.source_dir)
    b.run(b.source_dir / "configure", f"--prefix={b.prefix}", *b.opts, cwd=b.dir)
    b.run("make", f"-j{jobs()}", cwd=b.dir)
    b.run("make", f"DESTDIR={b.stage}", "install", *b.install_opts, cwd=b.dir)


def make(b: Build) -> None:
    """Plain Makefile projects that honour PREFIX/DESTDIR; opts are extra make arguments."""
    b.run("make", "-C", b.source_dir, f"-j{jobs()}", f"PREFIX={b.prefix}", f"DESTDIR={b.stage}", *b.opts, "install")


def cargo(b: Build) -> None:
    """cargo has no DESTDIR: install straight into the staged prefix."""
    b.run("cargo", "install", "--path", b.source_dir, "--locked", "--root", b.staged_prefix,
          "--target-dir", b.dir, *b.opts)
    for leftover in (".crates.toml", ".crates2.json"):
        (b.staged_prefix / leftover).unlink(missing_ok=True)


def go(b: Build) -> None:
    """opts = packages to install (default ./...)."""
    b.env["GOBIN"] = str(b.staged_prefix / "bin")
    b.run("go", "install", "-trimpath", "-ldflags", f"-X main.version={b.version}", *(b.opts or ["./..."]),
          cwd=b.source_dir)


BUILDERS: dict[str, Callable[[Build], None]] = {
    "meson": meson, "cmake": cmake, "autotools": autotools, "make": make, "cargo": cargo, "go": go,
}
