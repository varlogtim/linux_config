"""`lc new`: guesses from (mocked) upstream metadata, and what it writes."""
import contextlib
import io
import tarfile
import tomllib
import unittest
from pathlib import Path

from helpers import Sandbox
from lcengine.log import LcError
from lcengine.recipe import ARCH
from lcengine.scaffold import (API, Net, archive_kind, github_repo, newest, pick_asset, set_line, split_tag,
                               template, new)

DL = "https://github.com/o/tool/releases/download"


def asset(name, tag="v1.4.0"):
    return {"name": name, "browser_download_url": f"{DL}/{tag}/{name}"}


class FakeNet(Net):
    def __init__(self, json, tarball=None, tags=(), tree=()):
        self.json, self.tarball, self.tags, self.top, self.urls = json, tarball, list(tags), list(tree), []

    def get_json(self, url):
        self.urls.append(url)
        return self.json.get(url)

    def download(self, url, dest):
        self.urls.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.tarball.read_bytes())
        return dest

    def ls_remote_tags(self, url):
        return self.tags

    def tree(self, url, tag):
        return self.top


def make_tar(path: Path, files: dict[str, int]) -> Path:
    with tarfile.open(path, "w:gz") as t:
        for name, mode in files.items():
            data = b"#!/bin/sh\n"
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            t.addfile(info, io.BytesIO(data))
    return path


class HelperTests(unittest.TestCase):
    def test_small_helpers(self):
        self.assertEqual(github_repo("https://github.com/jesseduffield/lazygit.git"), ("jesseduffield", "lazygit"))
        self.assertEqual(github_repo("git@github.com:swaywm/swaylock"), ("swaywm", "swaylock"))
        self.assertIsNone(github_repo("https://gitlab.freedesktop.org/wlroots/wlroots.git"))
        self.assertEqual(split_tag("v0.44.1"), ("v", "0.44.1"))
        self.assertEqual(split_tag("jq-1.7.1"), ("jq-", "1.7.1"))
        self.assertEqual(newest(["v1.2.0", "v1.10.0", "v1.11.0-rc1", "v1.9.9", "nightly"]), "v1.10.0")
        self.assertEqual(archive_kind("x.tar.xz"), "tar")
        self.assertEqual(archive_kind("x.zip"), "zip")
        self.assertEqual(archive_kind("kubectl"), "file")
        self.assertEqual(template(f"{DL}/v1.4.0/tool_1.4.0_linux_x86_64.tar.gz", "1.4.0"),
                         f"{DL}/v{{version}}/tool_{{version}}_linux_{{arch}}.tar.gz")
        self.assertEqual(template(f"{DL}/v2/tool-linux-amd64", "2"), f"{DL}/v{{version}}/tool-linux-{{goarch}}")

    def test_pick_asset_prefers_linux_musl_tarballs_and_skips_checksums(self):
        names = ["tool-1.4.0-x86_64-apple-darwin.tar.gz", "tool-1.4.0-x86_64-unknown-linux-gnu.tar.gz",
                 "tool-1.4.0-x86_64-unknown-linux-musl.tar.gz", "tool-1.4.0-x86_64-unknown-linux-musl.tar.gz.sha256",
                 "tool_1.4.0_amd64.deb", "tool-1.4.0-aarch64-unknown-linux-musl.tar.gz"]
        assets = [{"name": n, "url": n} for n in names]
        self.assertEqual(pick_asset(assets, ("x86_64", "amd64"))["name"], "tool-1.4.0-x86_64-unknown-linux-musl.tar.gz")
        self.assertEqual(pick_asset(assets, ("aarch64", "arm64"))["name"], "tool-1.4.0-aarch64-unknown-linux-musl.tar.gz")
        self.assertIsNone(pick_asset([{"name": "tool-windows-x86_64.zip", "url": ""}], ("x86_64",)))

    def test_set_line_keeps_comments_and_replaces(self):
        sb = Sandbox({})
        if True:
            p = sb.root / "versions.toml"
            p.write_text("# top\n[versions]\na = \"1\"   # why\n\n# about other\n[other]\nx = 1\n")
            set_line(p, "versions", "b", 'b = "2"')
            set_line(p, "versions", "a", 'a = "3"')
            text = p.read_text()
            self.assertIn("# top", text)
            self.assertEqual(tomllib.loads(text)["versions"], {"a": "3", "b": "2"})
            self.assertLess(text.index('b = "2"'), text.index("# about other"))
            sb.close()


class NewTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox({"versions.toml": "[versions]\nfzf = \"1\"\n", "checksums.toml": "[sha256]\n\n[commits]\n",
                           "distros/arch.toml": "[distro]\n[packages]\ncc = \"gcc\"\n",
                           "distros/ubuntu.toml": "[distro]\n[packages]\n"})
        self.tar = make_tar(self.sb.dir / "a.tgz", {"tool-1.4.0/tool": 0o755, "tool-1.4.0/LICENSE": 0o644,
                                                    "tool-1.4.0/completions/tool.bash": 0o755})
        repo = f"{API}/repos/o/tool"
        self.json = {
            f"{repo}/releases/latest": {"tag_name": "v1.4.0", "assets": [
                asset("tool-1.4.0-linux-x86_64.tar.gz"), asset("tool-1.4.0-linux-aarch64.tar.gz"),
                asset("checksums.txt")]},
            f"{repo}/contents/?ref=v1.4.0": [{"name": "go.mod", "type": "file"}, {"name": "cmd", "type": "dir"},
                                             {"name": "Makefile", "type": "file"}],
            f"{repo}/contents/cmd?ref=v1.4.0": [{"name": "tool", "type": "dir"}],
        }

    def tearDown(self):
        self.sb.close()

    def run_new(self, net, name="tool", url="https://github.com/o/tool", **kw):
        out, err = io.StringIO(), io.StringIO()
        kw.setdefault("force", False)
        kw.setdefault("dry_run", False)
        kw.setdefault("packages", {})
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            d = new(self.sb.root, self.sb.dir / "cache", name, url, net=net, **kw)
        return d, out.getvalue() + err.getvalue()

    def test_github_release_with_binary_and_go_source(self):
        d, out = self.run_new(FakeNet(self.json, self.tar), packages={"arch": "tool-bin"})
        recipe = tomllib.loads((self.sb.root / "deps/tool.toml").read_text())
        self.assertEqual(recipe["providers"], ["binary", "distro", "source"])
        self.assertEqual(recipe["binary"]["url"], f"{DL}/v{{version}}/tool-{{version}}-linux-{{arch}}.tar.gz")
        self.assertEqual(recipe["binary"]["strip"], 1)
        self.assertEqual(recipe["binary"]["bins"], ["tool"])         # not LICENSE, not the completion script
        self.assertEqual(recipe["source"], {"url": "https://github.com/o/tool", "type": "go", "tag_prefix": "v",
                                            "opts": ["./cmd/tool"]})
        self.assertEqual(recipe["check"]["cmd"], "tool")
        self.assertEqual(tomllib.loads((self.sb.root / "versions.toml").read_text())["versions"]["tool"], "1.4.0")
        sums = tomllib.loads((self.sb.root / "checksums.toml").read_text())["sha256"]
        self.assertRegex(sums["tool"]["1.4.0"][ARCH], r"^[0-9a-f]{64}$")
        self.assertEqual(tomllib.loads((self.sb.root / "distros/arch.toml").read_text())["packages"]["tool"], "tool-bin")
        self.assertIn("# tool = \"\"", (self.sb.root / "distros/ubuntu.toml").read_text())
        self.assertIn("check by hand", out)
        # the result loads as a real recipe
        e = self.sb.engine()
        self.assertEqual(e.recipe("tool").version, "1.4.0")

    def test_refuses_to_overwrite_without_force_and_dry_run_writes_nothing(self):
        (self.sb.root / "deps/tool.toml").write_text("# mine\n")
        with self.assertRaisesRegex(LcError, "FORCE=1"):
            self.run_new(FakeNet(self.json, self.tar))
        before = (self.sb.root / "versions.toml").read_text()
        _, out = self.run_new(FakeNet(self.json, self.tar), dry_run=True)
        self.assertIn("[binary]", out)
        self.assertEqual((self.sb.root / "deps/tool.toml").read_text(), "# mine\n")
        self.assertEqual((self.sb.root / "versions.toml").read_text(), before)
        self.run_new(FakeNet(self.json, self.tar), force=True)
        self.run_new(FakeNet(self.json, self.tar), force=True)        # twice: entries replaced, not duplicated
        self.assertEqual((self.sb.root / "versions.toml").read_text().count("tool ="), 1)
        self.assertEqual((self.sb.root / "distros/ubuntu.toml").read_text().count("# tool ="), 1)

    def test_no_releases_falls_back_to_tags_and_meson(self):
        repo = f"{API}/repos/o/lib"
        json = {f"{repo}/tags?per_page=100": [{"name": "1.9.0"}, {"name": "1.10.0"}, {"name": "1.11.0-rc2"}],
                f"{repo}/contents/?ref=1.10.0": [{"name": "meson.build"}, {"name": "Makefile"}]}
        d, out = self.run_new(FakeNet(json), name="lib", url="https://github.com/o/lib.git")
        text = (self.sb.root / "deps/lib.toml").read_text()
        self.assertEqual(d.version, "1.10.0")
        self.assertEqual(tomllib.loads(text)["providers"], ["distro", "source"])
        self.assertIn('type = "meson"', text)
        self.assertNotIn("[binary]", text)
        self.assertIn("pkg-config modules", out)

    def test_non_github_uses_ls_remote(self):
        net = FakeNet({}, tags=["0.19.0", "0.20.2", "0.20.0"], tree=["meson.build", "README.md"])
        d, _ = self.run_new(net, name="wl", url="https://gitlab.freedesktop.org/wlroots/wlroots.git", dry_run=True)
        self.assertEqual((d.tag, d.build, d.tag_prefix), ("0.20.2", "meson", ""))
        self.assertEqual(net.urls, [])          # no GitHub API calls for other hosts

    def test_raw_binary_asset(self):
        repo = f"{API}/repos/o/kc"
        json = {f"{repo}/releases/latest": {"tag_name": "v2.0", "assets": [asset("kc-linux-amd64", "v2.0"),
                                                                          asset("kc-linux-arm64", "v2.0")]},
                f"{repo}/contents/?ref=v2.0": [{"name": "go.mod"}]}
        d, _ = self.run_new(FakeNet(json, self.tar), name="kc", url="https://github.com/o/kc")
        recipe = tomllib.loads((self.sb.root / "deps/kc.toml").read_text())
        self.assertEqual(recipe["binary"], {"url": f"{DL}/v{{version}}/kc-linux-{{goarch}}", "kind": "file", "bins": ["kc"]})
        self.assertFalse(any("aarch64" in c for c in d.check_me))

    def test_top_level_main_go_beats_cmd_dirs(self):
        # lazygit: main.go at the top, plus cmd/<helper tools>; the first guess picked cmd/author_colors_repo
        repo = f"{API}/repos/o/tool"
        self.json[f"{repo}/contents/?ref=v1.4.0"].append({"name": "main.go", "type": "file"})
        self.json[f"{repo}/contents/cmd?ref=v1.4.0"] = [{"name": "helper", "type": "dir"}]
        d, _ = self.run_new(FakeNet(self.json, self.tar), dry_run=True)
        self.assertEqual(d.go_main, ".")

    def test_arch_in_program_name_is_flagged(self):
        tar = make_tar(self.sb.dir / "k.tgz", {"./tool-linux_amd64": 0o755, "./LICENSE": 0o644})
        d, _ = self.run_new(FakeNet(self.json, tar), dry_run=True)
        self.assertEqual(d.cmd, "tool-linux_amd64")
        self.assertTrue(any("stage_hook" in c for c in d.check_me))

    def test_no_tags_is_a_clear_error(self):
        with self.assertRaisesRegex(LcError, "no release or version tag"):
            self.run_new(FakeNet({}, tags=[]), name="x", url="https://example.org/x.git")


if __name__ == "__main__":
    unittest.main()
