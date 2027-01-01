"""The engine: detect, accept-or-provide, build, activate. No distro or app names appear here.

Rules the user chose (and the tests hold us to):
  * an installed copy at or above MIN is accepted from anywhere, with a WARN naming where it came from;
  * `build` never changes the active version; `install` and `use` do; `dep` activates only if nothing is active;
  * `uninstall` refuses while an installed dependant was built against that version;
  * sudo runs only after an explicit yes (or YES=1): bootstrap, the plan step, login-tty;
  * REBUILD / FORCE apply to the dep you named, never to its tools or libraries.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import distro as distro_mod
from .builders import TYPE_DEPS
from .confirm import confirm
from .fetch import download, sha256_of
from .hooks import HookContext, run_post, run_stage
from .log import LcError, ok, say, warn
from .providers import REGISTRY, Plan, Provider, Readiness, load_plugins
from .recipe import ARCH, Recipe, RecipeBook
from .settings import CommandLine, assemble
from .store import BuiltAgainst, Meta, Paths, Store, activate_hint
from .tomlfile import load
from .versions import Constraint, Version, extract, normalize


@dataclass(frozen=True)
class Found:
    version: str | None      # None: present, but no parseable version (GUI tools that need a display)
    path: str
    origin: str


class Engine:
    def __init__(self, root: Path, words: list[str], *, paths: Paths | None = None):
        self.root = root
        self.book = RecipeBook(root / "deps")
        self.cli = CommandLine.parse(words, self.book.names)
        self.flags = self.cli.flags
        if os.environ.get("YES", "") not in ("", "0", "no", "false"):   # `YES=1 make bootstrap` works too
            self.flags.yes = True
        self.unknown_distro: str | None = None
        if self.flags.distro:
            distro_id, version_id, note = self.flags.distro, "0", None
            if not (root / "distros" / f"{distro_id}.toml").exists():
                self.unknown_distro = f"unknown distro {distro_id!r} (DISTRO=): no distros/{distro_id}.toml"
                distro_id = "unknown"
        else:
            try:
                distro_id, version_id, note = distro_mod.detect(root / "distros")
            except LcError as e:          # list / help / configs still work; package-manager commands fail later
                distro_id, version_id, note = "unknown", "0", None
                self.unknown_distro = str(e)
        self.host = self.flags.host or os.environ.get("HOST") or socket.gethostname().split(".")[0]
        self.settings = assemble(root, distro_id, self.host, self.cli)
        self.distro = distro_mod.Distro.from_table(distro_id, version_id, note, self.settings.distro_table)
        self.distro.unknown = self.unknown_distro
        if self.unknown_distro and isinstance(self.distro.pm, distro_mod.UnknownPackageManager):
            self.distro.pm.message = self.unknown_distro
        self.paths = paths or Paths.from_env()
        self.store = Store(self.paths)
        groups = load(root / "groups.toml", required=False).get("groups", {})
        self.groups: dict[str, list[str]] = {g: list(m) for g, m in groups.items()}
        if (root / "plugins").is_dir():
            load_plugins(root / "plugins")
        for d in (self.paths.state, self.paths.cache):
            d.mkdir(parents=True, exist_ok=True)

    # ---- recipes -----------------------------------------------------------------------------
    def recipe(self, name: str, *, min_override: str | None = None, version: str | None = None) -> Recipe:
        return self.book.get(name, self.settings, min_override=min_override, pin_override=version)

    def type_deps(self, build_type: str) -> list[str]:
        return list(self.settings.type_deps.get(build_type, TYPE_DEPS.get(build_type, [])))

    def expand(self, names: list[str]) -> list[str]:
        """Group names become their members; everything else must be a dep."""
        out: list[str] = []
        for n in names:
            for m in self.groups.get(n, [n]):
                if m not in self.book.raw:
                    raise LcError(f"unknown dep or group {m!r}")
                if m not in out:
                    out.append(m)
        return out

    def disabled_reason(self, name: str) -> str | None:
        """Why `name` is switched off: `[deps.<name>] enabled = false` (host/distro file) or SKIP='...'."""
        if name in self.flags.skip:
            return "listed in SKIP"
        if self.settings.deps.get(name, {}).get("enabled") is False:
            return f"enabled = false for {name} in the settings layers (hosts/{self.host}.toml?)"
        return None

    def drop_disabled(self, names: list[str]) -> list[str]:
        """Group runs and `deps`: leave disabled deps out, with a one-line note each."""
        keep = []
        for n in names:
            if (why := self.disabled_reason(n)) is not None:
                say(f"skip {n}: disabled ({why}); FORCE=1 includes it")
            else:
                keep.append(n)
        return keep

    def refuse_if_disabled(self, names: list[str]) -> None:
        """A dep named directly: refuse while it is disabled, unless FORCE=1."""
        for n in names:
            if (why := self.disabled_reason(n)) is not None and not self.flags.force:
                raise LcError(f"{n} is disabled ({why}). FORCE=1 does it anyway")

    def config_source_root(self) -> Path:
        """Where configs.toml `src` paths are relative to: CONFIG_SRC, [settings] config_src, else the repo
        root (the parent of lc/, which lives in <repo>/lc)."""
        value = self.flags.config_src or self.settings.config_src
        if value:
            p = Path(value).expanduser()
            return p if p.is_absolute() else (self.root / p).resolve()
        return self.root.parent

    def cache_file(self, recipe: Recipe, url_or_name: str) -> Path:
        """Downloads are cached per app and version: asset names like Hack.zip carry no version."""
        return self.paths.cache / "dl" / f"{recipe.name}-{recipe.version}-{Path(url_or_name).name}"

    # ---- detection ---------------------------------------------------------------------------
    def _env(self) -> dict[str, str]:
        local = self.paths.local
        return {**os.environ,
                "PATH": f"{local / 'bin'}:{os.environ.get('PATH', '')}",
                "PKG_CONFIG_PATH": f"{local / 'lib/pkgconfig'}:{local / 'share/pkgconfig'}:{os.environ.get('PKG_CONFIG_PATH', '')}"}

    def _sh(self, script: str) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=self._env(), timeout=30)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(script, 124, "", "")

    def pkgconfig_exists(self, module: str) -> bool:
        spec = module
        for op in (">=", "<=", "=", "<", ">"):
            if op in module:
                name, _, ver = module.partition(op)
                spec = f"{name} {op} {ver}"
                break
        if shutil.which("pkg-config") is None:        # before bootstrap: nothing can be found this way
            return False
        return subprocess.run(["pkg-config", "--exists", spec], env=self._env()).returncode == 0

    def _version_of(self, recipe: Recipe) -> str | None:
        cmd = recipe.check.version_cmd or (f"{recipe.check.cmd[0]} --version" if recipe.check.cmd else None)
        if not cmd:
            return None
        run = self._sh(cmd)
        return extract(run.stdout + run.stderr, recipe.check.version_regex) if run.returncode == 0 else None

    def detect(self, recipe: Recipe) -> Found | None:
        found: tuple[str | None, str] | None = None
        for module in recipe.check.pkgconfig:
            if self.pkgconfig_exists(module):
                q = lambda *a: self._sh("pkg-config " + " ".join(a) + f" '{module}'").stdout.strip()
                found = (q("--modversion"), f"{q('--variable=pcfiledir')}/{module}.pc")
                break
        if found is None and recipe.check.find:
            hit = self._sh(recipe.check.find).stdout.strip().splitlines()
            if hit:
                found = (self._version_of(recipe) or "any", hit[0])
        if found is None:
            path_env = self._env()["PATH"]
            for cmd in recipe.check.cmd:
                if (where := shutil.which(cmd, path=path_env)) is not None:
                    found = (self._version_of(recipe), where)
                    break
            else:
                if not recipe.check.cmd and recipe.check.version_cmd and (v := self._version_of(recipe)):
                    found = (v, f"({recipe.check.version_cmd.split()[0]})")
        if found is None:
            return None
        version, path = found
        origin = self.origin_of(path)
        if origin.startswith("managed:") and version in (None, "any"):
            version = origin.split("/", 1)[1]          # a managed tree always knows its own version
        elif version in (None, "any") and origin.startswith(f"{self.distro.id}:"):
            # e.g. swaync/pavucontrol: --version needs a display; ask the package manager instead
            if (pkg_version := self.distro.pm.installed(origin.split(":", 1)[1])) is not None:
                version = extract(pkg_version) or version
        return Found(version, path, origin)

    def origin_of(self, path: str) -> str:
        if not path.startswith("/"):
            return "unknown"
        p = Path(path)
        if (managed := self.store.origin_of(p)) is not None:
            return managed
        real = p.resolve()
        if real.is_relative_to(Path.home()):
            return f"user:{real}"
        owner = self.distro.pm.owner(str(real))
        return f"{self.distro.id}:{owner}" if owner else f"unowned:{real}"

    def acceptable(self, recipe: Recipe, version: str | None, *, pinned: bool) -> bool:
        if version in (None, "any"):
            # no parseable version: fine only when the recipe sets no MIN (pavucontrol --version needs a display)
            return not recipe.min and not pinned
        if not Constraint.at_least(recipe.min).allows(version):
            return False
        return not pinned or Version.parse(version) == Version.parse(recipe.version or "")

    def _pinned_policy(self, name: str, top: bool) -> bool:
        """`SWAY_VERSION=1.11 make dep-sway` (or STRICT=1) means exactly that version, not "anything >= MIN"."""
        return top and (self.flags.strict or name in self.cli.pinned_on_cli)

    # ---- providers ---------------------------------------------------------------------------
    def providers(self, recipe: Recipe) -> list[Provider]:
        out = []
        for name in recipe.providers:
            if name not in REGISTRY:
                warn(f"{recipe.name}: unknown provider {name!r} (skipped)")
                continue
            out.append(REGISTRY[name](self))
        return out

    def choose(self, recipe: Recipe) -> tuple[Provider | None, Plan | None, list[str]]:
        """First provider that is READY or PENDING, plus the reasons the others were skipped."""
        skipped = []
        for p in self.providers(recipe):
            plan = p.plan(recipe)
            if plan.state is not Readiness.SKIP:
                return p, plan, skipped
            skipped.append(f"{p.name}: {plan.reason}")
        return None, None, skipped

    @staticmethod
    def stamp(recipe: Recipe) -> str:
        """Changes when what we would build changes (pin, commit, URLs, options), forcing a rebuild."""
        src, b = recipe.source, recipe.binary
        key = [recipe.version, recipe.pin.ref if recipe.pin else None, src and [src.type, src.url, src.opts, src.install_opts],
               b and [b.url, b.kind, b.into]]
        return hashlib.sha256(json.dumps(key, default=str).encode()).hexdigest()[:16]

    def _built_and_current(self, recipe: Recipe) -> bool:
        meta = recipe.version and self.store.meta(recipe.name, recipe.version)
        return bool(meta) and meta.stamp == self.stamp(recipe)  # type: ignore[union-attr]

    # ---- requirements (libraries we link against) --------------------------------------------
    def _pick_installed(self, name: str, constraint: Constraint) -> str | None:
        active = self.store.active(name)
        if active and constraint.allows(active):
            return active
        fits = self.store.satisfying(name, constraint)
        return fits[-1] if fits else None

    def resolve_requires(self, recipe: Recipe, stack: tuple[str, ...]) -> dict[str, str]:
        """Pick the exact version of each `requires` entry this build links against (maybe an inactive tree)."""
        chosen: dict[str, str] = {}
        for req in recipe.requires:
            if req in stack:
                raise LcError(f"dependency cycle: {' -> '.join([*stack, req])}")
            cons = recipe.constraint_on(req)
            pick = self._pick_installed(req, cons)
            if pick is None:
                self.resolve(req, top=False, min_override=cons.lower_bound, stack=(*stack, recipe.name))
                pick = self._pick_installed(req, cons)
            if pick is None:                    # a distro/system copy rather than an opt/ tree
                found = self.detect(self.recipe(req))
                if found is None or found.version is None:
                    raise LcError(f"{recipe.name} needs {req}{cons} but {req} was not found")
                if cons and not cons.allows(found.version):
                    raise LcError(f"{recipe.name} {recipe.version} needs {req}{cons}, but {req} {found.version} is "
                                  f"what's available. Fix: make build-{req} VERSION=<a version in {cons}>, then retry")
                pick = found.version
            inactive = self.store.is_installed(req, pick) and self.store.active(req) != pick
            say(f"  will link {req} {pick}{' (inactive)' if inactive else ''}")
            chosen[req] = pick
        return chosen

    def check_needs(self, recipe: Recipe, chosen: dict[str, str]) -> None:
        for need in recipe.needs_now():
            ver = chosen.get(need.name)
            if ver is None:
                found = self.detect(self.recipe(need.name))
                if found is None or found.version is None:
                    raise LcError(f"{recipe.name} needs {need} but {need.name} was not found")
                ver = found.version
            if not need.constraint.allows(ver):
                up = need.name.upper().replace("-", "_")
                raise LcError(f"{recipe.name} {recipe.version} needs {need}, but {need.name} {ver} is what would be used. "
                              f"Fix: make build-{need.name} {up}_VERSION=<in range>, then make install-{recipe.name} VERSION={recipe.version}")
            say(f"  constraint ok: {need.name} {ver} satisfies {need.constraint}")

    def _built_against(self, recipe: Recipe, chosen: dict[str, str]) -> list[BuiltAgainst]:
        out = []
        for req in recipe.requires:
            ver = chosen.get(req)
            if ver is None:
                found = self.detect(self.recipe(req))
                ver = found.version if found and found.version else "?"
            out.append(BuiltAgainst(req, str(recipe.constraint_on(req)), ver))
        return out

    # ---- providing ---------------------------------------------------------------------------
    def _provide(self, recipe: Recipe, provider: Provider, *, activate_if_none: bool, stack: tuple[str, ...]) -> None:
        """Run one managed provider into a stage, enforce constraints, commit into opt/."""
        assert recipe.version
        chosen = self.resolve_requires(recipe, stack) if provider.links_requires else {}
        with tempfile.TemporaryDirectory(prefix="stage.", dir=self.paths.state) as tmp:
            stage = Path(tmp)
            dirs = provider.install(recipe, stage, chosen)
            prefix = stage / self.store.tree(recipe.name, recipe.version).relative_to("/")
            src, build = dirs if dirs else (None, None)
            if recipe.stage_hook or recipe.hooks_file:
                prefix.mkdir(parents=True, exist_ok=True)
                run_stage(HookContext(recipe.name, recipe.version, prefix, src, build, self.paths.local),
                          recipe.stage_hook, recipe.hooks_file)
            if provider.name in recipe.needs_for:
                self.check_needs(recipe, chosen)
            meta = Meta(self.stamp(recipe), provider.name, self._built_against(recipe, chosen))
            self.store.commit(stage, recipe.name, recipe.version, meta, activate_if_none=activate_if_none)
        if self.store.active(recipe.name) == recipe.version:
            self.post(recipe)

    def post(self, recipe: Recipe) -> None:
        if recipe.post or recipe.hooks_file:
            assert recipe.version
            ctx = HookContext(recipe.name, recipe.version, self.store.tree(recipe.name, recipe.version),
                              None, None, self.paths.local)
            run_post(ctx, recipe.post, recipe.hooks_file)

    # ---- commands: dep / build / install / use / uninstall -----------------------------------
    def resolve(self, name: str, *, top: bool = True, min_override: str | None = None,
                stack: tuple[str, ...] = ()) -> None:
        """`make dep-<x>`: accept what is there, else the first provider that works."""
        recipe = self.recipe(name, min_override=min_override)
        pinned = self._pinned_policy(name, top)
        rebuild = self.flags.rebuild and top
        found = self.detect(recipe)
        if not rebuild and found and self.acceptable(recipe, found.version, pinned=pinned):
            shown = found.version or "(version unknown)"
            if found.origin.startswith("managed:") or recipe.quiet:
                ok(f"{name} {shown} ({found.origin})")
            else:
                warn(f"{name} {shown} accepted from outside linux_config: {found.path} [{found.origin}] "
                     f"(min {recipe.min or 'any'}); not managing it")
            return
        if found and not rebuild:
            say(f"{name} {found.version or '?'} found at {found.path} [{found.origin}] but not acceptable "
                f"(min {recipe.min or 'any'}{', pinned ' + str(recipe.version) if pinned else ''}); looking for a provider")
        if min_override and recipe.version and not Constraint.at_least(min_override).allows(recipe.version):
            raise LcError(f"{name}: a dependant needs >={min_override}, but the pin is {recipe.version}. "
                          f"Fix: drop {name.upper().replace('-', '_')}_VERSION or pick a version >= {min_override}")
        if not rebuild and recipe.version and self._built_and_current(recipe):
            active = self.store.active(name)
            if active == recipe.version:
                ok(f"{name} {recipe.version} already active ({self.store.tree(name, recipe.version)})")
            elif active is None:
                self.store.use(name, recipe.version)
                self.post(recipe)
            else:
                ok(f"{name} {recipe.version} already built (inactive; {active} is active). "
                   f"{activate_hint(name, recipe.version)}")
            return
        for provider in self.providers(recipe):
            plan = provider.plan(recipe)
            if plan.state is Readiness.PENDING:
                raise LcError(f"{name}: provider '{provider.name}' is selected but needs system packages first: "
                              f"{plan.pending_text}. Run: make bootstrap for={name}")
            if plan.state is Readiness.SKIP:
                say(f"  skip {provider.name}: {plan.reason}")
                continue
            say(f"  trying provider '{provider.name}' for {name} ({recipe.version})")
            try:
                self._provide(recipe, provider, activate_if_none=True, stack=stack)
            except LcError as e:
                warn(f"{name}: provider '{provider.name}' failed: {e}")
                continue
            active = self.store.active(name)
            state = "" if active == recipe.version else f", inactive; {active} is active"
            ok(f"{name} {recipe.version} via {provider.name} (managed:{name}/{recipe.version}{state})")
            if active not in (None, recipe.version):
                say(f"  {activate_hint(name, recipe.version)}")
            return
        raise LcError(f"{name}: no provider could supply it. Tried: {' '.join(recipe.providers) or 'none'}. "
                      f"See: make plan-{name} / make info-{name}")

    def build(self, name: str, version: str | None = None) -> None:
        """`make build-<x>`: build the pin (or VERSION=) into opt/ and never change the active symlink."""
        recipe = self.recipe(name, version=version)
        if not recipe.version:
            raise LcError(f"make build-{name} needs a pinned version (versions.toml, or VERSION=)")
        if not self.flags.rebuild and self._built_and_current(recipe):
            active = self.store.active(name)
            hint = "" if active == recipe.version else f". {activate_hint(name, recipe.version)}"
            ok(f"{name} {recipe.version} already built at {self.store.tree(name, recipe.version)} "
               f"(active: {active or '-'}){hint}")
            return
        managed = [p for p in self.providers(recipe) if p.managed]
        if not managed:
            raise LcError(f"{name}: no source/binary/local recipe to build (it is distro-provided). "
                          f"Use: make dep-{name} / make bootstrap for={name}")
        for provider in managed:
            plan = provider.plan(recipe)
            if plan.state is Readiness.PENDING:
                raise LcError(f"{name}: provider '{provider.name}' needs system packages first: {plan.pending_text}. "
                              f"Run: make bootstrap for={name}")
            if plan.state is Readiness.SKIP:
                say(f"  skip {provider.name}: {plan.reason}")
                continue
            say(f"  building {name} {recipe.version} via '{provider.name}'")
            try:
                self._provide(recipe, provider, activate_if_none=False, stack=())
            except LcError as e:
                warn(f"{name}: provider '{provider.name}' failed: {e}")
                continue
            return
        raise LcError(f"{name}: build failed. Tried: {' '.join(p.name for p in managed)}")

    def install(self, name: str, version: str | None = None) -> None:
        """`make install-<x>`: build if needed, then activate (honouring active dependants' constraints)."""
        recipe = self.recipe(name, version=version)
        if not recipe.version:
            raise LcError(f"usage: make install-{name} [VERSION=x]")
        if self.flags.rebuild or not self.store.is_installed(name, recipe.version):
            self.build(name, recipe.version)
            if self.store.active(name) == recipe.version:     # a rebuild of the active tree was relinked in place
                return
        self.use(name, recipe.version)

    def use(self, name: str, version: str | None) -> None:
        if not version:
            raise LcError(f"usage: make use-{name} VERSION=x  (must already be built; else make install-{name} VERSION=x)")
        self.store.check_dependants(name, version, force=self.flags.force)
        self.store.use(name, version, force=self.flags.force)
        self.post(self.recipe(name, version=version))

    def uninstall(self, name: str, version: str | None) -> None:
        self.recipe(name)
        self.store.uninstall(name, version, force=self.flags.force)

    def toolpath(self, name: str) -> Path | None:
        """A build tool whose active copy is too old, but with a newer managed tree: that tree's bin/."""
        recipe = self.recipe(name)
        found = self.detect(recipe)
        if found and self.acceptable(recipe, found.version, pinned=False):
            return None
        fits = self.store.satisfying(name, Constraint.at_least(recipe.min))
        bin_dir = self.store.tree(name, fits[-1]) / "bin" if fits else None
        return bin_dir if bin_dir and bin_dir.is_dir() else None

    # ---- reports (read-only) -----------------------------------------------------------------
    def status(self, recipe: Recipe) -> tuple[str, Found | None]:
        found = self.detect(recipe)
        if found is None:
            return "MISSING", None
        return ("OK" if self.acceptable(recipe, found.version, pinned=False) else "TOO-OLD"), found

    def doctor_line(self, name: str) -> str:
        recipe = self.recipe(name)
        state, found = self.status(recipe)
        if state == "OK":
            would = "(none needed)"
        else:
            provider, plan, skipped = self.choose(recipe)
            if provider and plan:
                would = provider.name + (" (needs bootstrap)" if plan.state is Readiness.PENDING else "")
            else:
                would = f"NONE ({'; '.join(skipped)})"
        ver = (found.version or "?") if found else "-"
        path = found.path[:34] if found else "-"
        origin = found.origin[:24] if found else "-"
        return f"{name:<18} {state:<9} {ver:<10} {path:<34} {origin:<24} {would}"

    def doctor(self) -> None:
        self.require_distro()
        note = f"  ({self.distro.note})" if self.distro.note else ""
        print(f"distro: {self.distro.id} {self.distro.version_id}{note}   host: {self.host}   "
              f"profile: {' '.join(f'{k}={v}' for k, v in self.settings.profile.items()) or '-'}")
        print(f"{'DEP':<18} {'STATUS':<9} {'VERSION':<10} {'PATH':<34} {'ORIGIN':<24} PROVIDER-WOULD-USE")
        for name in self.book.names:
            print(self.doctor_line(name))

    def plan(self, names: list[str]) -> None:
        """`lc plan`: what dep would do for each name, as a tree (same walk as the confirm step)."""
        from .planner import Planner, print_tree
        for name in names:
            print_tree(Planner(self).steps("dep", [name]))

    def pending(self, name: str) -> Plan | None:
        recipe = self.recipe(name)
        if self.status(recipe)[0] == "OK":
            return None
        _, plan, _ = self.choose(recipe)
        return plan if plan and plan.state is Readiness.PENDING else None

    def require_distro(self) -> None:
        """Commands that consult the package manager call this; list/help/configs do not need a known distro."""
        if self.distro.unknown:
            raise LcError(self.distro.unknown)

    def install_command(self, packages: list[str]) -> list[str]:
        return [*self.distro.install_cmd, *sorted(set(packages))]

    def run_install(self, packages: list[str]) -> None:
        self.require_distro()
        """Run the distro install for exactly these packages. Callers ask first (confirm)."""
        cmd = self.install_command(packages)
        say("running (needs root): " + " ".join(cmd))
        if subprocess.run(cmd).returncode != 0:
            raise LcError("package install failed; nothing else was changed")

    def bootstrap_command(self, names: list[str], groups: list[str]) -> list[str]:
        packages = self.distro.group_packages(self.distro.bootstrap_base + groups)
        want_groups: list[str] = []
        for name in names:
            if plan := self.pending(name):
                packages += plan.packages
                want_groups += [g for g in plan.groups if g != "?"]
        packages += self.distro.group_packages(want_groups)
        return self.install_command(packages)

    def bootstrap(self, names: list[str], groups: list[str], *, print_only: bool) -> None:
        self.require_distro()
        """Base + pending packages (also run, for just the pending ones, by the plan step). Asks unless YES=1."""
        cmd = self.bootstrap_command(names, groups)
        print("Will run (needs root):\n  " + " ".join(cmd))
        if print_only:
            return
        confirm(self.flags.yes, what="bootstrap cancelled")
        if subprocess.run(cmd).returncode != 0:
            raise LcError("bootstrap: package install failed")

    def system_setup(self, names: list[str] | None = None, print_only: bool = False) -> None:
        """The root-only steps (PAM file, udev rules, browser policies ...): show each one, ask, then run it
        with bash from the config source root (so repo-relative paths work). The steps call sudo themselves.
        `names` picks steps; print_only (or DRY_RUN=1) only prints; YES=1 runs every picked step without asking."""
        steps = self.distro.system_setup
        if not steps:
            print(f"(no system-setup steps for {self.distro.id})")
            return
        if unknown := [n for n in names or [] if n not in steps]:
            raise LcError(f"unknown system-setup step(s): {' '.join(unknown)} (have: {' '.join(steps)})")
        picked = [(n, steps[n]) for n in names] if names else list(steps.items())
        print_only = print_only or self.flags.dry_run
        cwd = self.config_source_root()
        failed: list[str] = []
        for step, text in picked:
            print(f"# {step}\n{text.strip()}\n")
            if print_only:
                continue
            if not self.flags.yes:
                try:
                    answer = input(f"Run '{step}' (uses sudo)? [y/N/q] ").strip().lower()
                except EOFError:
                    answer = "q"
                if answer in ("q", "quit"):
                    say("system-setup stopped; later steps were not run")
                    break
                if answer not in ("y", "yes"):
                    say(f"skipped {step}")
                    continue
            if subprocess.run(["bash", "-e", "-c", text], cwd=cwd).returncode == 0:
                ok(f"{step} done")
            else:
                warn(f"{step} failed (the steps after it still get asked)")
                failed.append(step)
            print()
        if failed:
            raise LcError(f"system-setup step(s) failed: {' '.join(failed)}")

    def outdated(self, names: list[str]) -> None:
        import re
        for name in names:
            recipe = self.recipe(name)
            if not recipe.upstream or not recipe.version:
                continue
            run = subprocess.run(["git", "ls-remote", "--tags", "--refs", recipe.upstream],
                                 capture_output=True, text=True, timeout=60)
            pattern = re.compile(recipe.tag_filter or r"^v?[0-9]+(\.[0-9]+)+$")
            tags = [line.rsplit("refs/tags/", 1)[-1] for line in run.stdout.splitlines()]
            tags = [t.removeprefix(recipe.tag_prefix) for t in tags]
            tags = [t for t in tags if pattern.search(t) and not re.search(r"rc|alpha|beta|pre", t, re.I)]
            if not tags:
                why = "no release tags (pinned to a commit)" if recipe.pin and recipe.pin.ref else "could not read upstream tags"
                print(f"{name:<18} pinned {recipe.version:<10} {why}")
                continue
            latest = max(tags, key=Version.parse)
            if Version.parse(latest) > Version.parse(recipe.version):
                print(f"{name:<18} pinned {recipe.version:<10} upstream {latest}")

    def info(self, name: str) -> None:
        r = self.recipe(name)
        needs = " ".join(map(str, r.needs_now())) or "none"
        print(f"dep:        {name}  {r.description}")
        print(f"pinned:     {r.version or 'n/a'}   min: {r.min or 'any'}   "
              f"policy: {'pinned' if self._pinned_policy(name, True) else 'min'}")
        print(f"providers:  {' '.join(r.providers)}   (distro pkg: {self.distro.package_for(name) or '<unmapped>'})")
        print(f"needs:      {needs}  requires: {' '.join(r.requires) or 'none'}")
        print(f"installed:  {' '.join(self.store.versions(name)) or '-'}  active: {self.store.active(name) or '-'}")
        print(self.doctor_line(name))

    def version(self, name: str) -> str:
        found = self.detect(self.recipe(name))
        if not found or not found.version:
            raise LcError(f"{name}: not found")
        return found.version

    def check(self, name: str) -> str:
        recipe = self.recipe(name)
        found = self.detect(recipe)
        if not found or not self.acceptable(recipe, found.version, pinned=False):
            raise LcError(f"{name}: missing or too old (min {recipe.min or 'any'})")
        return found.version or "?"

    # ---- maintenance -------------------------------------------------------------------------
    def checksum(self, name: str, version: str | None = None) -> str:
        """Download the binary for the pin and return the line to paste under [sha256] in checksums.toml."""
        recipe = self.recipe(name, version=version)
        if not recipe.binary:
            raise LcError(f"{name} has no [binary] url")
        f = download(recipe.binary.url, self.cache_file(recipe, recipe.binary.url))
        return f'{name}."{recipe.version}".{ARCH} = "{sha256_of(f)}"'

    def pack(self, name: str, version: str | None = None) -> Path:
        """Export an installed tree for the `local` provider."""
        recipe = self.recipe(name, version=version)
        mirror = self.settings.local_mirror
        if not mirror:
            raise LcError("set LOCAL_MIRROR=dir")
        if not recipe.version or not self.store.is_installed(name, recipe.version):
            raise LcError(f"{name} {recipe.version} is not installed under {self.paths.opt}")
        out = Path(mirror) / name / recipe.version
        out.mkdir(parents=True, exist_ok=True)
        archive = out / f"{name}-{recipe.version}-{ARCH}.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(self.store.tree(name, recipe.version), arcname=recipe.version)
        Path(f"{archive}.sha256").write_text(f"{sha256_of(archive)}  {archive.name}\n")
        ok(f"packed {archive}")
        return archive

    def order(self, names: list[str]) -> list[str]:
        """Dependencies first (requires + build-type tools), for `make deps` and groups; detects cycles."""
        out: list[str] = []
        visiting: list[str] = []

        def visit(n: str) -> None:
            if n in out:
                return
            if n in visiting:
                raise LcError(f"dependency cycle: {' -> '.join([*visiting, n])}")
            visiting.append(n)
            r = self.recipe(n)
            edges = list(r.requires)
            if r.source and "source" in r.providers:
                edges += [*self.type_deps(r.source.type), *r.source.build_deps]
            for e in edges:
                if e in self.book.raw:
                    visit(e)
            visiting.pop()
            out.append(n)

        for n in names:
            visit(n)
        return [n for n in out if n in names]
