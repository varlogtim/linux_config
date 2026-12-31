# Provider plugins

Any `*.py` file here is loaded at start-up. Define a provider and register it:

```python
from lcengine.providers import Plan, Provider, Readiness, register

@register
class MiseProvider(Provider):
    name = "mise"                 # recipes/layers list it: providers = ["mise", "source"]
    links_requires = False        # True if it builds against the recipe's `requires`

    def plan(self, recipe):
        if not recipe.version:
            return Plan.skip("no pin")
        return Plan(Readiness.READY)

    def install(self, recipe, stage, chosen):
        prefix = stage / self.engine.store.tree(recipe.name, recipe.version).relative_to("/")
        ...                       # put the files under `prefix`; the engine commits, links and records it
```

`plan()` must not change anything. Return `Readiness.PENDING` with `packages=[...]` or `groups=[...]`
when system packages are needed first; `make bootstrap` installs them.
