"""The escape hatch for recipes that need code.

Most recipes are pure TOML. If one needs logic, put a deps/<name>.py next to it with any of:

    def stage(ctx: HookContext) -> None: ...   # after build/unpack, before commit; ctx.dest is the staged prefix
    def post(ctx: HookContext) -> None: ...    # after this version becomes active (not fatal)

Shell snippets (stage_hook / post in the TOML) run with the same values as environment variables:
DEST, SRC, BUILD, APP, VERSION, LOCAL.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from .log import LcError, warn


@dataclass
class HookContext:
    app: str
    version: str
    dest: Path              # the (staged) install prefix
    src: Path | None        # source checkout (source builds only)
    build: Path | None      # build directory (source builds only)
    local: Path             # ~/.local

    @property
    def env(self) -> dict[str, str]:
        values = {"APP": self.app, "VERSION": self.version, "DEST": str(self.dest), "LOCAL": str(self.local),
                  "SRC": str(self.src or ""), "BUILD": str(self.build or "")}
        return {**os.environ, **values}

    def run(self, *cmd: str | Path, cwd: Path | None = None) -> None:
        subprocess.run([str(c) for c in cmd], cwd=cwd or self.src or self.dest, env=self.env, check=True)


def _module(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"lc_hooks_{path.stem.replace('-', '_')}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_stage(ctx: HookContext, shell: str | None, hooks_file: Path | None) -> None:
    try:
        if shell:
            subprocess.run(["bash", "-euo", "pipefail", "-c", shell], cwd=ctx.src or ctx.dest, env=ctx.env, check=True)
        if hooks_file and (fn := getattr(_module(hooks_file), "stage", None)):
            fn(ctx)
    except (subprocess.CalledProcessError, OSError) as e:
        raise LcError(f"{ctx.app}: stage hook failed: {e}") from None


def run_post(ctx: HookContext, shell: str | None, hooks_file: Path | None) -> None:
    try:
        if shell:
            subprocess.run(["bash", "-c", shell], cwd=ctx.local, env=ctx.env, check=True)
        if hooks_file and (fn := getattr(_module(hooks_file), "post", None)):
            fn(ctx)
    except (subprocess.CalledProcessError, OSError) as e:
        warn(f"{ctx.app}: post hook failed (not fatal): {e}")
