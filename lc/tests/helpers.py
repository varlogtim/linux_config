"""A throwaway engine root (recipes, distro, versions) and fake $HOME for unit tests."""
from __future__ import annotations

import os
import sys
import tempfile
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DISTRO = """
[distro]
package_manager = "apt"
install = ["true"]
[bootstrap]
base = ["core"]
[bootstrap.groups]
core = ["git"]
dev = ["libfoo-dev"]
"""


class Sandbox:
    """Creates <tmp>/root with the given files and points HOME at <tmp>/home."""

    def __init__(self, files: dict[str, str]):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.root = self.dir / "root"
        defaults = {"distros/testos.toml": DISTRO, "versions.toml": "[versions]\n"}
        for rel, text in {**defaults, **files}.items():
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(textwrap.dedent(text))
        (self.root / "deps").mkdir(exist_ok=True)
        self.home = self.dir / "home"
        self.home.mkdir()
        self._saved = {k: os.environ.get(k) for k in ("HOME", "LOCAL", "OPT", "XDG_STATE_HOME", "XDG_CACHE_HOME",
                                                       "XDG_CONFIG_HOME")}
        os.environ["HOME"] = str(self.home)
        for k in list(self._saved)[1:]:
            os.environ.pop(k, None)

    def engine(self, *words: str):
        from lcengine.engine import Engine
        return Engine(self.root, ["DISTRO=testos", "HOST=testhost", *words])

    def close(self) -> None:
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()
