"""The stow-like store under ~/.local/opt.

    opt/<app>/<version>/          one installed tree (it is the build prefix, so RPATHs and .pc files point here)
    opt/<app>/<version>/.lc/      manifest (files), meta.json (stamp, provider, what it was built against)
    opt/<app>/active  -> <version>
    state/links/<app>.json        the symlinks we placed in ~/.local for the active version

Only symlinks we created are ever removed, so ~/.local can also hold things we do not manage.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .log import LcError, ok, say, warn
from .versions import Constraint, Version

# never linked into ~/.local: our metadata, and files every package would fight over
NOT_LINKED = re.compile(r"^([^/]+$|\.lc/|share/info/dir$|share/applications/mimeinfo\.cache$|lib/.*\.la$)")


@dataclass(frozen=True)
class Paths:
    local: Path
    opt: Path
    state: Path
    cache: Path
    config_home: Path

    @classmethod
    def from_env(cls) -> "Paths":
        home = Path(os.environ["HOME"])
        local = Path(os.environ.get("LOCAL", home / ".local"))
        state = Path(os.environ.get("XDG_STATE_HOME", home / ".local/state")) / "linux_config"
        cache = Path(os.environ.get("XDG_CACHE_HOME", home / ".cache")) / "linux_config"
        return cls(local=local, opt=Path(os.environ.get("OPT", local / "opt")), state=state, cache=cache,
                   config_home=Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")))


@dataclass
class BuiltAgainst:
    name: str
    constraint: str
    version: str


@dataclass
class Meta:
    stamp: str
    provider: str
    requires: list[BuiltAgainst] = field(default_factory=list)


class Store:
    def __init__(self, paths: Paths):
        self.paths = paths

    # ---- queries ---------------------------------------------------------------------------
    def tree(self, app: str, version: str) -> Path:
        return self.paths.opt / app / version

    def is_installed(self, app: str, version: str) -> bool:
        return (self.tree(app, version) / ".lc" / "manifest").exists()

    def versions(self, app: str) -> list[str]:
        d = self.paths.opt / app
        found = [p.name for p in d.iterdir() if p.is_dir() and not p.is_symlink()] if d.is_dir() else []
        return sorted((v for v in found if self.is_installed(app, v)), key=Version.parse)

    def active(self, app: str) -> str | None:
        link = self.paths.opt / app / "active"
        return os.readlink(link) if link.is_symlink() else None

    def meta(self, app: str, version: str) -> Meta | None:
        f = self.tree(app, version) / ".lc" / "meta.json"
        if not f.exists():
            return None
        data = json.loads(f.read_text())
        return Meta(data["stamp"], data["provider"], [BuiltAgainst(**r) for r in data["requires"]])

    def satisfying(self, app: str, constraint: Constraint) -> list[str]:
        return [v for v in self.versions(app) if constraint.allows(v)]

    def dependants(self, app: str) -> list[tuple[str, str, BuiltAgainst]]:
        """(dependant, its version, the record) for every installed tree that was built against `app`."""
        out = []
        if not self.paths.opt.is_dir():
            return out
        for other in sorted(p.name for p in self.paths.opt.iterdir() if p.is_dir()):
            for v in self.versions(other):
                meta = self.meta(other, v)
                out += [(other, v, r) for r in (meta.requires if meta else []) if r.name == app]
        return out

    def origin_of(self, path: Path) -> str | None:
        """managed:<app>/<version> if `path` resolves into the store."""
        try:
            rel = path.resolve().relative_to(self.paths.opt.resolve())
        except ValueError:
            return None
        return "managed:" + "/".join(rel.parts[:2])

    # ---- activation ------------------------------------------------------------------------
    def _links_file(self, app: str) -> Path:
        return self.paths.state / "links" / f"{app}.json"

    def _manifest(self, app: str, version: str) -> list[str]:
        lines = (self.tree(app, version) / ".lc" / "manifest").read_text().splitlines()
        return [rel for rel in lines if rel and not NOT_LINKED.match(rel)]

    def unlink(self, app: str) -> None:
        """Remove the links we placed for `app`, and empty directories they leave behind."""
        lf = self._links_file(app)
        ours = str(self.paths.opt / app) + "/"
        for link in map(Path, json.loads(lf.read_text()) if lf.exists() else []):
            if link.is_symlink() and os.readlink(link).startswith(ours):
                link.unlink()
                d = link.parent
                while d != self.paths.local and d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
                    d = d.parent
        lf.unlink(missing_ok=True)
        (self.paths.opt / app / "active").unlink(missing_ok=True)

    def use(self, app: str, version: str, *, force: bool = False) -> int:
        """Point ~/.local at opt/<app>/<version>. No rebuild. Returns the number of links."""
        if not self.is_installed(app, version):
            raise LcError(f"{app} {version} is not built under {self.paths.opt} (try: make install-{app} VERSION={version})")
        root, ours = self.tree(app, version), str(self.paths.opt / app) + "/"
        rels = self._manifest(app, version)
        clashes = [self.paths.local / r for r in rels
                   if os.path.lexists(self.paths.local / r)
                   and not (os.path.islink(self.paths.local / r) and os.readlink(self.paths.local / r).startswith(ours))]
        if clashes and not force:
            listing = "\n".join(f"   {c}" for c in clashes[:5])
            raise LcError(f"refusing to link {app} {version}: {len(clashes)} path(s) in {self.paths.local} "
                          f"exist and are not ours, e.g.:\n{listing}\n   (FORCE=1 moves them aside as *.lc-bak)")
        for c in clashes:
            c.rename(c.with_name(c.name + ".lc-bak"))
        self.unlink(app)
        placed = []
        for rel in rels:
            dst = self.paths.local / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.symlink_to(root / rel)
            placed.append(str(dst))
        self._links_file(app).parent.mkdir(parents=True, exist_ok=True)
        self._links_file(app).write_text(json.dumps(placed, indent=0))
        (self.paths.opt / app / "active").symlink_to(version)
        ok(f"{app} {version} is active ({len(placed)} links in {self.paths.local})")
        return len(placed)

    def check_dependants(self, app: str, version: str, *, force: bool = False) -> None:
        """Before switching `app` to `version`: would every *active* dependant's constraint still hold?"""
        broken = [f"{d} {v} (active) declares {app}{r.constraint}; {version} violates it"
                  for d, v, r in self.dependants(app)
                  if self.active(d) == v and r.constraint and not Constraint.parse(r.constraint).allows(version)]
        for line in broken:
            warn(line)
        if broken and not force:
            raise LcError("refusing; FORCE=1 to override (a dependant built earlier keeps its exact RPATH "
                          "and still runs; only future builds see the change)")

    # ---- commit / uninstall ----------------------------------------------------------------
    def commit(self, stage: Path, app: str, version: str, meta: Meta, *, activate_if_none: bool) -> None:
        """Move a DESTDIR stage into opt/<app>/<version>. Activation: replacing the active tree in place
        re-links it; otherwise only when nothing is active and the caller allows it (dep-, not build-)."""
        tree_in_stage = stage / self.tree(app, version).relative_to("/")
        if not tree_in_stage.is_dir():
            raise LcError(f"stage is empty: {tree_in_stage} (did the build honour DESTDIR and the prefix?)")
        files = sorted(str(p.relative_to(tree_in_stage)) for p in walk_files(tree_in_stage)
                       if p.relative_to(tree_in_stage).parts[0] != ".lc")
        if not files:
            raise LcError("stage contains no files")
        kept = {Path(f).name for f in files}
        stray = [f"/{p.relative_to(stage)}" for p in walk_files(stage)
                 if not p.is_relative_to(tree_in_stage) and p.name not in kept]
        if stray:
            warn(f"{app} {version}: dropped files installed outside {self.tree(app, version)}: {' '.join(stray[:10])}")
        lc_dir = tree_in_stage / ".lc"
        lc_dir.mkdir(exist_ok=True)
        (lc_dir / "manifest").write_text("\n".join(files) + "\n")
        (lc_dir / "meta.json").write_text(json.dumps(asdict(meta), indent=2) + "\n")

        was_active = self.active(app) == version
        if was_active:
            self.unlink(app)
        target = self.tree(app, version)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(tree_in_stage), target)
        current = self.active(app)
        if was_active or (activate_if_none and current is None):
            self.use(app, version)
        else:
            ok(f"{app} {version} built at {target} ({'inactive; ' + current + ' is active' if current else 'not activated'}). "
               f"{activate_hint(app, version)}")

    def uninstall(self, app: str, version: str | None, *, force: bool = False) -> None:
        targets = [version] if version else self.versions(app)
        if not targets:
            say(f"{app}: nothing installed under {self.paths.opt}")
            return
        for v in targets:
            if not self.is_installed(app, v):
                raise LcError(f"{app} {v} is not installed")
            users = [f"{d} {dv}" for d, dv, r in self.dependants(app) if r.version == v]
            if users and not force:
                raise LcError(f"{app} {v} is used by: {', '.join(users)} (FORCE=1 to remove anyway)")
            if self.active(app) == v:
                self.unlink(app)
            shutil.rmtree(self.tree(app, v))
            ok(f"removed {app} {v}")
        left = self.versions(app)
        if left:
            say(f"{app}: other versions remain ({' '.join(left)}); active: {self.active(app) or '-'}. "
                f"make use-{app} VERSION=...")
        else:
            shutil.rmtree(self.paths.opt / app, ignore_errors=True)


def walk_files(root: Path) -> list[Path]:
    """Regular files and symlinks (including symlinks to directories) below `root`; never follows links."""
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        base = Path(dirpath)
        out += [base / d for d in dirnames if (base / d).is_symlink()]
        out += [base / f for f in filenames]
    return out


def activate_hint(app: str, version: str) -> str:
    return f"Activate with: make install-{app} VERSION={version}   # or: make use-{app} VERSION={version}"
