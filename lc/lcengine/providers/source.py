"""Clone a pinned tag (or a commit, for untagged upstreams) and build it via DESTDIR staging."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from ..builders import BUILDERS, Build
from ..log import LcError, say
from .base import Plan, Provider, Readiness, register


def _git(*args: str | Path) -> None:
    try:
        subprocess.run(["git", "-c", "advice.detachedHead=false", *map(str, args)], check=True,
                       stdout=subprocess.DEVNULL)
    except (subprocess.CalledProcessError, FileNotFoundError):
        raise LcError(f"git {' '.join(map(str, args))} failed") from None


@register
class SourceProvider(Provider):
    name = "source"
    links_requires = True

    def plan(self, recipe):
        spec = recipe.source
        if not spec:
            return Plan.skip("no source recipe")
        if spec.type not in BUILDERS:
            return Plan.skip(f"unknown build type {spec.type!r}")
        if not recipe.version:
            return Plan.skip("no pinned version")
        missing = [m for m in spec.pkgconfig if not self.engine.pkgconfig_exists(m)]
        if missing:
            return Plan(Readiness.PENDING, groups=list(spec.groups) or ["?"], reason=f"missing {' '.join(missing)}")
        return Plan(Readiness.READY)

    def checkout(self, recipe) -> Path:
        src = self.engine.paths.cache / "src" / f"{recipe.name}-{recipe.version}"
        if not (src / ".git").exists():
            shutil.rmtree(src, ignore_errors=True)
            try:
                if recipe.pin and recipe.pin.ref:   # untagged upstream: versions.toml maps the pin to a commit
                    _git("init", "--quiet", src)
                    _git("-C", src, "fetch", "--quiet", "--depth", "1", recipe.source.url, recipe.pin.ref)
                    _git("-C", src, "checkout", "--quiet", "FETCH_HEAD")
                else:
                    _git("clone", "--quiet", "--depth", "1", "--branch", recipe.tag, recipe.source.url, src)
            except LcError:
                shutil.rmtree(src, ignore_errors=True)
                raise
        head = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        if recipe.commit and head != recipe.commit:
            raise LcError(f"{recipe.name} {recipe.tag}: commit mismatch (tag moved?): {head} != {recipe.commit}")
        return src

    def install(self, recipe, stage, chosen):
        spec = recipe.source
        assert spec and recipe.version
        engine = self.engine
        # build tools are deps too; a newer one that dep- built but left inactive is put first on PATH
        tool_paths: list[str] = []
        for tool in [*engine.type_deps(spec.type), *spec.build_deps]:
            engine.resolve(tool, top=False)
            if (bin_dir := engine.toolpath(tool)) is not None:
                say(f"  using inactive {tool} from {bin_dir} for this build")
                tool_paths.append(str(bin_dir))
        src = self.checkout(recipe)
        prefix = engine.store.tree(recipe.name, recipe.version)
        build_dir = engine.paths.cache / "build" / f"{recipe.name}-{recipe.version}"
        build_dir.mkdir(parents=True, exist_ok=True)
        libs = [engine.store.tree(r, v) for r, v in chosen.items() if engine.store.is_installed(r, v)]
        rpath = [lib / "lib" for lib in libs]
        local = engine.paths.local
        pkgconfig = [str(d / sub) for d in [*libs, local] for sub in ("lib/pkgconfig", "share/pkgconfig")]
        env = {
            **os.environ,
            "PATH": os.pathsep.join([*tool_paths, str(local / "bin"), os.environ.get("PATH", "")]),
            "PKG_CONFIG_PATH": os.pathsep.join([*pkgconfig, os.environ.get("PKG_CONFIG_PATH", "")]).rstrip(":"),
            "CMAKE_PREFIX_PATH": os.pathsep.join(map(str, [*libs, local])),
            "LDFLAGS": " ".join([*(f"-Wl,-rpath,{p}" for p in rpath), os.environ.get("LDFLAGS", "")]).strip(),
            "CARGO_HOME": os.environ.get("CARGO_HOME", str(engine.paths.cache / "cargo")),
            "GOPATH": os.environ.get("GOPATH", str(engine.paths.cache / "go")),
            "GOCACHE": str(engine.paths.cache / "gocache"), "GOFLAGS": "-modcacherw",
        }
        BUILDERS[spec.type](Build(app=recipe.name, version=recipe.version, src=src, subdir=spec.subdir,
                                  prefix=prefix, stage=stage, dir=build_dir,
                                  opts=[o.replace("{prefix}", str(prefix)) for o in spec.opts],
                                  install_opts=list(spec.install_opts), env=env, rpath=rpath))
        return src, build_dir
