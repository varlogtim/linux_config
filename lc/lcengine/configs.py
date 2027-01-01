"""`make configs`: place config files. configs.toml says which exist and where they go (data only):

    [configs.waybar]
    files = [ { kind = "gen",  src = "waybar/gen_config.py", dest = "waybar/config.jsonc" },
              { kind = "link", src = "lsd/config.yaml",      dest = "lsd/config.yaml" } ]

kind = gen   run your existing generator (`python3 SRC --out OUT` in SRC's directory) into
             state/rendered/DEST, then symlink DEST to it
kind = link  symlink DEST to the static file
`dest` is relative to ~/.config, unless it is absolute or starts with ~/ (the home directory, e.g.
"~/.bash_profile").
An existing file at DEST is never overwritten: it is renamed to DEST.lc-bak.<timestamp> first. Host knobs from [config] reach generators as CFG_<NAME>.
Generic Mako rendering (`render`) is the deferred later change.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from .log import LcError, ok, say, warn
from .store import Paths
from .tomlfile import check_keys, load

KINDS = {"gen", "link"}


def _place_link(target: Path, dest: Path, *, dry_run: bool = False) -> None:
    if dest.is_symlink() and os.readlink(dest) == str(target):
        say(f"unchanged  {dest}")
        return
    if dry_run:
        if dest.exists() or dest.is_symlink():
            warn(f"would back up existing {dest}")
        say(f"would link {dest} -> {target}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() or dest.is_symlink():
        backup = dest.with_name(f"{dest.name}.lc-bak.{time.strftime('%Y%m%d%H%M%S')}")
        dest.rename(backup)
        warn(f"backed up existing {dest} -> {backup.name}")
    dest.symlink_to(target)
    say(f"linked     {dest} -> {target}")


class Configs:
    def __init__(self, root: Path, source_root: Path, paths: Paths, knobs: dict[str, object], facts: dict[str, str]):
        data = load(root / "configs.toml", required=False).get("configs", {})
        self.entries: dict[str, list[dict[str, str]]] = {}
        for name, table in data.items():
            check_keys(table, {"files"}, f"configs.toml [configs.{name}]")
            for f in table["files"]:
                check_keys(f, {"kind", "src", "dest"}, f"configs.toml [configs.{name}]")
                if f["kind"] not in KINDS:
                    raise LcError(f"configs.toml [configs.{name}]: kind must be one of {', '.join(sorted(KINDS))}")
            self.entries[name] = table["files"]
        self.source_root, self.paths = source_root, paths
        self.env = {**os.environ, **facts, **{f"CFG_{k.upper()}": str(v) for k, v in knobs.items()}}

    def _dest(self, dest: str) -> Path:
        if dest.startswith("~/"):
            return Path.home() / dest[2:]
        return Path(dest) if dest.startswith("/") else self.paths.config_home / dest

    def apply(self, names: list[str], *, dry_run: bool = False) -> None:
        wanted = names or list(self.entries)
        for name in wanted:
            if name not in self.entries:
                raise LcError(f"unknown config {name!r} (configs.toml has: {' '.join(self.entries)})")
        missing = [self.source_root / f["src"] for name in wanted for f in self.entries[name]
                   if not (self.source_root / f["src"]).is_file()]
        if missing:                                   # check everything before placing anything
            listing = "\n".join(f"   {m}" for m in missing)
            raise LcError(f"config source file(s) not found:\n{listing}\n   looked under CONFIG_SRC = {self.source_root}"
                          f" (default: the repo root, the parent of the lc/ directory). "
                          f"Set CONFIG_SRC=<dir> or [settings] config_src in hosts/<host>.toml")
        for name in wanted:
            for f in self.entries[name]:
                src, dest = self.source_root / f["src"], self._dest(f["dest"])
                if f["kind"] == "link":
                    _place_link(src, dest, dry_run=dry_run)
                    continue
                out = self.paths.state / "rendered" / f["dest"].removeprefix("~").lstrip("/")
                if dry_run:
                    say(f"would render {f['src']} -> {out}")
                    _place_link(out, dest, dry_run=True)
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                run = subprocess.run([sys.executable, str(src), "--out", str(out)], cwd=src.parent, env=self.env)
                if run.returncode != 0:
                    raise LcError(f"config {name}: {f['src']} failed")
                _place_link(out, dest)
            if not dry_run:
                ok(f"config {name}")
        if dry_run:
            say("DRY_RUN=1: nothing was changed")

    def status(self) -> None:
        for files in self.entries.values():
            for f in files:
                d = self._dest(f["dest"])
                if d.is_symlink():
                    print(f"{'linked':<8} {d} -> {os.readlink(d)}")
                elif d.exists():
                    print(f"{'foreign':<8} {d} (real file, not ours)")
                else:
                    print(f"{'missing':<8} {d}")
