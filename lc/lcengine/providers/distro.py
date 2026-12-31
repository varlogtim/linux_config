"""Distro packages. Never runs sudo: it reports PENDING and `make bootstrap` installs the package."""
from __future__ import annotations

from ..versions import Constraint
from .base import Plan, Provider, Readiness, register


@register
class DistroProvider(Provider):
    name = "distro"
    managed = False

    def plan(self, recipe):
        distro = self.engine.distro
        package = distro.package_for(recipe.name)
        if not package:
            return Plan.skip(f"no package mapped for {distro.id}")
        candidate = distro.pm.candidate(package)
        if not candidate:
            return Plan.skip(f"package {package!r} not found in {distro.id} repos")
        if not Constraint.at_least(recipe.min).allows(candidate):
            return Plan.skip(f"{distro.id} offers {candidate} < min {recipe.min}")
        return Plan(Readiness.PENDING, packages=[package], reason=f"{package} ({candidate})")
