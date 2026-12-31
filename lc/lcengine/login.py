"""`lc login-tty` / `lc login-revert`: boot to a text login (multi-user.target) so sway can be started from the
TTY instead of a graphical display manager such as Ubuntu's GDM, and put the previous default back.

Both commands only change what the *next* boot does (`systemctl set-default`, never `isolate`). They print the
exact commands, ask first (YES=1 skips), and have a print-only mode (DRY_RUN=1). The previous default target and
whether we disabled the display manager are remembered in <state>/login-target so revert is exact.
"""
from __future__ import annotations

import re
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .confirm import confirm
from .log import LcError, ok, say, warn

if TYPE_CHECKING:
    from .engine import Engine

TTY_TARGET = "multi-user.target"
FALLBACK_TARGET = "graphical.target"
_TARGET = re.compile(r"^[A-Za-z0-9_.@-]+[.]target$")
_UNIT = re.compile(r"^[A-Za-z0-9_.@-]*$")

SWAY_FROM_TTY = ("Note: this only stops the graphical login. To get into sway from the text login, type `sway` after "
                 "logging in (your repo has sway_start.sh, which sets XDG_CURRENT_DESKTOP and EGL_PLATFORM first; "
                 "it has no TTY autostart), or add one, e.g. in ~/.bash_profile:\n"
                 '  [ -z "$WAYLAND_DISPLAY" ] && [ "$(tty)" = /dev/tty1 ] && exec ~/path/to/sway_start.sh')


@dataclass
class Saved:
    previous: str                          # "" = unknown (login-tty found multi-user.target already set)
    display_manager_disabled: str = ""     # the DM service login-tty disabled (re-enabled by revert)


def _state_file(engine: "Engine") -> Path:
    return engine.paths.state / "login-target"


def _read_saved(path: Path) -> Saved | None:
    if not path.exists():
        return None
    data = tomllib.loads(path.read_text())
    previous = str(data.get("previous", ""))
    disabled = str(data.get("display_manager_disabled", ""))
    if previous and not _TARGET.match(previous):
        raise LcError(f"{path}: previous = {previous!r} is not a target (delete the file to forget it)")
    if not _UNIT.match(disabled):
        raise LcError(f"{path}: display_manager_disabled = {disabled!r} is not a service name")
    return Saved(previous, disabled)


def _write_saved(path: Path, saved: Saved) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "# written by `lc login-tty`; `lc login-revert` restores it and removes this file\n"
    if saved.previous:
        text += f'previous = "{saved.previous}"\n'
    if saved.display_manager_disabled:
        text += f'display_manager_disabled = "{saved.display_manager_disabled}"\n'
    path.write_text(text)


def _systemctl(*args: str) -> str:
    try:
        run = subprocess.run(["systemctl", *args], capture_output=True, text=True)
    except FileNotFoundError:
        raise LcError("systemctl not found: this machine does not run systemd") from None
    if run.returncode != 0:
        raise LcError(f"systemctl {' '.join(args)} failed: {run.stderr.strip() or run.stdout.strip()}")
    return run.stdout.strip()


def current_default() -> str:
    target = _systemctl("get-default")
    if not _TARGET.match(target):
        raise LcError(f"systemctl get-default returned {target!r}, not a target")
    return target


def _dm_enabled(dm: str) -> bool | None:
    """True/False from `systemctl is-enabled`; None if the unit does not exist."""
    run = subprocess.run(["systemctl", "is-enabled", dm], capture_output=True, text=True)
    state = run.stdout.strip()
    if state in ("enabled", "enabled-runtime", "alias", "static", "indirect", "generated"):
        return True
    if state == "disabled":
        return False
    return None


def _confirm_and_run(engine: "Engine", commands: list[list[str]], *, dry_run: bool) -> bool:
    say("Will run (needs root):")
    for cmd in commands:
        say("  " + " ".join(cmd))
    if dry_run:
        say("DRY_RUN=1: nothing was changed")
        return False
    confirm(engine.flags.yes)
    for cmd in commands:
        try:
            rc = subprocess.run(cmd).returncode
        except FileNotFoundError:
            raise LcError(f"missing program: {cmd[0]}") from None
        if rc != 0:
            raise LcError(f"{' '.join(cmd)} failed (exit {rc})")
    return True


def _next_boot_note(set_default_cmds: list[list[str]], target: str) -> str:
    note = f"default target for the next boot: {target}. Takes effect at the next boot; nothing changes now."
    if set_default_cmds:
        note += (f" To switch now: sudo systemctl isolate {target}"
                 + (" (stops the graphical session)" if target == TTY_TARGET else "") + ".")
    return note


def login_tty(engine: "Engine", *, disable_dm: bool, dry_run: bool) -> None:
    path = _state_file(engine)
    saved = _read_saved(path)
    current = current_default()
    dm = engine.distro.display_manager

    commands: list[list[str]] = []
    if current == TTY_TARGET:
        ok(f"default target is already {TTY_TARGET}"
           + (f" (it was {saved.previous} before `lc login-tty`; `lc login-revert` restores it)" if saved and saved.previous
              else ""))
    else:
        commands.append(["sudo", "systemctl", "set-default", TTY_TARGET])

    dm_to_disable = ""
    if disable_dm:
        if not dm:
            warn(f"DISABLE_DM=1, but distros/{engine.distro.id}.toml names no display_manager; not touching one")
        else:
            enabled = _dm_enabled(dm)
            if enabled is None:
                warn(f"DISABLE_DM=1, but the service {dm}.service is not installed; not touching it")
            elif not enabled:
                say(f"{dm}.service is already disabled")
            else:
                commands.append(["sudo", "systemctl", "disable", f"{dm}.service"])
                dm_to_disable = dm

    previous = saved.previous if saved else ("" if current == TTY_TARGET else current)
    if commands:
        if saved:
            say(f"current default: {current}; previous default (already saved in {path}): "
                + (saved.previous or f"unknown, login-revert will use {FALLBACK_TARGET}"))
        elif previous:
            say(f"current default: {current}; {'would be saved' if dry_run else 'saving it'} in {path} for login-revert")
    if commands and _confirm_and_run(engine, commands, dry_run=dry_run):
        _write_saved(path, Saved(previous, dm_to_disable or (saved.display_manager_disabled if saved else "")))
        ok(_next_boot_note([c for c in commands if "set-default" in c], TTY_TARGET))
        say("Undo with: lc login-revert")
    say(SWAY_FROM_TTY)


def login_revert(engine: "Engine", *, dry_run: bool) -> None:
    path = _state_file(engine)
    saved = _read_saved(path)
    if saved is None:
        warn(f"no saved login target ({path} does not exist): falling back to {FALLBACK_TARGET}")
    elif not saved.previous:
        warn(f"{path} does not record a previous target (the default was already {TTY_TARGET} when login-tty ran): "
             f"falling back to {FALLBACK_TARGET}")
    target = saved.previous if saved and saved.previous else FALLBACK_TARGET
    current = current_default()
    commands: list[list[str]] = []
    if current == target:
        ok(f"default target is already {target}")
    else:
        commands.append(["sudo", "systemctl", "set-default", target])
    if saved and saved.display_manager_disabled:
        commands.append(["sudo", "systemctl", "enable", f"{saved.display_manager_disabled}.service"])
    if commands and _confirm_and_run(engine, commands, dry_run=dry_run):
        ok(_next_boot_note([c for c in commands if "set-default" in c], target))
    if dry_run:
        return
    if path.exists():
        path.unlink()
        say(f"removed {path}")
