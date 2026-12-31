import unittest

from helpers import ROOT  # noqa: F401  (puts the repo on sys.path)
from lcengine.versions import Constraint, Requirement, Version, extract, newest, normalize


class VersionTests(unittest.TestCase):
    def test_orders_like_sort_V(self):
        self.assertLess(Version.parse("1.9"), Version.parse("1.10"))
        self.assertLess(Version.parse("0.19.2"), Version.parse("0.20"))
        self.assertEqual(newest(["1.2", "1.10.1", "1.9"]), "1.10.1")

    def test_trailing_zeros_are_equal(self):
        self.assertEqual(Version.parse("1.2"), Version.parse("1.2.0"))
        self.assertEqual(Version.parse("v1.2.0"), Version.parse("1.2"))

    def test_normalize_strips_packaging_noise(self):
        self.assertEqual(normalize("1:2.4.120-1ubuntu1"), "2.4.120")
        self.assertEqual(normalize("v0.16.0"), "0.16.0")
        self.assertEqual(normalize("1.32.0+dfsg"), "1.32.0")
        self.assertEqual(normalize("0.0.0-git05eda04"), "0.0.0")

    def test_extract(self):
        self.assertEqual(extract("go version go1.24.1 linux/amd64"), "1.24.1")
        self.assertEqual(extract("ripgrep 14.1.1\n-SIMD"), "14.1.1")
        out = "[2026-12-05 10:00:00.000] [info] Using configuration file\nWaybar v0.16.0\n"
        self.assertEqual(extract(out, r"^Waybar v?([0-9][0-9.]*)"), "0.16.0")
        self.assertEqual(extract("jug 0.0.0-git05eda04", r"^jug (.+)$"), "0.0.0-git05eda04")
        self.assertIsNone(extract("no digits here"))


class ConstraintTests(unittest.TestCase):
    def test_range(self):
        c = Constraint.parse(">=0.20,<0.21")
        self.assertTrue(c.allows("0.20.2"))
        self.assertFalse(c.allows("0.21.0"))
        self.assertFalse(c.allows("0.19.9"))
        self.assertEqual(c.lower_bound, "0.20")
        self.assertEqual(str(c), ">=0.20,<0.21")

    def test_operators(self):
        self.assertTrue(Constraint.parse("=1.2").allows("1.2.0"))
        self.assertTrue(Constraint.parse("==1.2").allows("1.2"))
        self.assertTrue(Constraint.parse(">1.2").allows("1.2.1"))
        self.assertFalse(Constraint.parse(">1.2").allows("1.2.0"))
        self.assertTrue(Constraint.parse("<=1.2").allows("1.2"))
        self.assertTrue(Constraint.parse("").allows("anything-1"))

    def test_epoch_and_suffix_in_candidates(self):
        self.assertTrue(Constraint.at_least("2.4.122").allows("1:2.4.125-1"))
        self.assertFalse(Constraint.at_least("1.9").allows("1.8.1-2"))

    def test_bad(self):
        with self.assertRaises(ValueError):
            Constraint.parse(">=abc")

    def test_requirement(self):
        r = Requirement.parse("wlroots>=0.20,<0.21")
        self.assertEqual(r.name, "wlroots")
        self.assertEqual(str(r), "wlroots>=0.20,<0.21")
        self.assertEqual(Requirement.parse("wayland-protocols>=1.41").name, "wayland-protocols")
        self.assertFalse(Requirement.parse("pixman").constraint)


if __name__ == "__main__":
    unittest.main()
