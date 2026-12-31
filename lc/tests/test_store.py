"""The opt/ store: commit, activation, rollback, clashes, dependants, uninstall."""
import os
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT  # noqa: F401
from lcengine.log import LcError
from lcengine.store import BuiltAgainst, Meta, Paths, Store


class StoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        t = Path(self._tmp.name)
        local = t / ".local"
        self.paths = Paths(local=local, opt=local / "opt", state=t / "state", cache=t / "cache", config_home=t / ".config")
        self.store = Store(self.paths)

    def tearDown(self):
        self._tmp.cleanup()

    def stage(self, app, version, files, *, stray=None):
        stage = Path(tempfile.mkdtemp(dir=self._tmp.name))
        prefix = stage / self.store.tree(app, version).relative_to("/")
        for rel, text in files.items():
            (prefix / rel).parent.mkdir(parents=True, exist_ok=True)
            (prefix / rel).write_text(text)
        if stray:
            (stage / "usr/lib/systemd").mkdir(parents=True)
            (stage / "usr/lib/systemd" / stray).write_text("x")
        return stage

    def commit(self, app, version, files=None, requires=(), activate=True, **kw):
        files = files or {f"bin/{app}": version, "lib/foo.la": "", "share/info/dir": ""}
        meta = Meta("stamp", "source", [BuiltAgainst(*r) for r in requires])
        self.store.commit(self.stage(app, version, files, **kw), app, version, meta, activate_if_none=activate)

    def link(self, rel):
        return self.paths.local / rel

    def test_commit_activates_only_when_nothing_is_active(self):
        self.commit("tool", "1.0")
        self.assertEqual(self.store.active("tool"), "1.0")
        self.assertEqual(self.link("bin/tool").read_text(), "1.0")
        self.assertFalse(self.link("lib/foo.la").exists())          # NOT_LINKED
        self.assertFalse(self.link("share/info/dir").exists())
        self.commit("tool", "2.0")                                  # dep-/build- of another version: stays inactive
        self.assertEqual(self.store.active("tool"), "1.0")
        self.assertEqual(self.store.versions("tool"), ["1.0", "2.0"])

    def test_build_never_activates(self):
        self.commit("tool", "1.0", activate=False)
        self.assertIsNone(self.store.active("tool"))
        self.assertFalse(self.link("bin/tool").exists())

    def test_use_and_rollback(self):
        self.commit("tool", "1.0", {"bin/tool": "1", "share/only-in-1": "x"})
        self.commit("tool", "2.0", {"bin/tool": "2"})
        self.store.use("tool", "2.0")
        self.assertEqual(self.link("bin/tool").read_text(), "2")
        self.assertFalse(self.link("share/only-in-1").exists())      # old links and empty dirs removed
        self.assertFalse(self.link("share").exists())
        self.store.use("tool", "1.0")
        self.assertEqual(self.link("bin/tool").read_text(), "1")
        with self.assertRaises(LcError):
            self.store.use("tool", "3.0")

    def test_rebuild_of_active_version_relinks(self):
        self.commit("tool", "1.0", {"bin/tool": "a", "bin/old": "x"})
        self.commit("tool", "1.0", {"bin/tool": "b"})
        self.assertEqual(self.store.active("tool"), "1.0")
        self.assertEqual(self.link("bin/tool").read_text(), "b")
        self.assertFalse(self.link("bin/old").exists())

    def test_foreign_files_are_never_overwritten(self):
        self.link("bin").mkdir(parents=True)
        self.link("bin/tool").write_text("mine")
        with self.assertRaises(LcError):
            self.commit("tool", "1.0")
        self.assertEqual(self.link("bin/tool").read_text(), "mine")
        self.store.use("tool", "1.0", force=True)                    # FORCE moves it aside
        self.assertEqual(self.link("bin/tool.lc-bak").read_text(), "mine")
        self.assertTrue(self.link("bin/tool").is_symlink())

    def test_stray_files_outside_prefix_are_dropped(self):
        self.commit("svc", "1.0", stray="svc.service")
        manifest = (self.store.tree("svc", "1.0") / ".lc/manifest").read_text()
        self.assertNotIn("svc.service", manifest)

    def test_dependants_block_use_and_uninstall(self):
        self.commit("lib", "2.0")
        self.commit("lib", "1.5")
        self.commit("app", "1.0", requires=[("lib", ">=2,<3", "2.0")])
        with self.assertRaises(LcError):
            self.store.check_dependants("lib", "1.5")
        self.store.check_dependants("lib", "2.0")
        self.store.check_dependants("lib", "1.5", force=True)
        with self.assertRaises(LcError):
            self.store.uninstall("lib", "2.0")
        self.store.uninstall("lib", "1.5")                           # not the version app was built with
        self.store.uninstall("app", None)
        self.assertFalse(self.link("bin/app").exists())
        self.assertFalse((self.paths.opt / "app").exists())
        self.store.uninstall("lib", "2.0")
        self.assertEqual(self.store.versions("lib"), [])

    def test_origin(self):
        self.commit("tool", "1.0")
        self.assertEqual(self.store.origin_of(self.link("bin/tool")), "managed:tool/1.0")
        self.assertIsNone(self.store.origin_of(Path("/usr/bin/env")))

    def test_dir_symlinks_are_kept(self):
        stage = self.stage("go", "1.0", {"lib/go/bin/go": "g"})
        prefix = stage / self.store.tree("go", "1.0").relative_to("/")
        (prefix / "bin").mkdir()
        os.symlink("../lib/go/bin/go", prefix / "bin/go")
        self.store.commit(stage, "go", "1.0", Meta("s", "binary"), activate_if_none=True)
        self.assertEqual(self.link("bin/go").read_text(), "g")


if __name__ == "__main__":
    unittest.main()
