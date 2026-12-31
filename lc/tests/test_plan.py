"""Plan-then-confirm: the consolidated plan, the question, and that nothing runs without a yes."""
import contextlib
import io
import unittest
from unittest import mock

from helpers import Sandbox
from lcengine.engine import Found
from lcengine.log import LcError
from lcengine.planner import (ACCEPT, ACTIVATE, BLOCKED, BUILD, DONE, DOWNLOAD, PACKAGES, Planner,
                              confirm_plan)
from lcengine.recipe import ARCH
from lcengine.store import Meta

SHA = "a" * 64
RECIPES = {
    "deps/present.toml": 'providers = ["distro"]\ncheck.cmd = "sh"\n',
    "deps/tool.toml": 'providers = ["distro"]\ncheck.cmd = "lc-test-tool-nope"\n',
    "deps/bin.toml": 'providers = ["binary"]\ncheck.cmd = "lc-test-bin-nope"\n'
                     '[binary]\nurl = "https://example.invalid/bin-{version}-{arch}.tar.gz"\n',
    "deps/src.toml": 'providers = ["source"]\ncheck.cmd = "lc-test-src-nope"\n'
                     '[source]\nurl = "https://example.invalid/src.git"\ntype = "make"\n'
                     'pkgconfig = ["foo"]\ngroups = ["dev"]\nbuild_deps = ["tool"]\n',
    "deps/orphan.toml": 'providers = ["distro"]\ncheck.cmd = "lc-test-orphan-nope"\n',
    "versions.toml": '[versions]\nbin = "1.2.3"\nsrc = "2.0.0"\n',
    "checksums.toml": f'[sha256]\nbin."1.2.3".{ARCH} = "{SHA}"\n',
    "hosts/testhost.toml": '[type_deps]\nmake = []\n',
}


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox({**RECIPES, "distros/testos.toml": RECIPES_DISTRO})

    def tearDown(self):
        self.sb.close()

    def engine(self, *words):
        e = self.sb.engine(*words)
        e.flags.yes = "YES=1" in words          # ignore a YES in the test runner's environment
        e.distro.pm.candidate = lambda pkg: "9.9"
        e.distro.pm.owner = lambda path: None
        e.pkgconfig_exists = lambda module: False
        return e

    def run_confirm(self, e, mode, names, answer=None):
        out = io.StringIO()
        inp = mock.patch("builtins.input", side_effect=EOFError if answer is None else [answer])
        with inp as asked, mock.patch.object(e, "run_install") as installed, contextlib.redirect_stdout(out):
            try:
                result = confirm_plan(e, mode, names)
            except LcError as err:
                result = err
        return result, out.getvalue(), asked, installed

    def test_steps_mirror_resolve(self):
        steps = {(s.name, s.kind) for s in Planner(self.engine()).steps("dep", ["present", "bin", "src"])}
        self.assertIn(("present", ACCEPT), steps)
        self.assertIn(("bin", DOWNLOAD), steps)
        self.assertIn(("src", BUILD), steps)
        self.assertIn(("tool", PACKAGES), steps)       # build_deps of a source build are planned too

    def test_summary_lists_every_section_and_the_exact_install_command(self):
        e = self.engine()
        result, out, _, installed = self.run_confirm(e, "dep", ["present", "bin", "src"])
        self.assertIsInstance(result, LcError)            # EOF on the question: cancelled
        for text in ("Already satisfied:", "Distro packages to install first", "$ true libfoo-dev tool-pkg",
                     "Downloads", "https://example.invalid/bin-1.2.3-", "Source builds:",
                     "https://example.invalid/src.git @ tag 2.0.0", "Will become active"):
            self.assertIn(text, out)
        installed.assert_not_called()

    def test_nothing_to_do_does_not_ask(self):
        result, out, asked, _ = self.run_confirm(self.engine(), "dep", ["present"])
        self.assertIs(result, True)          # runs, but only to report
        self.assertIn("Nothing to do.", out)
        asked.assert_not_called()

    def test_dry_run_prints_only(self):
        result, out, asked, installed = self.run_confirm(self.engine("DRY_RUN=1"), "dep", ["tool", "bin"])
        self.assertIs(result, False)
        self.assertIn("tool-pkg", out)
        asked.assert_not_called()
        installed.assert_not_called()

    def test_no_means_nothing_runs(self):
        result, _, asked, installed = self.run_confirm(self.engine(), "dep", ["tool"], answer="n")
        self.assertIsInstance(result, LcError)
        asked.assert_called_once()
        installed.assert_not_called()

    def test_yes_installs_exactly_the_pending_packages_then_goes_on(self):
        e = self.engine()
        done = []
        real_detect = e.detect
        e.detect = lambda r: Found("9.9", "/usr/bin/x", "testos:tool-pkg") if done and r.name == "tool" else real_detect(r)
        out = io.StringIO()
        with mock.patch("builtins.input", return_value="y") as asked, \
                mock.patch.object(e, "run_install", side_effect=lambda pk: done.append(pk)), \
                contextlib.redirect_stdout(out):
            self.assertTrue(confirm_plan(e, "dep", ["tool", "bin"]))
        self.assertEqual(done, [["tool-pkg"]])
        asked.assert_called_once()
        self.assertIn("Install the packages above, then do the rest?", asked.call_args[0][0])

    def test_YES_skips_the_question(self):
        e = self.engine("YES=1")
        result, _, asked, _ = self.run_confirm(e, "dep", ["bin"])
        self.assertIs(result, True)
        asked.assert_not_called()

    def test_blocked_plan_fails_before_asking(self):
        e = self.engine()
        result, out, asked, _ = self.run_confirm(e, "dep", ["orphan", "bin"])
        self.assertIsInstance(result, LcError)
        self.assertIn("Cannot do:", out)
        asked.assert_not_called()

    def test_build_never_activates_install_does(self):
        e = self.engine()
        build = Planner(e).steps("build", ["bin"])
        self.assertEqual([(s.kind, s.activates) for s in build], [(DOWNLOAD, False)])
        install = Planner(e).steps("install", ["bin"])
        self.assertEqual([(s.kind, s.activates) for s in install], [(DOWNLOAD, True)])

    def test_already_built(self):
        e = self.engine()
        stage = self.sb.dir / "stage"
        prefix = stage / e.store.tree("bin", "1.2.3").relative_to("/")
        (prefix / "share").mkdir(parents=True)
        (prefix / "share" / "x").write_text("x")
        e.store.commit(stage, "bin", "1.2.3", Meta(e.stamp(e.recipe("bin")), "binary"), activate_if_none=False)
        self.assertEqual([s.kind for s in Planner(e).steps("build", ["bin"])], [DONE])
        self.assertEqual([s.kind for s in Planner(e).steps("install", ["bin"])], [ACTIVATE])
        self.assertEqual([s.kind for s in Planner(e).steps("dep", ["bin"])], [ACTIVATE])   # nothing active yet
        e.store.use("bin", "1.2.3")
        result, out, asked, _ = self.run_confirm(e, "install", ["bin"])
        self.assertIn("Nothing to do.", out)
        asked.assert_not_called()


RECIPES_DISTRO = """
[distro]
package_manager = "apt"
install = ["true"]
[bootstrap]
base = ["core"]
[bootstrap.groups]
core = ["git"]
dev = ["libfoo-dev"]
[packages]
tool = "tool-pkg"
present = "dash"
"""

if __name__ == "__main__":
    unittest.main()
