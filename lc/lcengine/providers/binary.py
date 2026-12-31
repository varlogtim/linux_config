"""A pinned binary download (URL + sha256 from checksums.toml) unpacked into opt/<app>/<version>."""
from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

from ..fetch import download, unpack
from ..hooks import HookContext
from ..log import LcError
from ..recipe import ARCH
from .base import Plan, Provider, Readiness, register

_SHA = re.compile(r"^[0-9a-f]{64}$")


@register
class BinaryProvider(Provider):
    name = "binary"

    def plan(self, recipe):
        if not recipe.binary:
            return Plan.skip("no binary URL")
        if not recipe.version:
            return Plan.skip("no pinned version")
        if not _SHA.match(recipe.sha256.get(ARCH, "")):
            return Plan.skip(f"no sha256 for {ARCH} in checksums.toml (run: make checksum-{recipe.name})")
        return Plan(Readiness.READY)

    def install(self, recipe, stage, chosen):
        spec = recipe.binary
        assert spec and recipe.version
        archive = download(spec.url, self.engine.cache_file(recipe, spec.url), recipe.sha256[ARCH])
        prefix = stage / self.engine.store.tree(recipe.name, recipe.version).relative_to("/")
        target = prefix / spec.into
        match spec.kind:
            case "tar" | "zip" if spec.bins:      # loose release archive: take just the named programs
                with tempfile.TemporaryDirectory(dir=self.engine.paths.state) as tmp:
                    unpack(archive, Path(tmp), kind=spec.kind, strip=spec.strip)
                    bindir = prefix / (spec.into if spec.into != "." else "bin")
                    bindir.mkdir(parents=True, exist_ok=True)
                    for rel in spec.bins:
                        src = Path(tmp) / rel
                        if not src.is_file():
                            raise LcError(f"{recipe.name}: {rel!r} (bins) is not in {spec.url}")
                        shutil.copyfile(src, bindir / src.name)
                        (bindir / src.name).chmod(0o755)
            case "tar" | "zip":
                unpack(archive, target, kind=spec.kind, strip=spec.strip)
            case "file":
                if not spec.bins:
                    raise LcError(f"{recipe.name}: binary kind 'file' needs bins = [name]")
                target = prefix / (spec.into if spec.into != "." else "bin")    # a lone program goes in bin/
                target.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(archive, target / spec.bins[0])
                (target / spec.bins[0]).chmod(0o755)
            case "script":                          # e.g. rust's install.sh --prefix="$DEST"
                with tempfile.TemporaryDirectory(dir=self.engine.paths.state) as tmp:
                    unpack(archive, Path(tmp), kind="tar")
                    top = next(Path(tmp).iterdir())
                    ctx = HookContext(recipe.name, recipe.version, prefix, top, None, self.engine.paths.local)
                    prefix.mkdir(parents=True, exist_ok=True)
                    ctx.run("bash", "-euc", spec.script or "", cwd=top)
        return None
