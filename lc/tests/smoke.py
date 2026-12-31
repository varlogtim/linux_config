#!/usr/bin/env python3
"""Hermetic engine test (port of the make-era test/engine-smoke.sh): toy git repos and a toy tarball,
fake $HOME, no network, no sudo, no distro packages. Needs: python3 >= 3.11, git, make.
Usage: tests/smoke.py   -> PASS lines; exits 1 at the first FAIL."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
T = Path(tempfile.mkdtemp(prefix="lc-smoke."))
HOME = T / "home"
LC = T / "lc"
GIT = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
MAKEFILE = """NAME := {name}
VER := $(shell cat VERSION)
install:
\tinstall -d $(DESTDIR)$(PREFIX)/bin
\tprintf '#!/bin/sh\\necho {name} $(VER)\\n' > $(DESTDIR)$(PREFIX)/bin/$(NAME); chmod +x $(DESTDIR)$(PREFIX)/bin/$(NAME)
"""


def sh(*cmd: str | Path, cwd: Path | None = None) -> None:
    subprocess.run(list(map(str, cmd)), cwd=cwd, check=True, stdout=subprocess.DEVNULL)


def mklib(name: str, *versions: str) -> None:
    d = T / "fix" / name
    d.mkdir(parents=True)
    sh("git", "init", "-q", cwd=d)
    (d / "Makefile").write_text(MAKEFILE.format(name=name))
    for v in versions:
        (d / "VERSION").write_text(v + "\n")
        sh(*GIT, "add", "-A", cwd=d)
        sh(*GIT, "commit", "-qm", v, cwd=d)
        sh("git", "tag", v, cwd=d)


def setup() -> str:
    HOME.mkdir(parents=True)
    shutil.copytree(ROOT, LC, ignore=shutil.ignore_patterns("__pycache__", ".git"))
    mklib("toylib", "1.5.0", "2.0.0")
    mklib("toyapp", "1.0.0", "1.1.0")
    tb = T / "fix" / "toybin-1.0"
    tb.mkdir(parents=True)
    (tb / "toybin").write_text("#!/bin/sh\necho toybin 1.0\n")
    (tb / "toybin").chmod(0o755)
    archive = T / "fix" / "toybin-1.0.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(tb, arcname="toybin-1.0")
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    deps = LC / "deps"
    (deps / "toylib.toml").write_text(f'min = "1.0"\nproviders = ["source"]\ncheck.cmd = "toylib"\n'
                                      f'[source]\nurl = "file://{T}/fix/toylib"\ntype = "make"\n')
    (deps / "toyapp.toml").write_text(f'providers = ["source"]\ncheck.cmd = "toyapp"\nrequires = ["toylib"]\n'
                                      f'[needs]\n"1.0" = ["toylib>=2,<3"]\n"1.1" = ["toylib>=1,<2"]\n'
                                      f'[source]\nurl = "file://{T}/fix/toyapp"\ntype = "make"\n')
    # shell variables in hooks must reach the shell intact (make-era regression: expanded twice)
    (deps / "toybin.toml").write_text(f'providers = ["binary"]\ncheck.cmd = "toybin"\n'
                                      'stage_hook = \'d="$DEST/share"; mkdir -p "$d" && echo hooked > "$d/toybin-hook"\'\n'
                                      f'[binary]\nurl = "file://{T}/fix/toybin-1.0.tar.gz"\nstrip = 1\ninto = "bin"\n')
    with (LC / "versions.toml").open("a") as f:
        f.write('toylib = "2.0.0"\ntoyapp = "1.0.0"\ntoybin = "1.0"\n')
    (LC / "hosts" / "ci.toml").write_text("[type_deps]\nmake = []   # the toy projects need no compiler or pkg-config\n")
    return sha


def set_sha(sha: str) -> None:
    text = (LC / "checksums.toml").read_text()
    lines = [l for l in text.splitlines() if not l.startswith("toybin.")]
    i = lines.index("[sha256]") + 1
    lines.insert(i, f'toybin."1.0".{os.uname().machine} = "{sha}"')
    (LC / "checksums.toml").write_text("\n".join(lines) + "\n")


def lc(*args: str, yes: bool = True, stdin: str = "") -> tuple[bool, str]:
    env = {**os.environ, "HOME": str(HOME), "NO_COLOR": "1", "YES": "1" if yes else "",
           "PATH": ":".join([str(HOME / ".local/bin")] + [p for p in os.environ["PATH"].split(":") if "/.local/bin" not in p])}
    for k in ("LOCAL", "OPT", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME"):
        env.pop(k, None)
    run = subprocess.run([sys.executable, str(LC / "lc"), *args, "HOST=ci", "DISTRO=ubuntu"],
                         capture_output=True, text=True, env=env, input=stdin)
    return run.returncode == 0, run.stdout + run.stderr


def run_tool(name: str) -> str:
    p = HOME / ".local/bin" / name
    if not p.exists():
        return "-"
    return subprocess.run([str(p)], capture_output=True, text=True).stdout.strip()


def active(app: str) -> str:
    link = HOME / ".local/opt" / app / "active"
    return os.readlink(link) if link.is_symlink() else "-"


def built(app: str, version: str) -> bool:
    return (HOME / ".local/opt" / app / version / ".lc/manifest").exists()


passed = 0


def check(cond: bool, what: str, out: str = "") -> None:
    global passed
    if not cond:
        print(out)
        print(f"FAIL {what}  (work dir {T})")
        sys.exit(1)
    passed += 1
    print(f"PASS {what}")


def main() -> None:
    sha = setup()
    set_sha(sha)

    # --- plan-then-confirm: nothing happens without a yes ----------------------------------------
    ok, out = lc("build", "toylib", yes=False)
    check(not ok and "Plan for: lc build toylib" in out and "Source builds:" in out and "cancelled" in out
          and not built("toylib", "2.0.0"), "build without YES and no terminal shows the plan and cancels", out)
    ok, out = lc("dep", "toyapp", "DRY_RUN=1", yes=False)
    check(ok and "toylib" in out and "toyapp" in out and "DRY_RUN=1" in out and active("toylib") == "-",
          "DRY_RUN=1 prints the whole tree (dep and its library) and changes nothing", out)
    ok, out = lc("build", "toylib", yes=False, stdin="n\n")
    check(not ok and "cancelled" in out and not built("toylib", "2.0.0"), "answering n cancels", out)

    # --- build never activates; install / use do ---------------------------------------------
    _, out = lc("build", "toylib")
    check(built("toylib", "2.0.0") and run_tool("toylib") == "-" and active("toylib") == "-"
          and "install-toylib VERSION=2.0.0" in out, "build writes opt/ and leaves the version inactive", out)
    _, out = lc("build", "toylib")
    check("already built" in out and active("toylib") == "-", "build of an existing tree is a no-op and does not activate", out)
    ok, out = lc("install", "toylib")
    check(ok and run_tool("toylib") == "toylib 2.0.0" and active("toylib") == "2.0.0", "install activates a built version", out)
    _, out = lc("build", "toylib", "VERSION=1.5.0")
    check(built("toylib", "1.5.0") and run_tool("toylib") == "toylib 2.0.0" and "install-toylib VERSION=1.5.0" in out,
          "build of a second version leaves the active one alone", out)
    _, out = lc("dep", "toylib", "TOYLIB_VERSION=1.5.0")
    check(run_tool("toylib") == "toylib 2.0.0" and "install-toylib VERSION=1.5.0" in out,
          "dep of a built version does not switch the active one; prints how to activate", out)
    lc("install", "toylib", "VERSION=1.5.0")
    check(run_tool("toylib") == "toylib 1.5.0", "install VERSION= activates that version (no rebuild)")
    lc("use", "toylib", "VERSION=2.0.0")
    check(run_tool("toylib") == "toylib 2.0.0", "use activates an already-built version")

    # --- dependants ---------------------------------------------------------------------------
    ok, out = lc("dep", "toyapp")
    check(ok and run_tool("toyapp") == "toyapp 1.0.0" and run_tool("toylib") == "toylib 2.0.0",
          "source build with a required dep (dep activates the first version)", out)
    check((HOME / ".local/opt/toylib/active").is_symlink() and (HOME / ".local/opt/toyapp/active").is_symlink(),
          "store layout (opt/<app>/<ver>, active symlink)")
    _, out = lc("dep", "toylib", "TOYLIB_VERSION=1.5.0", "REBUILD=1")
    check(built("toylib", "1.5.0") and run_tool("toylib") == "toylib 2.0.0", "second version coexists (rebuilt inactive)", out)
    ok, out = lc("use", "toylib", "VERSION=1.5.0")
    check(not ok and "declares toylib>=2,<3" in out, "use refuses a version that breaks an active dependant", out)
    ok, _ = lc("use", "toylib", "VERSION=2.0.0")
    check(ok and run_tool("toylib") == "toylib 2.0.0", "use / rollback without rebuild")
    ok, out = lc("uninstall", "toylib", "VERSION=2.0.0")
    check(not ok and "used by: toyapp 1.0.0" in out, "uninstall refuses while a dependant uses it", out)
    lc("uninstall", "toyapp")
    check(run_tool("toyapp") == "-" and not (HOME / ".local/opt/toyapp").exists(), "uninstall removes links and tree")

    lc("use", "toylib", "VERSION=1.5.0")
    ok, out = lc("dep", "toyapp")
    check(ok and run_tool("toylib") == "toylib 1.5.0" and run_tool("toyapp") == "toyapp 1.0.0" and built("toyapp", "1.0.0")
          and "will link toylib 2.0.0 (inactive)" in out,
          "new build links an in-range inactive lib without switching the active one", out)
    lc("uninstall", "toyapp")
    lc("uninstall", "toylib", "VERSION=2.0.0")
    ok, out = lc("dep", "toyapp", "TOYLIB_VERSION=1.5.0")
    check(not ok and "needs >=2" in out, "constraint blocks a mismatched build (clear message)", out)
    print("    | " + "\n    | ".join(out.strip().splitlines()))

    # --- two generations side by side ----------------------------------------------------------
    lc("install", "toylib", "VERSION=2.0.0")
    lc("install", "toyapp", "VERSION=1.0.0")
    check(run_tool("toylib") == "toylib 2.0.0" and run_tool("toyapp") == "toyapp 1.0.0", "current generation installed")
    lc("uninstall", "toylib", "VERSION=1.5.0")
    ok, out = lc("build", "toyapp", "VERSION=1.1.0")
    check(not ok and "needs toylib>=1,<2" in out and "Fix:" in out, "older generation is refused, with a fix hint", out)
    print("    | " + "\n    | ".join(out.strip().splitlines()))
    lc("build", "toylib", "VERSION=1.5.0")
    check(built("toylib", "1.5.0") and run_tool("toylib") == "toylib 2.0.0", "older lib built next to the newer one (inactive)")
    check(sorted(p.name for p in (HOME / ".local/opt/toylib").iterdir()) == ["1.5.0", "2.0.0", "active"], "both lib versions on disk")
    ok, out = lc("build", "toyapp", "VERSION=1.1.0")
    check(ok and built("toyapp", "1.1.0") and run_tool("toyapp") == "toyapp 1.0.0",
          "older-generation app builds against the inactive older lib; current app stays active", out)
    meta = (HOME / ".local/opt/toyapp/1.1.0/.lc/meta.json").read_text()
    check('"version": "1.5.0"' in meta, "meta.json records the exact lib version it was built with", meta)
    a, _ = lc("use", "toyapp", "VERSION=1.1.0")
    b, _ = lc("use", "toylib", "VERSION=1.5.0")
    check(a and b and run_tool("toyapp") == "toyapp 1.1.0" and run_tool("toylib") == "toylib 1.5.0",
          "switch to the older generation: dependant first, then lib")
    a, _ = lc("use", "toyapp", "VERSION=1.0.0")
    b, _ = lc("use", "toylib", "VERSION=2.0.0")
    check(a and b and run_tool("toyapp") == "toyapp 1.0.0" and run_tool("toylib") == "toylib 2.0.0",
          "switch generations back; no rebuild")
    _, out = lc("dep", "toylib", "TOYLIB_VERSION=1.5.0")
    check(run_tool("toylib") == "toylib 2.0.0" and "install-toylib VERSION=1.5.0" in out,
          "X_VERSION= on dep does not switch the active version; prints how to activate", out)
    ok, _ = lc("install", "toylib", "VERSION=1.5.0")
    check(not ok, "install also honours dependant constraints")

    # --- binary, hooks, checksums, local mirror, accept+warn ----------------------------------------
    lc("uninstall", "toyapp")
    lc("uninstall", "toylib")
    ok, out = lc("dep", "toybin")
    check(ok and run_tool("toybin") == "toybin 1.0", "binary provider (sha256 verified)", out)
    lc("uninstall", "toybin")
    lc("build", "toybin")
    check(built("toybin", "1.0") and run_tool("toybin") == "-", "binary build also stays inactive")
    ok, _ = lc("install", "toybin")
    check(ok and run_tool("toybin") == "toybin 1.0", "install of a binary provider")
    hook = HOME / ".local/opt/toybin/1.0/share/toybin-hook"
    check(hook.exists() and hook.read_text().strip() == "hooked", "stage_hook sees $DEST and its own shell vars")
    lc("uninstall", "toybin")
    shutil.rmtree(HOME / ".cache/linux_config/dl")
    set_sha("0" * 64)
    ok, out = lc("dep", "toybin")
    check(not ok and "sha256 mismatch" in out, "wrong sha256 rejected", out)
    set_sha(sha)
    lc("install", "toybin")
    ok, out = lc("pack", "toybin", f"LOCAL_MIRROR={T}/mirror")
    check(ok, "pack exports a tree", out)
    lc("uninstall", "toybin")
    ok, out = lc("dep", "toybin", "PROVIDERS_toybin=local", f"LOCAL_MIRROR={T}/mirror")
    check(ok and run_tool("toybin") == "toybin 1.0" and "via local" in out, "local-mirror provider", out)
    ok, out = lc("dep", "git")
    check(ok and "git" in out, "system-installed dep accepted", out)
    lc("uninstall", "toylib")
    (HOME / ".local/bin").mkdir(exist_ok=True)
    fake = HOME / "fakebin"
    fake.mkdir()
    (fake / "toylib").write_text("#!/bin/sh\necho toylib 9.0\n")
    (fake / "toylib").chmod(0o755)
    os.environ["PATH"] = f"{fake}:{os.environ['PATH']}"
    ok, out = lc("dep", "toylib")
    check(ok and "accepted from outside linux_config" in out and str(fake / "toylib") in out and "user:" in out,
          "accept + warn names where it came from", out)
    ok, out = lc("bogus")
    check(not ok and "unknown command" in out, "unknown command is an error", out)
    ok, out = lc("dep", "toylib", "TYPO=1")
    check(not ok and "unknown setting" in out, "unknown NAME=VALUE is an error", out)
    # --- login-tty / login-revert (print-only: never touches the machine's systemd) ----------------
    if shutil.which("systemctl"):
        state = HOME / ".local/state/linux_config/login-target"
        ok, out = lc("login-tty", "DRY_RUN=1")
        check(ok and "sudo systemctl set-default multi-user.target" in out and "DRY_RUN=1: nothing was changed" in out
              and not state.exists(), "login-tty DRY_RUN prints the command and changes nothing", out)
        ok, out = lc("login-revert", "DRY_RUN=1")
        check(ok and "falling back to graphical.target" in out,
              "login-revert DRY_RUN without saved state falls back to graphical.target with a warning", out)
    print(f"all {passed} engine checks passed (work dir {T})")
    shutil.rmtree(T, ignore_errors=True)


if __name__ == "__main__":
    main()
