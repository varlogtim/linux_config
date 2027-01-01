"""`lc <command> [names...] [NAME=VALUE...]`. The Makefile is a thin wrapper around this."""
from __future__ import annotations

import sys
from pathlib import Path

from .configs import Configs
from .engine import Engine
from . import login
from .envfile import write as write_env
from .log import LcError, fail_line
from .planner import confirm_plan

USAGE = """\
usage: lc <command> [name ...] [NAME=VALUE ...]

  Changing commands (dep, build, install, deps, group) print the whole plan first and ask
  "Proceed? [y/N]" (YES=1 skips it, DRY_RUN=1 only prints; no terminal and no YES = cancel).

  dep <x>...          make <x> available: accept an installed copy >= min (warns where it came from),
                      else the first provider that works. Activates only if nothing is active yet.
  build <x>           build the pin (or VERSION=v) into ~/.local/opt/<x>/<v>; never changes the active version
  install <x>         build if needed, then activate (honours active dependants' constraints)
  use <x> VERSION=v   activate an already-built version          uninstall <x> [VERSION=v]
  new <name> <git-url> [arch=pkg] [ubuntu=pkg] [FORCE=1] [DRY_RUN=1]
                      draft deps/<name>.toml from upstream (latest tag, build system, release asset + sha256)
  info|check|version|plan|toolpath <x>                                       read-only
  doctor              read-only report of every dep       plan [GROUP=g]    what each dep would use
  deps                resolve every dep                   group <g>  (or just: lc <g>)  resolve a group
  outdated [x...]     newer upstream release tags than the pins
  bootstrap [for='dep|group ...'] [groups='g ...'] [YES=1]  base + pending packages (asks first)
  bootstrap-print     the same, print only
  system-setup [step...] [YES=1]   root-only steps (PAM, udev, browser policy): shows each, asks, runs it with sudo
  system-setup-print [step...]     the same, print only (so does DRY_RUN=1)
  checksum <x>        print the line for checksums.toml   pack <x> LOCAL_MIRROR=dir
  env                 write ~/.config/linux_config/env.sh and friends
  configs [name...]   place config files                  config-status
  login-tty [DISABLE_DM=1] [YES=1] [DRY_RUN=1]    boot to a text login (multi-user.target) so sway starts from the TTY
  login-revert [YES=1] [DRY_RUN=1]                restore the default target saved by login-tty
  list [--groups]

settings: X_VERSION=v PROVIDERS_x="source distro" MIN_x=v PROFILE_<axis>=choice LOCAL_MIRROR=dir
flags:    REBUILD=1 FORCE=1 STRICT=1 YES=1 DRY_RUN=1 DISABLE_DM=1 VERSION=v HOST=h DISTRO=id GROUP=g for='...' groups='...'
precedence: command line > hosts/<host>.toml > distros/<id>.toml > versions.toml
"""

NEEDS_NAME = {"dep", "build", "install", "use", "uninstall", "info", "check", "version", "toolpath",
              "checksum", "pack", "pending"}


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)   # keep our lines in order with the tools we run
    root = root or Path(__file__).resolve().parent.parent
    if not args or args[0] in ("-h", "--help", "help"):
        print(USAGE, end="")
        return 0
    command, rest = args[0], args[1:]
    words = [a for a in rest if "=" in a and not a.startswith("-")]
    opts = [a for a in rest if a.startswith("-")]
    names = [a for a in rest if a not in words and a not in opts]
    try:
        engine = Engine(root, words)
        return run(engine, command, names, opts) or 0
    except LcError as e:
        fail_line(str(e))
        return 1
    except FileNotFoundError as e:
        fail_line(f"missing program or file: {e.filename} (run: make bootstrap)")
        return 1
    except KeyboardInterrupt:
        return 130


def _one(names: list[str], command: str) -> str:
    if len(names) != 1:
        raise LcError(f"usage: lc {command} <name>")
    return names[0]


