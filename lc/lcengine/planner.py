"""Plan before acting: walk what `dep` / `build` / `install` would do, without changing anything.

`Planner.steps()` mirrors the decisions in Engine.resolve/build/install (accept, already built, first usable
provider, tools and libraries a source build pulls in) and returns flat `Step`s. `lc plan` prints them as a tree;
`lc dep|build|install|<group>|deps` print them as one consolidated plan and ask before doing anything.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .confirm import confirm
from .log import LcError, say
from .providers import Readiness
from .versions import Constraint

if TYPE_CHECKING:
    from .engine import Engine
    from .recipe import Recipe

# what a step does; everything except ACCEPT / DONE changes the machine
ACCEPT, DONE, PACKAGES, DOWNLOAD, BUILD, PROVIDE, ACTIVATE, BLOCKED = (
    "accept", "done", "packages", "download", "build", "provide", "activate", "blocked")


@dataclass
class Step:
    name: str
    kind: str
    version: str | None = None
    detail: str = ""                                    # origin, URL, repo@tag, reason
    warn: bool = False                                  # accepted from outside linux_config
    activates: bool = False                             # this version becomes the active one
    packages: list[str] = field(default_factory=list)  # distro packages needed first
    depth: int = 0
    provider: str = ""

    @property
    def changes(self) -> bool:
        return self.kind not in (ACCEPT, DONE)


class Planner:
    def __init__(self, engine: "Engine"):
        self.e = engine
        self.seen: set[str] = set()

    # ---- walking -------------------------------------------------------------------------------
    def steps(self, mode: str, names: list[str], version: str | None = None) -> list[Step]:
        out: list[Step] = []
        for name in names:
            if mode == "dep":
                out += self._dep(name, top=True)
            elif mode == "build":
                out += self._build(name, version, activate=False)
            elif mode == "install":
                out += self._install(name, version)
            else:
                raise ValueError(mode)
        return out

    def _dep(self, name: str, *, top: bool, min_override: str | None = None, depth: int = 0,
             stack: tuple[str, ...] = ()) -> list[Step]:
        if not top and name in self.seen:
            return []
        self.seen.add(name)
        e = self.e
        recipe = e.recipe(name, min_override=min_override)
        rebuild = e.flags.rebuild and top
        found = e.detect(recipe)
        if not rebuild and found and e.acceptable(recipe, found.version, pinned=e._pinned_policy(name, top)):
            outside = not found.origin.startswith("managed:")
            return [Step(name, ACCEPT, found.version, found.origin, warn=outside and not recipe.quiet, depth=depth)]
        if min_override and recipe.version and not Constraint.at_least(min_override).allows(recipe.version):
            return [Step(name, BLOCKED, recipe.version, f"a dependant needs >={min_override}, but the pin is "
                         f"{recipe.version}", depth=depth)]
        if not rebuild and recipe.version and e._built_and_current(recipe):
            active = e.store.active(name)
            if active == recipe.version:
                return [Step(name, DONE, recipe.version, "already active", depth=depth)]
            if active is None:
                return [Step(name, ACTIVATE, recipe.version, "already built", activates=True, depth=depth)]
            return [Step(name, DONE, recipe.version, f"already built, stays inactive ({active} is active)", depth=depth)]
        return self._provider_steps(recipe, managed_only=False, activate=e.store.active(name) is None,
                                    depth=depth, stack=(*stack, name))

    def _build(self, name: str, version: str | None, *, activate: bool) -> list[Step]:
        e = self.e
        self.seen.add(name)
        recipe = e.recipe(name, version=version)
        if not recipe.version:
            return [Step(name, BLOCKED, None, "no pinned version (versions.toml, or VERSION=)")]
        if not e.flags.rebuild and e._built_and_current(recipe):
            return [Step(name, DONE, recipe.version, "already built")]
        return self._provider_steps(recipe, managed_only=True, activate=activate, depth=0, stack=(name,))

    def _install(self, name: str, version: str | None) -> list[Step]:
        e = self.e
        recipe = e.recipe(name, version=version)
        if not recipe.version:
            return [Step(name, BLOCKED, None, "no pinned version (versions.toml, or VERSION=)")]
        steps: list[Step] = []
        if e.flags.rebuild or not e.store.is_installed(name, recipe.version):
            steps = self._build(name, recipe.version, activate=True)
        else:
            self.seen.add(name)
        if e.store.active(name) != recipe.version and not any(s.activates for s in steps if s.name == name):
            steps.append(Step(name, ACTIVATE, recipe.version, "already built", activates=True))
        return steps

    def _provider_steps(self, recipe: "Recipe", *, managed_only: bool, activate: bool, depth: int,
                        stack: tuple[str, ...]) -> list[Step]:
        e = self.e
        name = recipe.name
        skipped = []
        for provider in e.providers(recipe):
            if managed_only and not provider.managed:
                continue
            plan = provider.plan(recipe)
            if plan.state is Readiness.SKIP:
                skipped.append(f"{provider.name}: {plan.reason}")
                continue
            packages = list(plan.packages)
            if plan.groups:
                known = [g for g in plan.groups if g in e.distro.bootstrap_groups]
                if len(known) != len(plan.groups):
                    return [Step(name, BLOCKED, recipe.version,
                                 f"{plan.reason}; no bootstrap group in distros/{e.distro.id}.toml provides it",
                                 depth=depth)]
                packages += e.distro.group_packages(known)
            if not provider.managed:            # distro package: installing it is the whole job
                return [Step(name, PACKAGES, None, plan.reason, packages=packages, depth=depth, provider=provider.name)]
            step = self._managed_step(recipe, provider.name, activate, depth)
            step.packages = packages
            subs: list[Step] = []
            if provider.links_requires:          # source builds: their tools and libraries come first
                for tool in [*e.type_deps(recipe.source.type), *recipe.source.build_deps] if recipe.source else []:
                    subs += self._dep(tool, top=False, depth=depth + 1, stack=stack)
                for req in recipe.requires:
                    if req in stack:
                        return [Step(name, BLOCKED, recipe.version, f"dependency cycle via {req}", depth=depth)]
                    cons = recipe.constraint_on(req)
                    if e._pick_installed(req, cons) is None:
                        subs += self._dep(req, top=False, min_override=cons.lower_bound, depth=depth + 1, stack=stack)
            return [step, *subs]
        return [Step(name, BLOCKED, recipe.version, "no usable provider (" + "; ".join(skipped) + ")", depth=depth)]

    def _managed_step(self, recipe: "Recipe", provider: str, activate: bool, depth: int) -> Step:
        if provider == "binary" and recipe.binary:
            return Step(recipe.name, DOWNLOAD, recipe.version, recipe.binary.url, activates=activate, depth=depth,
                        provider=provider)
        if provider == "source" and recipe.source:
            ref = f"commit {recipe.pin.ref[:12]}" if recipe.pin and recipe.pin.ref else f"tag {recipe.tag}"
            return Step(recipe.name, BUILD, recipe.version, f"{recipe.source.url} @ {ref} ({recipe.source.type})",
                        activates=activate, depth=depth, provider=provider)
        return Step(recipe.name, PROVIDE, recipe.version, f"via {provider}", activates=activate, depth=depth,
                    provider=provider)


# ---- printing ----------------------------------------------------------------------------------
def print_tree(steps: list[Step]) -> None:
    """`lc plan`: one line per step, indented under the dep that pulls it in."""
    for s in steps:
        pad = "    " * s.depth
        ver = f" {s.version}" if s.version else ""
        act = ", becomes active" if s.activates else ""
        text = {
            ACCEPT: f"satisfied ({s.version or 'version unknown'}, {s.detail}){' WARN: not managed' if s.warn else ''}",
            DONE: f"nothing to do ({ver.strip()} {s.detail})",
            PACKAGES: f"distro package(s): {' '.join(s.packages)} ({s.detail}) - needs bootstrap",
            DOWNLOAD: f"download{ver}: {s.detail}{act}",
            BUILD: f"build{ver} from {s.detail}{act}",
            PROVIDE: f"install{ver} {s.detail}{act}",
            ACTIVATE: f"activate{ver} ({s.detail})",
            BLOCKED: f"CANNOT: {s.detail}",
        }[s.kind]
        if s.packages and s.kind != PACKAGES:
            text += f"; first needs packages: {' '.join(s.packages)}"
        print(f"{pad}{s.name}: {text}")


def packages_of(steps: list[Step]) -> list[str]:
    return sorted({p for s in steps for p in s.packages})


def print_summary(engine: "Engine", steps: list[Step]) -> None:
    def section(title: str, lines: list[str]) -> None:
        if lines:
            print(title)
            for line in lines:
                print("  " + line)

    accepted = [f"{s.name:<22} {s.version or '?':<12} {s.detail}" + ("   WARN: not managed by linux_config" if s.warn else "")
                for s in steps if s.kind == ACCEPT]
    accepted += [f"{s.name:<22} {s.version or '?':<12} {s.detail}" for s in steps if s.kind == DONE]
    section("Already satisfied:", accepted)
    packages = packages_of(steps)
    if packages:
        section("Distro packages to install first (needs root):",
                [f"{s.name:<22} {' '.join(s.packages)}" for s in steps if s.packages]
                + ["$ " + " ".join(engine.install_command(packages))])
    section("Downloads (pinned, sha256-checked):", [f"{s.name:<22} {s.version:<12} {s.detail}" for s in steps if s.kind == DOWNLOAD])
    section("Source builds:", [f"{s.name:<22} {s.version:<12} {s.detail}" for s in steps if s.kind == BUILD])
    section("Other providers:", [f"{s.name:<22} {s.version:<12} {s.detail}" for s in steps if s.kind == PROVIDE])
    section("Will become active (linked into ~/.local):",
            [f"{s.name:<22} {s.version}" for s in steps if s.activates])
    section("Cannot do:", [f"{s.name:<22} {s.detail}" for s in steps if s.kind == BLOCKED])


def confirm_plan(engine: "Engine", mode: str, names: list[str], version: str | None = None) -> bool:
    """Print the consolidated plan and ask. Runs the package install itself (after the same yes) if needed.
    Returns True when the caller should go ahead with the real work."""
    engine.require_distro()
    steps = Planner(engine).steps(mode, names, version)
    print(f"Plan for: lc {mode} {' '.join(names)}")
    print_summary(engine, steps)
    if any(s.kind == BLOCKED for s in steps):
        raise LcError("the plan cannot be carried out (see 'Cannot do' above); nothing was changed")
    if not any(s.changes for s in steps):
        print("Nothing to do.")
        return not engine.flags.dry_run      # the commands still run: they only report (and print hints)
    if engine.flags.dry_run:
        say("DRY_RUN=1: nothing was changed")
        return False
    packages = packages_of(steps)
    more = any(s.changes and s.kind != PACKAGES for s in steps)
    question = ("Install the packages above, then do the rest? [y/N] " if more else "Install the packages above? [y/N] ") \
        if packages else "Proceed? [y/N] "
    confirm(engine.flags.yes, question)
    if packages:
        engine.run_install(packages)
        # packages can change the picture (a distro copy is now good enough): show anything new and ask again
        again = Planner(engine).steps(mode, names, version)
        before = {(s.name, s.kind, s.version) for s in steps}
        new = [s for s in again if s.changes and (s.name, s.kind, s.version) not in before]
        if any(s.kind == BLOCKED or s.packages for s in again):
            print_summary(engine, [s for s in again if s.kind == BLOCKED or s.packages])
            raise LcError("still blocked after installing the packages; nothing else was changed")
        if new:
            print("After the package install, the plan also includes:")
            print_summary(engine, new)
            confirm(engine.flags.yes)
    return True
