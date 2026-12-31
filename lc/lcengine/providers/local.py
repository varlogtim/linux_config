"""A local mirror of trees exported with `make pack-<app>` (extension point for a home-LAN cache).

Layout: <local_mirror>/<app>/<version>/<app>-<version>-<arch>.tar.gz (+ .sha256). A real apt/pacman repo
would be a different provider (a plugin); the engine does not care.
"""
from __future__ import annotations

from pathlib import Path

from ..fetch import download, unpack
from ..recipe import ARCH
from .base import Plan, Provider, Readiness, register


@register
class LocalMirrorProvider(Provider):
    name = "local"

    def _archive(self, recipe) -> Path | None:
        mirror = self.engine.settings.local_mirror
        if not mirror or not recipe.version:
            return None
        return Path(mirror) / recipe.name / recipe.version / f"{recipe.name}-{recipe.version}-{ARCH}.tar.gz"

    def plan(self, recipe):
        archive = self._archive(recipe)
        if archive is None:
            return Plan.skip("LOCAL_MIRROR not set")
        if not archive.exists():
            return Plan.skip("not in mirror")
        return Plan(Readiness.READY)

    def install(self, recipe, stage, chosen):
        archive = self._archive(recipe)
        assert archive
        sha = Path(f"{archive}.sha256").read_text().split()[0]
        cached = download(str(archive), self.engine.cache_file(recipe, archive.name), sha)
        unpack(cached, stage / (self.engine.paths.opt / recipe.name).relative_to("/"), kind="tar")
        return None
