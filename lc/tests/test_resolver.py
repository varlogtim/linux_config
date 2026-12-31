"""Requirement resolution, dependency order and acceptance rules, without building anything."""
import unittest
from pathlib import Path
from unittest import mock

from helpers import Sandbox
from lcengine.log import LcError
from lcengine.store import BuiltAgainst, Meta

RECIPES = {
    "deps/lib.toml": 'min = "1.0"\nproviders = ["source"]\ncheck.cmd = "toylib-nope"\n'
                     '[source]\nurl = "file:///nonexistent"\ntype = "make"\n',
    "deps/app.toml": 'providers = ["source"]\nrequires = ["lib"]\ncheck.cmd = "toyapp-nope"\n'
                     '[needs]\n"1.0" = ["lib>=2,<3"]\n"1.1" = ["lib>=1,<2"]\n'
                     '[source]\nurl = "file:///nonexistent"\ntype = "make"\n',
    "deps/a.toml": 'requires = ["b"]\nproviders = ["source"]\n[source]\nurl = "x"\ntype = "make"\n',
    "deps/b.toml": 'requires = ["a"]\nproviders = ["source"]\n[source]\nurl = "x"\ntype = "make"\n',
    "deps/gui.toml": 'providers = ["distro"]\ncheck.cmd = "true"\n',
    "versions.toml": '[versions]\nlib = "2.0.0"\napp = "1.0.0"\n',
    "hosts/testhost.toml": '[type_deps]\nmake = []\n',
}


class ResolverTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox(RECIPES)

    def tearDown(self):
        self.sb.close()

    def install(self, e, app, version, activate=True):
        stage = self.sb.dir / f"stage-{app}-{version}"
        prefix = stage / e.store.tree(app, version).relative_to("/")
        (prefix / "share").mkdir(parents=True)
        (prefix / "share" / f"{app}-{version}").write_text("x")
        e.store.commit(stage, app, version, Meta(e.stamp(e.recipe(app, version=version)), "source"),
                       activate_if_none=activate)

    def test_picks_active_if_in_range_else_newest_installed(self):
        e = self.sb.engine()
        self.install(e, "lib", "1.5.0")
        self.install(e, "lib", "2.0.0")
        self.install(e, "lib", "2.1.0")
        self.assertEqual(e.store.active("lib"), "1.5.0")
        self.assertEqual(e.resolve_requires(e.recipe("app"), ()), {"lib": "2.1.0"})   # inactive, in range
        e.store.use("lib", "2.0.0")
        self.assertEqual(e.resolve_requires(e.recipe("app"), ()), {"lib": "2.0.0"})   # active wins when it fits
        self.assertEqual(e.resolve_requires(e.recipe("app", version="1.1"), ()), {"lib": "1.5.0"})

    def test_pin_below_dependants_bound_is_a_clear_error(self):
        e = self.sb.engine("LIB_VERSION=1.5.0")
        with self.assertRaisesRegex(LcError, "needs >=2"):
            e.resolve("lib", top=False, min_override="2")

    def test_already_built_pin_activates_only_if_nothing_active(self):
        e = self.sb.engine()
        self.install(e, "lib", "2.0.0", activate=False)
        self.install(e, "lib", "1.5.0", activate=False)
        e.store.use("lib", "1.5.0")
        e.resolve("lib", top=False, min_override="2")                 # built + current: no rebuild, no switch
        self.assertEqual(e.store.active("lib"), "1.5.0")
        e.store.uninstall("lib", "1.5.0")
        e.resolve("lib")
        self.assertEqual(e.store.active("lib"), "2.0.0")

    def test_order_and_cycles(self):
        e = self.sb.engine()
        self.assertEqual(e.order(["app", "lib"]), ["lib", "app"])
        with self.assertRaisesRegex(LcError, "cycle"):
            e.order(["a"])

    def test_acceptance_rules(self):
        e = self.sb.engine()
        lib, gui = e.recipe("lib"), e.recipe("gui")
        self.assertTrue(e.acceptable(lib, "1.2", pinned=False))
        self.assertFalse(e.acceptable(lib, "0.9", pinned=False))
        self.assertFalse(e.acceptable(lib, "1.2", pinned=True))       # STRICT / X_VERSION=: exactly the pin
        self.assertTrue(e.acceptable(lib, "2.0", pinned=True))
        self.assertTrue(e.acceptable(gui, None, pinned=False))        # no min: an unknown version is fine
        self.assertFalse(e.acceptable(lib, None, pinned=False))

    def test_origin_unknown_for_relative_paths(self):
        e = self.sb.engine()
        self.assertEqual(e.origin_of("(python3)"), "unknown")
        with mock.patch.object(e.distro.pm, "owner", return_value="coreutils"):
            self.assertEqual(e.origin_of("/usr/bin/env"), "testos:coreutils")

    def test_stamp_changes_with_options(self):
        e = self.sb.engine()
        s1 = e.stamp(e.recipe("lib"))
        (self.sb.root / "hosts/testhost.toml").write_text('[type_deps]\nmake = []\n[deps.lib.source]\nopts = ["X=1"]\n')
        self.assertNotEqual(s1, e.stamp(self.sb.engine().recipe("lib")))
        self.assertNotEqual(s1, e.stamp(e.recipe("lib", version="2.0.1")))

    def test_rebuild_and_force_only_apply_to_the_named_dep(self):
        e = self.sb.engine("REBUILD=1")
        self.install(e, "lib", "2.0.0")
        with mock.patch.object(e, "_provide") as provide:
            e.resolve("lib", top=False)                                # a dependency: not rebuilt
            provide.assert_not_called()


if __name__ == "__main__":
    unittest.main()