def run(e: Engine, command: str, names: list[str], opts: list[str]) -> int | None:
    version = e.flags.version
    if command in NEEDS_NAME and not names:
        raise LcError(f"usage: lc {command} <name>")
    if command in e.groups and not names:          # `lc wayland-core` == `lc group wayland-core`
        command, names = "group", [command]
    match command:
        case "dep":
            members = e.expand(names)
            e.refuse_if_disabled([n for n in names if n not in e.groups])
            members = members if e.flags.force else e.drop_disabled(members)
            if confirm_plan(e, "dep", members):
                for n in members:
                    e.resolve(n)
        case "build":
            e.refuse_if_disabled(names)
            if confirm_plan(e, "build", [_one(names, command)], version):
                e.build(names[0], version)
        case "install":
            e.refuse_if_disabled(names)
            if confirm_plan(e, "install", [_one(names, command)], version):
                e.install(names[0], version)
        case "use":
            e.use(_one(names, command), version)
        case "uninstall":
            e.uninstall(_one(names, command), version)
        case "info":
            e.info(_one(names, command))
        case "check":
            print(e.check(_one(names, command)))
        case "version":
            print(e.version(_one(names, command)))
        case "toolpath":
            if (p := e.toolpath(_one(names, command))) is not None:
                print(p)
        case "pending":
            if (plan := e.pending(_one(names, command))) is not None:
                print(f"{names[0]} -> {plan.pending_text}")
        case "checksum":
            print(e.checksum(_one(names, command), version))
        case "pack":
            e.pack(_one(names, command), version)
        case "new":
            if len(names) != 2:
                raise LcError("usage: lc new <name> <git-url> [arch=pkg] [ubuntu=pkg] [FORCE=1] [DRY_RUN=1]")
            from .scaffold import new
            new(e.root, e.paths.cache, names[0], names[1], force=e.flags.force, dry_run=e.flags.dry_run,
                packages=e.flags.packages)
        case "doctor":
            e.doctor()
        case "plan":
            e.require_distro()
            e.plan(e.expand(names or ([e.flags.group] if e.flags.group else e.book.names)))
        case "deps" | "group":
            members = e.order(e.book.names if command == "deps" else e.expand([_one(names, command)]))
            members = members if e.flags.force else e.drop_disabled(members)
            if confirm_plan(e, "dep", members):
                for n in members:
                    e.resolve(n)
        case "outdated":
            wanted = names or e.flags.for_
            e.outdated(e.expand(wanted) if wanted else e.book.names)
        case "bootstrap" | "bootstrap-print":
            groups = e.flags.groups + [o.split("=", 1)[1] for o in opts if o.startswith("--group=")]
            targets = e.expand(e.flags.for_ or names) if (e.flags.for_ or names) else e.book.names
            e.bootstrap(targets, groups, print_only=command == "bootstrap-print" or "--print" in opts)
        case "login-tty":
            login.login_tty(e, disable_dm=e.flags.disable_dm, dry_run=e.flags.dry_run)
        case "login-revert":
            login.login_revert(e, dry_run=e.flags.dry_run)
        case "system-setup" | "system-setup-print":
            e.system_setup(names, print_only=command == "system-setup-print" or "--print" in opts)
        case "env":
            write_env(e.paths, e.distro.system_libexec, dry_run=e.flags.dry_run)
        case "configs" | "config-status":
            facts = {"LOCAL": str(e.paths.local), "HOST": e.host, "DISTRO": e.distro.id,
                     "CONFIG_HOME": str(e.paths.config_home), "PORTAL_LIBEXEC": e.distro.system_libexec}
            cfg = Configs(e.root, e.config_source_root(), e.paths, e.settings.config, facts)
            if command == "configs":
                write_env(e.paths, e.distro.system_libexec, dry_run=e.flags.dry_run)
                cfg.apply(names, dry_run=e.flags.dry_run)
            else:
                cfg.status()
        case "list":
            if "--groups" in opts:
                for g, members in e.groups.items():
                    print(f"{g}: {' '.join(members)}")
            else:
                print("deps:   " + " ".join(e.book.names))
                print("groups: " + " ".join(e.groups))
        case _:
            raise LcError(f"unknown command {command!r} (lc help)")
    return None


if __name__ == "__main__":
    sys.exit(main())
