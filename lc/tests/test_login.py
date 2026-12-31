"""login-tty / login-revert with a fake systemctl: a file holds the default target and the DM's enabled state."""
import io
import os
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from helpers import Sandbox
from lcengine.log import LcError

DISTRO_DM = __import__("helpers").DISTRO.replace("[bootstrap]", 'display_manager = "gdm3"\n\n[bootstrap]', 1)


class FakeSystemd:
    def __init__(self, default="graphical.target", dm_state="enabled", allow_sudo=True):
        self.default, self.dm_state, self.allow_sudo = default, dm_state, allow_sudo
        self.sudo_calls: list[list[str]] = []

    def run(self, cmd, **kw):
        cmd = list(cmd)
        if cmd[0] == "systemctl":
            out = ""
            if cmd[1] == "get-default":
                out = self.default
            elif cmd[1] == "is-enabled":
                out = self.dm_state
            return subprocess.CompletedProcess(cmd, 0, out + "\n", "")
        assert cmd[0] == "sudo" and cmd[1] == "systemctl", cmd
        self.sudo_calls.append(cmd)
        if not self.allow_sudo:
            return subprocess.CompletedProcess(cmd, 1)
        if cmd[2] == "set-default":
            self.default = cmd[3]
        elif cmd[2] == "disable":
            self.dm_state = "disabled"
        elif cmd[2] == "enable":
            self.dm_state = "enabled"
        return subprocess.CompletedProcess(cmd, 0)


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox({"distros/testos.toml": DISTRO_DM})
        self.saved = self.sb.home / ".local/state/linux_config/login-target"

    def tearDown(self):
        self.sb.close()

    def lc(self, *words, fake=None, answer="y"):
        from lcengine import cli
        fake = fake or self.fake
        out = io.StringIO()
        with mock.patch("lcengine.login.subprocess.run", side_effect=fake.run), \
                mock.patch("builtins.input", return_value=answer) as ask, \
                redirect_stderr(out), redirect_stdout(out):
            rc = cli.main(list(words), root=self.sb.root)
        return rc, out.getvalue(), ask.called

    def test_apply_saves_previous_and_sets_multi_user(self):
        self.fake = FakeSystemd("graphical.target")
        rc, out, asked = self.lc("login-tty", "DISTRO=testos", "HOST=x")
        self.assertEqual(rc, 0, out)
        self.assertTrue(asked)
        self.assertIn("Will run (needs root):\n  sudo systemctl set-default multi-user.target", out)
        self.assertEqual(self.fake.sudo_calls, [["sudo", "systemctl", "set-default", "multi-user.target"]])
        self.assertIn('previous = "graphical.target"', self.saved.read_text())
        self.assertIn("next boot", out)
        self.assertIn("type `sway`", out)

    def test_yes_skips_prompt_and_dry_run_changes_nothing(self):
        self.fake = FakeSystemd()
        rc, out, asked = self.lc("login-tty", "DISTRO=testos", "DRY_RUN=1")
        self.assertEqual((rc, asked, self.fake.sudo_calls, self.saved.exists()), (0, False, [], False))
        self.assertIn("DRY_RUN=1: nothing was changed", out)
        rc, out, asked = self.lc("login-tty", "DISTRO=testos", "YES=1")
        self.assertEqual((rc, asked), (0, False))
        self.assertEqual(self.fake.default, "multi-user.target")

    def test_declining_changes_nothing(self):
        self.fake = FakeSystemd()
        rc, out, _ = self.lc("login-tty", "DISTRO=testos", answer="n")
        self.assertEqual(rc, 1)
        self.assertIn("cancelled", out)
        self.assertEqual((self.fake.sudo_calls, self.saved.exists()), ([], False))

    def test_already_multi_user_is_a_noop_and_saves_nothing(self):
        self.fake = FakeSystemd("multi-user.target")
        rc, out, asked = self.lc("login-tty", "DISTRO=testos")
        self.assertEqual((rc, asked, self.fake.sudo_calls, self.saved.exists()), (0, False, [], False))
        self.assertIn("already multi-user.target", out)

    def test_second_apply_keeps_the_first_saved_value(self):
        self.fake = FakeSystemd("graphical.target")
        self.lc("login-tty", "DISTRO=testos", "YES=1")
        self.fake.default = "custom.target"                  # someone changed it by hand
        self.lc("login-tty", "DISTRO=testos", "YES=1")
        self.assertIn('previous = "graphical.target"', self.saved.read_text())
        self.assertNotIn("custom", self.saved.read_text())

    def test_revert_restores_saved_and_clears_state(self):
        self.fake = FakeSystemd("graphical.target")
        self.lc("login-tty", "DISTRO=testos", "YES=1")
        rc, out, _ = self.lc("login-revert", "DISTRO=testos", "YES=1")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.fake.default, "graphical.target")
        self.assertFalse(self.saved.exists())

    def test_revert_without_saved_falls_back_to_graphical_with_warning(self):
        self.fake = FakeSystemd("multi-user.target")
        rc, out, _ = self.lc("login-revert", "DISTRO=testos", "YES=1")
        self.assertEqual(rc, 0, out)
        self.assertIn("falling back to graphical.target", out)
        self.assertEqual(self.fake.default, "graphical.target")

    def test_revert_dry_run_keeps_state(self):
        self.fake = FakeSystemd("graphical.target")
        self.lc("login-tty", "DISTRO=testos", "YES=1")
        rc, out, _ = self.lc("login-revert", "DISTRO=testos", "DRY_RUN=1")
        self.assertEqual(self.fake.default, "multi-user.target")
        self.assertTrue(self.saved.exists())

    def test_disable_dm_only_when_asked(self):
        self.fake = FakeSystemd()
        self.lc("login-tty", "DISTRO=testos", "YES=1")
        self.assertEqual(len(self.fake.sudo_calls), 1)          # default: target only
        self.fake = FakeSystemd()
        self.saved.unlink()
        rc, out, _ = self.lc("login-tty", "DISTRO=testos", "YES=1", "DISABLE_DM=1")
        self.assertIn(["sudo", "systemctl", "disable", "gdm3.service"], self.fake.sudo_calls)
        self.assertIn('display_manager_disabled = "gdm3"', self.saved.read_text())
        rc, out, _ = self.lc("login-revert", "DISTRO=testos", "YES=1")
        self.assertIn(["sudo", "systemctl", "enable", "gdm3.service"], self.fake.sudo_calls)
        self.assertEqual(self.fake.dm_state, "enabled")

    def test_disable_dm_without_a_distro_dm_warns(self):
        self.sb.close()
        self.sb = Sandbox({})                                   # testos without display_manager
        self.fake = FakeSystemd()
        rc, out, _ = self.lc("login-tty", "DISTRO=testos", "DRY_RUN=1", "DISABLE_DM=1")
        self.assertIn("names no display_manager", out)

    def test_failed_sudo_is_an_error_and_state_is_not_written(self):
        self.fake = FakeSystemd(allow_sudo=False)
        rc, out, _ = self.lc("login-tty", "DISTRO=testos", "YES=1")
        self.assertEqual(rc, 1)
        self.assertIn("failed", out)
        self.assertFalse(self.saved.exists())

    def test_shipped_distro_data(self):
        from lcengine.engine import Engine
        root = Path(__file__).resolve().parent.parent
        self.assertEqual(Engine(root, ["DISTRO=ubuntu"]).distro.display_manager, "gdm3")
        self.assertEqual(Engine(root, ["DISTRO=arch"]).distro.display_manager, "")


if __name__ == "__main__":
    unittest.main()
