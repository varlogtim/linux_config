"""lc/ inside the repo: CONFIG_SRC, missing config sources, disabled deps, unknown distros."""
import contextlib
import io
import os
import unittest
from pathlib import Path
from unittest import mock

from helpers import Sandbox
from lcengine import cli
from lcengine.log import LcError

RECIPES = {
    "deps/juggler.toml": 'providers = ["source"]\ncheck.cmd = "lc-test-jug-nope"\n[source]\nurl = "x"\ntype = "make"\n',
    "deps/other.toml": 'providers = ["source"]\ncheck.cmd = "lc-test-other-nope"\n[source]\nurl = "x"\ntype = "make"\n',
    "groups.toml": '[groups]\nmine = ["juggler", "other"]\n',
    "configs.toml": '[configs.one]\nfiles = [{ kind = "link", src = "one/file.txt", dest = "one/file.txt" }]\n',
    "hosts/testhost.toml": '[type_deps]\nmake = []\n',
}


class RepoTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox(RECIPES)

    def tearDown(self):
        self.sb.close()

    def raw(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main([*args, "HOST=testhost"], root=self.sb.root)
        return rc, out.getvalue() + err.getvalue()

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main([*args, "DISTRO=testos", "HOST=testhost"], root=self.sb.root)
        return rc, out.getvalue() + err.getvalue()

    def test_config_src_defaults_to_the_parent_of_lc(self):
        e = self.sb.engine()
        self.assertEqual(e.config_source_root(), self.sb.root.parent)
        self.assertEqual(self.sb.engine("CONFIG_SRC=/somewhere").config_source_root(), Path("/somewhere"))
        self.assertEqual(self.sb.engine("CONFIG_SRC=sub").config_source_root(), self.sb.root / "sub")
        (self.sb.root / "hosts/testhost.toml").write_text('[type_deps]\nmake = []\n[settings]\nconfig_src = "/from-host"\n')
        self.assertEqual(self.sb.engine().config_source_root(), Path("/from-host"))

    def test_missing_config_source_is_a_clear_error(self):
        rc, out = self.cli("configs", f"CONFIG_SRC={self.sb.dir}/nowhere")
        self.assertEqual(rc, 1)
        self.assertIn("one/file.txt", out)
        self.assertIn("CONFIG_SRC = ", out)
        self.assertNotIn("Traceback", out)
        src = self.sb.dir / "cfgsrc/one"
        src.mkdir(parents=True)
        (src / "file.txt").write_text("x")
        rc, out = self.cli("configs", f"CONFIG_SRC={self.sb.dir}/cfgsrc")
        self.assertEqual(rc, 0, out)
        self.assertTrue((self.sb.home / ".config/one/file.txt").is_symlink())

    def test_skip_and_enabled_false(self):
        e = self.sb.engine("SKIP=juggler")
        self.assertEqual(e.disabled_reason("juggler"), "listed in SKIP")
        self.assertIsNone(e.disabled_reason("other"))
        rc, out = self.cli("dep", "juggler", "SKIP=juggler", "DRY_RUN=1")
        self.assertEqual(rc, 1)
        self.assertIn("juggler is disabled", out)
        rc, out = self.cli("mine", "SKIP=juggler", "DRY_RUN=1")
        self.assertIn("skip juggler", out)
        self.assertIn("Plan for: lc dep other", out)
        (self.sb.root / "hosts/testhost.toml").write_text('[type_deps]\nmake = []\n[deps.juggler]\nenabled = false\n')
        rc, out = self.cli("dep", "juggler", "DRY_RUN=1")
        self.assertEqual(rc, 1)
        self.assertIn("enabled = false", out)
        rc, out = self.cli("deps", "DRY_RUN=1")
        self.assertIn("skip juggler", out)
        rc, out = self.cli("dep", "juggler", "FORCE=1", "DRY_RUN=1")
        self.assertNotIn("is disabled", out)

    def test_env_and_configs_dry_run_write_nothing(self):
        src = self.sb.dir / "cfgsrc/one"
        src.mkdir(parents=True)
        (src / "file.txt").write_text("x")
        rc, out = self.cli("env", "DRY_RUN=1")
        self.assertEqual(rc, 0, out)
        self.assertIn("would write", out)
        self.assertFalse((self.sb.home / ".config/linux_config/env.sh").exists())
        rc, out = self.cli("configs", f"CONFIG_SRC={self.sb.dir}/cfgsrc", "DRY_RUN=1")
        self.assertEqual(rc, 0, out)
        self.assertIn("would link", out)
        self.assertFalse((self.sb.home / ".config/one/file.txt").exists())
        self.assertFalse((self.sb.home / ".config/linux_config/env.sh").exists())

    def test_install_rebuilds_stale_build(self):
        e = self.sb.engine()
        tree = e.store.tree("other", "1.0")
        (tree / "bin").mkdir(parents=True)
        (tree / "bin/other").write_text("#!/bin/sh\n")
        import json
        (tree / "meta.json").write_text(json.dumps({"build_hash": "stale-hash"}))
        with mock.patch.object(e, "build") as m_build, mock.patch.object(e, "use") as m_use:
            e.install("other", "1.0")
            m_build.assert_called_once_with("other", "1.0")
            m_use.assert_called_once_with("other", "1.0")

    def test_list_works_on_an_unknown_distro(self):
        for args in (["list"], ["list", "--groups"]):
            rc, out = self.raw(*args, "DISTRO=plan9")
            self.assertEqual(rc, 0, out)
        rc, out = self.raw("plan", "DISTRO=plan9")
        self.assertEqual(rc, 1)
        self.assertIn("unknown distro", out)
        with mock.patch("lcengine.distro.os_release", return_value={"ID": "plan9"}):
            rc, out = self.raw("list")
            self.assertEqual(rc, 0, out)
            rc, out = self.raw("bootstrap-print")
            self.assertEqual(rc, 1)
            self.assertIn("unsupported distro 'plan9'", out)


if __name__ == "__main__":
    unittest.main()
