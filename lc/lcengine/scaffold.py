"""`lc new <name> <git-url>`: write a first draft of deps/<name>.toml from what upstream publishes.

What it looks at (stdlib only: urllib + git):
  * the latest release tag: GitHub API (unauthenticated, or $GITHUB_TOKEN), else `git ls-remote --tags`;
  * top-level files at that tag -> the build system (meson / cmake / cargo / go / autotools / make);
  * release assets for linux + x86_64/amd64 (and whether an aarch64/arm64 one exists) -> a [binary] section
    with {version}/{arch}/{goarch} placeholders; the asset is downloaded once for its sha256 and layout.
It writes the recipe, the pin (versions.toml), the sha256 (checksums.toml) and distro package names only when
given (arch=pkg ubuntu=pkg; otherwise commented placeholders), then prints what it guessed.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .fetch import download, sha256_of
from .log import LcError, ok, say, warn
from .versions import Version

API = "https://api.github.com"
BUILD_FILES = [            # first match wins (meson projects often ship a Makefile wrapper too)
    ("meson.build", "meson"), ("CMakeLists.txt", "cmake"), ("Cargo.toml", "cargo"), ("go.mod", "go"),
    ("configure.ac", "autotools"), ("autogen.sh", "autotools"), ("configure", "autotools"), ("Makefile", "make"),
]
_PRE = re.compile(r"(rc|alpha|beta|pre|dev|nightly|snapshot)", re.I)
_TAG = re.compile(r"^(?P<prefix>.*?)(?P<ver>\d+(?:\.\d+)*)$")
_X86 = ("x86_64", "amd64", "x64")
_ARM = ("aarch64", "arm64")
_JUNK = re.compile(r"\.(sha256|sha512|sha256sum|md5|sig|asc|pem|sbom|json|txt|deb|rpm|apk|pkg\.tar\.zst|msi|exe|dmg|AppImage)$"
                   r"|checksums|sbom|\.d\.ts$", re.I)


# ---- network (one small seam so tests can replace it) --------------------------------------------
class Net:
    def get_json(self, url: str) -> Any:
        headers = {"User-Agent": "linux_config-lc", "Accept": "application/vnd.github+json"}
        if token := os.environ.get("GITHUB_TOKEN"):
            headers["Authorization"] = f"Bearer {token}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code in (403, 429):
                raise LcError(f"GitHub API refused ({e.code}, rate limit?): {url}. Set GITHUB_TOKEN=... and retry") from None
            raise LcError(f"GitHub API error {e.code}: {url}") from None
        except OSError as e:
            raise LcError(f"cannot reach {url}: {e}") from None

    def download(self, url: str, dest: Path) -> Path:
        return download(url, dest)

    def ls_remote_tags(self, url: str) -> list[str]:
        run = subprocess.run(["git", "ls-remote", "--tags", "--refs", url], capture_output=True, text=True, timeout=120)
        if run.returncode != 0:
            raise LcError(f"git ls-remote failed for {url}: {run.stderr.strip()}")
        return [line.rsplit("refs/tags/", 1)[-1] for line in run.stdout.splitlines() if "refs/tags/" in line]

    def tree(self, url: str, tag: str) -> list[str]:
        """Top-level names at `tag` for any git host (blobless shallow clone, no checkout)."""
        with tempfile.TemporaryDirectory() as tmp:
            run = subprocess.run(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout",
                                  "--branch", tag, url, tmp], capture_output=True, text=True, timeout=300)
            if run.returncode != 0:
                return []
            out = subprocess.run(["git", "-C", tmp, "ls-tree", "--name-only", "HEAD"], capture_output=True, text=True)
            return out.stdout.split()


# ---- guessing ------------------------------------------------------------------------------------
@dataclass
class Draft:
    name: str
    url: str
    tag: str = ""
    version: str = ""
    tag_prefix: str = ""
    build: str | None = None
    go_main: str = "."
    asset: dict[str, str] | None = None        # name, url (for x86_64)
    url_template: str = ""
    arm_asset: str | None = None
    kind: str = "tar"
    strip: int = 0
    into: str = "."
    bins: list[str] = field(default_factory=list)
    sha256: str = ""
    cmd: str = ""
    guessed: list[str] = field(default_factory=list)
    check_me: list[str] = field(default_factory=list)


def github_repo(url: str) -> tuple[str, str] | None:
    m = re.match(r"^(?:https?://|git@|ssh://git@)(?:www\.)?github\.com[:/]([^/]+)/([^/#?]+?)(?:\.git)?/?$", url)
    return (m.group(1), m.group(2)) if m else None


def split_tag(tag: str) -> tuple[str, str] | None:
    m = _TAG.match(tag)
    return (m.group("prefix"), m.group("ver")) if m else None


def newest(tags: list[str]) -> str | None:
    cands = [(Version.parse(sv[1]), t) for t in tags if not _PRE.search(t) and (sv := split_tag(t))]
    if not cands:
        return None
    # the most common prefix wins (repos with "v1.2" and odd "foo-0.1" tags), then the highest version
    prefixes = [split_tag(t)[0] for _, t in cands]                       # type: ignore[index]
    common = max(set(prefixes), key=prefixes.count)
    return max((c for c in cands if split_tag(c[1])[0] == common), key=lambda c: c[0])[1]   # type: ignore[index]


def pick_asset(assets: list[dict[str, str]], arch: tuple[str, ...]) -> dict[str, str] | None:
    def score(a: dict[str, str]) -> tuple[int, ...]:
        n = a["name"].lower()
        return (("musl" in n) + ("static" in n),                          # portable across distros
                n.endswith((".tar.gz", ".tgz")) * 3 + n.endswith((".tar.xz", ".tar.bz2", ".tar.zst")) * 2
                + n.endswith(".zip"), -len(n))
    hits = [a for a in assets if "linux" in a["name"].lower() and not _JUNK.search(a["name"])
            and any(re.search(rf"(?<![a-z0-9]){x}(?![a-z0-9])", a["name"].lower()) for x in arch)]
    return max(hits, key=score) if hits else None


def template(url: str, version: str) -> str:
    t = url.replace(version, "{version}")
    t = re.sub(r"(?<![A-Za-z0-9])x86_64(?![A-Za-z0-9])", "{arch}", t)
    return re.sub(r"(?<![A-Za-z0-9])amd64(?![A-Za-z0-9])", "{goarch}", t)


def archive_kind(name: str) -> str:
    n = name.lower()
    if n.endswith(".zip"):
        return "zip"
    if re.search(r"\.(tar(\.(gz|xz|bz2|zst))?|tgz|tbz2?|txz)$", n):
        return "tar"
    return "file"


def layout(path: Path, kind: str) -> tuple[int, str, list[str]]:
    """(strip, into, bins) for an archive: one top dir -> strip 1; a bin/ dir -> keep the tree; else pick the
    executables (bins)."""
    entries: list[tuple[str, bool, bool]] = []        # name, is_dir, executable
    if kind == "zip":
        with zipfile.ZipFile(path) as z:
            for i in z.infolist():
                entries.append((i.filename.rstrip("/"), i.is_dir(), bool((i.external_attr >> 16) & 0o111)))
    else:
        with tarfile.open(path) as t:
            for m in t.getmembers():
                entries.append((m.name.removeprefix("./").rstrip("/"), m.isdir(), m.isfile() and bool(m.mode & 0o111)))
    entries = [e for e in entries if e[0] and e[0] != "."]
    tops = {e[0].split("/", 1)[0] for e in entries}
    strip = 1 if len(tops) == 1 and any("/" in e[0] for e in entries) else 0
    rel = [("/".join(e[0].split("/")[strip:]), e[1], e[2]) for e in entries]
    rel = [r for r in rel if r[0]]
    if any(r[0] == "bin" or r[0].startswith("bin/") for r in rel):
        return strip, ".", []
    bins = [r[0] for r in rel if r[2] and not r[1] and not re.search(r"\.(sh|bash|zsh|fish|ps1|so[.\d]*)$|completion", r[0])]
    return strip, ".", bins


class Scaffolder:
    def __init__(self, root: Path, cache: Path, net: Net | None = None):
        self.root, self.cache, self.net = root, cache, net or Net()

    def guess(self, name: str, url: str) -> Draft:
        d = Draft(name, url)
        gh = github_repo(url)
        assets: list[dict[str, str]] = []
        top: list[str] = []
        if gh:
            owner, repo = gh
            d.url = f"https://github.com/{owner}/{repo}"
            rel = self.net.get_json(f"{API}/repos/{owner}/{repo}/releases/latest")
            if rel and rel.get("tag_name"):
                d.tag = rel["tag_name"]
                assets = [{"name": a["name"], "url": a["browser_download_url"]} for a in rel.get("assets", [])]
                d.guessed.append(f"tag {d.tag}: the latest GitHub release")
            else:
                tags = [t["name"] for t in (self.net.get_json(f"{API}/repos/{owner}/{repo}/tags?per_page=100") or [])]
                d.tag = newest(tags) or ""
                if d.tag:
                    d.guessed.append(f"tag {d.tag}: highest version tag (no GitHub releases)")
            if d.tag:
                listing = self.net.get_json(f"{API}/repos/{owner}/{repo}/contents/?ref={d.tag}") or []
                top = [e["name"] for e in listing if isinstance(e, dict)]
                if "go.mod" in top and "cmd" in top and "main.go" not in top:   # a top-level main.go wins
                    sub = self.net.get_json(f"{API}/repos/{owner}/{repo}/contents/cmd?ref={d.tag}") or []
                    dirs = [e["name"] for e in sub if isinstance(e, dict) and e.get("type") == "dir"]
                    if dirs:
                        d.go_main = f"./cmd/{name if name in dirs else dirs[0]}"
                        if name not in dirs and len(dirs) > 1:
                            d.check_me.append(f"go main package: picked {d.go_main} out of cmd/{{{','.join(dirs)}}}")
        else:
            d.tag = newest(self.net.ls_remote_tags(url)) or ""
            if d.tag:
                d.guessed.append(f"tag {d.tag}: highest version tag from git ls-remote")
                top = self.net.tree(url, d.tag)
        if not d.tag:
            raise LcError(f"{url}: no release or version tag found. Pin a commit by hand: "
                          f'{name} = {{ version = "0.0.0-git<short>", ref = "<commit>" }} in versions.toml')
        parts = split_tag(d.tag)
        if not parts:
            raise LcError(f"{url}: cannot read a version out of tag {d.tag!r}; write the recipe by hand")
        d.tag_prefix, d.version = parts
        if d.tag_prefix:
            d.guessed.append(f"tag_prefix {d.tag_prefix!r}")
        d.build = next((b for f, b in BUILD_FILES if f in top), None)
        if d.build:
            d.guessed.append(f"build type {d.build} (found {next(f for f, b in BUILD_FILES if f in top)} at {d.tag})")
            if d.build == "go" and d.go_main != ".":
                d.guessed.append(f"go main package {d.go_main}")
        else:
            d.check_me.append(f"no known build file at {d.tag} (top level: {' '.join(top[:12]) or '?'}); no [source] section")
        d.asset = pick_asset(assets, _X86)
        if d.asset:
            d.url_template = template(d.asset["url"], d.version)
            if d.version not in d.asset["url"]:
                d.check_me.append(f"asset URL has no version in it ({d.asset['url']}); it will not follow pin bumps")
            arm = pick_asset(assets, _ARM)
            d.arm_asset = arm["name"] if arm else None
            for archname, goarch in (("aarch64", "arm64"),):
                want = d.url_template.replace("{version}", d.version).replace("{arch}", archname).replace("{goarch}", goarch)
                if not any(a["url"] == want for a in assets):
                    d.check_me.append(f"the URL template does not yield an existing {archname} asset"
                                      + (f" (upstream has {d.arm_asset})" if d.arm_asset else " (none published)"))
            d.kind = archive_kind(d.asset["name"])
            f = self.net.download(d.asset["url"], self.cache / f"lc-new-{name}-{d.version}-{d.asset['name']}")
            d.sha256 = sha256_of(f)
            if d.kind == "file":
                d.bins = [name]
            else:
                d.strip, d.into, d.bins = layout(f, d.kind)
            d.guessed.append(f"binary asset {d.asset['name']} ({d.kind}, strip {d.strip}"
                             + (f", bins {' '.join(d.bins)}" if d.bins else ", whole tree (has bin/)") + ")")
        elif assets:
            d.check_me.append("release has assets but none for linux x86_64: " + ", ".join(a["name"] for a in assets[:8]))
        names = [Path(b).name for b in d.bins]
        d.cmd = name if (not names or name in names) else names[0]
        if re.search(r"x86_64|amd64|linux", d.cmd):
            d.check_me.append(f"the program inside the archive is called {d.cmd!r} (arch in its name): rename it in a "
                              f"stage_hook and fix check.cmd")
        if not d.asset:
            d.check_me.append(f"check.cmd is the recipe name {d.cmd!r}: make sure the installed program is called that")
        d.guessed.append(f"check.cmd {d.cmd!r} with `{d.cmd} --version`")
        d.check_me.append("min: set the oldest version your config needs (left unset = any version is accepted)")
        if d.kind != "file" and len(d.bins) > 1:
            d.check_me.append(f"bins lists every executable in the archive ({' '.join(d.bins)}); trim it")
        if d.build in ("meson", "cmake", "autotools", "make"):
            d.check_me.append("source: list pkg-config modules (pkgconfig = [...]) and their bootstrap groups")
        return d

    # ---- writing -------------------------------------------------------------------------------
    @staticmethod
    def recipe_text(d: Draft) -> str:
        providers = (["binary"] if d.asset else []) + ["distro"] + (["source"] if d.build else [])
        lines = [f'description = "{d.name} (lc new from {d.url} at {d.tag}; reviewed: no)"',
                 '# min = ""            # oldest version your config works with; unset = accept any installed copy',
                 f"providers = {json.dumps(providers)}",
                 f'check = {{ cmd = "{d.cmd}", version_cmd = "{d.cmd} --version" }}']
        if d.asset:
            lines += ["", "[binary]", f'url = "{d.url_template}"']
            if d.kind != "tar":
                lines.append(f'kind = "{d.kind}"')
            if d.strip:
                lines.append(f"strip = {d.strip}")
            if d.bins:
                lines.append(f"bins = {json.dumps(d.bins)}")
        if d.build:
            lines += ["", "[source]", f'url = "{d.url}"', f'type = "{d.build}"']
            if d.tag_prefix:
                lines.append(f'tag_prefix = "{d.tag_prefix}"')
            if d.build == "go":
                lines.append(f'opts = ["{d.go_main}"]')
            elif d.build in ("meson", "cmake", "autotools", "make"):
                lines += ["# opts = []            # e.g. -Dman-pages=disabled", "# pkgconfig = []       # modules the build needs",
                          "# groups = []          # bootstrap groups (distros/<id>.toml) that provide them"]
        return "\n".join(lines) + "\n"

    def write(self, d: Draft, *, force: bool, dry_run: bool, packages: dict[str, str]) -> None:
        recipe = self.root / "deps" / f"{d.name}.toml"
        text = self.recipe_text(d)
        if recipe.exists() and not force and not dry_run:
            raise LcError(f"{recipe} exists (FORCE=1 overwrites it)")
        print(f"# deps/{d.name}.toml" + (" (DRY_RUN=1: not written)" if dry_run else ""))
        print(text)
        edits = [("versions.toml", "versions", d.name, f'{d.name} = "{d.version}"')]
        if d.sha256:
            from .recipe import ARCH
            edits.append(("checksums.toml", "sha256", f'{d.name}."{d.version}".{ARCH}',
                          f'{d.name}."{d.version}".{ARCH} = "{d.sha256}"'))
        for distro in ("arch", "ubuntu"):
            path = self.root / "distros" / f"{distro}.toml"
            have = path.exists() and re.search(rf"^{re.escape(d.name)}\s*=", path.read_text(), re.M)
            if pkg := packages.get(distro):
                edits.append((f"distros/{distro}.toml", "packages", d.name, f'{d.name} = "{pkg}"'))
            elif not have:
                edits.append((f"distros/{distro}.toml", "packages", f"# {d.name} =",
                              f'# {d.name} = ""     # lc new: the {distro} package name, if any'))
                d.check_me.append(f"distros/{distro}.toml: fill in the package name (or leave it commented)")
        for rel, table, key, line in edits:
            print(f"# {rel} [{table}]: {line}")
            if not dry_run:
                if not key.startswith("#"):        # a real entry replaces the commented placeholder
                    drop_line(self.root / rel, f"# {key} =")
                set_line(self.root / rel, table, key, line)
        if not dry_run:
            recipe.write_text(text)
            ok(f"wrote deps/{d.name}.toml (pin {d.version}{', sha256 recorded' if d.sha256 else ''})")
        say("guessed:")
        for g in d.guessed:
            say(f"  - {g}")
        warn("check by hand:")
        for c in d.check_me:
            say(f"  - {c}")
        say(f"then: lc plan {d.name} && lc build {d.name}   (add it to a group in groups.toml)")


def drop_line(path: Path, prefix: str) -> None:
    if path.exists():
        lines = path.read_text().splitlines()
        kept = [l for l in lines if not l.startswith(prefix)]
        if kept != lines:
            path.write_text("\n".join(kept) + "\n")


def set_line(path: Path, table: str, key: str, line: str) -> None:
    """Put `line` in [table] of a TOML file: replace the entry for `key`, else append it at the table's end.
    Text-level on purpose (keeps the comments); the result is re-parsed to be sure it is still valid TOML."""
    import tomllib
    lines = path.read_text().splitlines() if path.exists() else []
    start = next((i for i, l in enumerate(lines) if re.match(rf"^\[{re.escape(table)}\]\s*(#.*)?$", l)), None)
    if start is None:
        lines += ["", f"[{table}]", line]
    else:
        end = next((i for i in range(start + 1, len(lines)) if re.match(r"^\[", lines[i])), len(lines))
        pat = re.compile(rf"^{re.escape(key)}\s*=" if not key.startswith("#") else rf"^{re.escape(key)}")
        hit = next((i for i in range(start + 1, end) if pat.match(lines[i])), None)
        if hit is not None:
            lines[hit] = line
        else:
            # skip back over blank lines, and over a comment block that introduces the next table
            last = end
            while end > start + 1 and (not lines[end - 1].strip() or (last < len(lines) and lines[end - 1].startswith("#"))):
                end -= 1
            lines.insert(end, line)
    text = "\n".join(lines) + "\n"
    tomllib.loads(text)
    path.write_text(text)


def new(engine_root: Path, cache: Path, name: str, url: str, *, force: bool, dry_run: bool,
        packages: dict[str, str], net: Net | None = None) -> Draft:
    if not re.match(r"^[a-z0-9][a-z0-9_.+-]*$", name):
        raise LcError(f"bad recipe name {name!r} (lowercase letters, digits, - _ . +)")
    if (engine_root / "deps" / f"{name}.toml").exists() and not force and not dry_run:
        raise LcError(f"deps/{name}.toml exists (FORCE=1 overwrites it)")
    s = Scaffolder(engine_root, cache, net)
    d = s.guess(name, url)
    s.write(d, force=force, dry_run=dry_run, packages=packages)
    return d
