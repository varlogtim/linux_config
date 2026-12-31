"""Precedence: command line > host > distro > versions.toml, profiles, recipes and validation."""
import unittest

from helpers import Sandbox
from lcengine.log import LcError

APP = """
description = "toy"
min = "1.0"
providers = ["distro", "source"]
check.cmd = "app"
[needs]
"2.0" = ["lib>=2,<3"]
"default" = ["lib>=1"]
[source]
url = "https://example.invalid/app"
type = "meson"
tag_prefix = "v"
opts = ["-Da=1"]
"""


class PrecedenceTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox({
            "deps/app.toml": APP,
            "deps/lib.toml": 'check.pkgconfig = "lib"\n',
            "versions.toml": '[versions]\napp = "1.0"\nlib = "1.0"\n',
            "distros/testos.toml": __import__("helpers").DISTRO + """
[versions]
app = "1.1"
[deps.app]
providers = ["source"]
source.extra_opts = ["-Dwrap=forced"]
[profile]
stack = "old"
[profiles.stack.old]
versions = { lib = "0.9" }
[profiles.stack.new]
versions = { lib = "3.0" }
deps.app = { min = "2.0" }
""",
            "hosts/testhost.toml": '[versions]\napp = "1.2"\n[settings]\nlocal_mirror = "/srv/m"\n[config]\nscale = "1.5"\n',
        })

    def tearDown(self):
        self.sb.close()

    def test_layers(self):
        e = self.sb.engine()
        app = e.recipe("app")
        self.assertEqual(app.version, "1.2")                       # host beats distro beats versions.toml
        self.assertEqual(app.providers, ("source",))               # distro override of the recipe
        self.assertEqual(app.source.opts, ("-Da=1", "-Dwrap=forced"))   # extra_opts appends
        self.assertEqual(app.tag, "v1.2")
        self.assertEqual(e.settings.local_mirror, "/srv/m")
        self.assertEqual(e.settings.config, {"scale": "1.5"})
        self.assertEqual(e.recipe("lib").version, "0.9")           # default profile choice from the distro

    def test_command_line_wins(self):
        e = self.sb.engine("APP_VERSION=2.0", "PROVIDERS_app=distro,source", "MIN_app=1.5", "LOCAL_MIRROR=/x")
        app = e.recipe("app")
        self.assertEqual((app.version, app.providers, app.min), ("2.0", ("distro", "source"), "1.5"))
        self.assertEqual(e.settings.local_mirror, "/x")
        self.assertIn("app", e.cli.pinned_on_cli)
        self.assertTrue(e._pinned_policy("app", top=True))
        self.assertFalse(e._pinned_policy("app", top=False))      # pins apply to the dep you named only

    def test_profile_from_command_line(self):
        e = self.sb.engine("PROFILE_stack=new")
        self.assertEqual(e.recipe("lib").version, "3.0")
        self.assertEqual(e.recipe("app").min, "2.0")
        with self.assertRaises(LcError):
            self.sb.engine("PROFILE_stack=nope")

    def test_needs_by_minor(self):
        e = self.sb.engine("APP_VERSION=2.0.3")
        self.assertEqual(str(e.recipe("app").constraint_on("lib")), ">=2,<3")
        e = self.sb.engine("APP_VERSION=1.4")
        self.assertEqual(str(e.recipe("app").constraint_on("lib")), ">=1")

    def test_unknown_words_and_keys_are_errors(self):
        with self.assertRaises(LcError):
            self.sb.engine("NOPE=1")
        with self.assertRaises(LcError):
            self.sb.engine("NOSUCHDEP_VERSION=1")
        (self.sb.root / "deps/bad.toml").write_text('mni = "1"\n')
        with self.assertRaises(LcError):
            self.sb.engine().recipe("bad")


class DistroTests(unittest.TestCase):
    def test_detect_uses_id_like(self):
        from pathlib import Path
        from lcengine.distro import detect
        distros = Path(__file__).resolve().parent.parent / "distros"
        self.assertEqual(detect(distros, {"ID": "ubuntu", "VERSION_ID": "24.04"})[:2], ("ubuntu", "24.04"))
        self.assertEqual(detect(distros, {"ID": "pop", "ID_LIKE": "ubuntu debian", "VERSION_ID": "22.04"}),
                         ("ubuntu", "22.04", "derivative:pop"))
        self.assertEqual(detect(distros, {"ID": "endeavouros", "ID_LIKE": "arch"})[0], "arch")
        with self.assertRaises(LcError):
            detect(distros, {"ID": "gentoo"})

    def test_real_data_files_load(self):
        """Every shipped recipe and distro file validates (catches typos in the data)."""
        from pathlib import Path
        from lcengine.engine import Engine
        root = Path(__file__).resolve().parent.parent
        for distro in ("arch", "ubuntu", "fedora"):
            for words in ([], ["HOST=laptop"], ["PROFILE_wayland=current"] if distro == "ubuntu" else []):
                e = Engine(root, [f"DISTRO={distro}", *words])
                for name in e.book.names:
                    e.recipe(name)
                e.order(e.book.names)
        e = Engine(root, ["DISTRO=ubuntu", "HOST=laptop"])
        self.assertEqual(e.recipe("sway").version, "1.12")
        self.assertEqual(e.recipe("waybar").providers, ("source", "distro"))
        self.assertIn("--force-fallback-for=fmt,spdlog,gtk-layer-shell", e.recipe("waybar").source.opts)
        self.assertEqual(e.recipe("juggler").pin.ref, "05eda04d34cfd55a5755051a46aa49dbdc5cb7cb")

    def test_arch_install_refreshes_the_package_database(self):
        # user decision 2026-12-20: pacman -Sy, so a stale database does not fail the install with 404s
        from pathlib import Path
        from lcengine.engine import Engine
        root = Path(__file__).resolve().parent.parent
        self.assertEqual(Engine(root, ["DISTRO=arch"]).distro.install_cmd,
                         ["sudo", "pacman", "-Sy", "--needed", "--noconfirm"])
        self.assertEqual(Engine(root, ["DISTRO=ubuntu"]).distro.install_cmd, ["sudo", "apt-get", "install", "-y"])


if __name__ == "__main__":
    unittest.main()
