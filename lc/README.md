# linux_config engine (Python prototype)

**Where this lives.** `lc/` is a subdirectory of the linux_config repo, next to `sway/`, `waybar/` and the other
config folders. Run `make ...` from the repository root: the root Makefile passes every target and variable to
`lc/Makefile`. `cd lc && make ...` and `./lc ...` also work. `make configs` reads the config sources from the repo root
(the parent of `lc/`); `CONFIG_SRC=<dir>` or `[settings] config_src = "<dir>"` in `hosts/<host>.toml` points it
elsewhere.

## Quickstart

```
tar xzf linux_config_merged.tar.gz && cd linux_config/lc
make bootstrap                 # base build tools + missing distro packages (asks first)
make deps                      # every dep, dependencies first (plan, then asks)
make configs                   # generate and link the configs into ~/.config (and ~/.bashrc, ~/.bash_profile)
sway -C -c ~/.config/sway/config   # check the generated sway config
```

## Leaving juggler out on a host

- Dep: `[deps.juggler] enabled = false` in `hosts/<host>.toml`, or `SKIP=juggler` on the command line. Group runs
  and `deps` skip it with a one-line note; `lc dep juggler` refuses unless `FORCE=1`.
- Configs: `[config] juggler = false` in `hosts/<host>.toml` (reaches the generators as `CFG_JUGGLER`). The sway
  config then has no `include ~/.config/sway/juggler.conf` (which holds the `$mod+t`, `$mod+Shift+t` and `$mod+w`
  bindings), and waybar has no `custom/juggler` module. The default is enabled.

`lc` makes the apps and libraries this repo's configs need available: it accepts an installed copy that is new
enough (and warns where it came from), otherwise it uses the first provider that works: distro package, pinned
binary (sha256-checked), pinned source build, or a local mirror. Managed installs live in
`~/.local/opt/<app>/<version>` and are symlinked into `~/.local`, so uninstall and rollback are clean.

**Python 3.11 or newer, standard library only.** There is no venv, pip or requirements file. `make` is an optional
thin wrapper: `make dep-sway` runs `./lc dep sway`.

## Layout

```
lc                    entry point (checks the Python version)
Makefile              Make wrapper for lc commands: make <cmd>-<name> VAR=... -> ./lc <cmd> <name> VAR=...
lcengine/             the engine (no app or distro names in here)
  cli.py              commands and NAME=VALUE words
  engine.py           detect / accept-or-provide / build / install / use / reports
  settings.py         override layers + profiles      recipe.py   deps/*.toml -> typed Recipe
  versions.py         versions, ">=0.20,<0.21"         distro.py   os-release, pacman/apt/dnf adapters
  store.py            opt/ store, links, manifests     builders.py meson cmake cargo go autotools make
  planner.py          the read-only plan walk (lc plan, and the confirm step before dep/build/install)
  scaffold.py         lc new: draft a recipe from upstream   confirm.py  the one y/N question
  providers/          distro binary source local (+ plugins/*.py)
  fetch.py hooks.py envfile.py configs.py log.py tomlfile.py
deps/<name>.toml      one recipe per dep (pure data); deps/<name>.py = optional hook code
distros/<id>.toml     package manager, package names, bootstrap groups, overrides, profiles
hosts/<host>.toml     per-machine overrides          versions.toml   pins
checksums.toml        sha256 per dep/version/arch    groups.toml     dep groups
configs.toml          where config files go          plugins/        extra providers (e.g. a future mise)
tests/                unittest suite + smoke.py (hermetic end-to-end)
```

Precedence: **command line > hosts/&lt;host&gt;.toml > distros/&lt;id&gt;.toml > versions.toml**. Every layer may use
the same tables: `[versions]`, `[deps.<name>]` (any recipe field), `[packages]`, `[type_deps]`, `[profile]`,
`[profiles.<axis>.<choice>]`, `[settings]`, `[config]`.

## Commands

```
./lc doctor                         read-only report: found? version, path, origin, provider it would use
./lc plan sway                      what would happen, including the libraries it links
./lc bootstrap for='cli sway'       base + pending distro packages (asks unless YES=1)
./lc new lsd https://github.com/lsd-rs/lsd [arch=lsd ubuntu=lsd]   draft deps/lsd.toml (see "Add an app")
./lc dep sway                       make it available; activates only if nothing is active yet
./lc build sway [VERSION=1.11]      build into opt/ and never change the active version
./lc install sway [VERSION=1.11]    build if needed, then activate (honours dependants' constraints)
./lc use sway VERSION=1.12          switch to an already-built version (rollback)
./lc uninstall sway [VERSION=...]   refused while a dependant was built against it (FORCE=1)
./lc <group> | deps | outdated | info|check|version <x> | checksum <x> | pack <x> | env | configs | list
./lc login-tty [DISABLE_DM=1]       boot to a text login (multi-user.target) instead of the graphical login (GDM)
./lc login-revert                   put back the default target saved by login-tty
                                    (both: YES=1 skips the question, DRY_RUN=1 only prints; make login-tty / make login-revert)
```

**Plan first, then ask.** `dep`, `build`, `install`, `deps` and `lc <group>` first walk the whole tree without
changing anything and print one plan: what is already satisfied (version and origin, with a WARN for copies
linux_config does not manage), the distro packages still missing together with the exact `apt-get`/`pacman -Sy` command,
the downloads (URL and version), the source builds (repo and tag) and what will become active. Then they ask
`Proceed? [y/N]`. If packages are missing, the question is "Install the packages above, then do the rest?": a yes
runs that one package command and then the rest. The package manager never runs without that yes. `YES=1` skips
the question, `DRY_RUN=1` only prints the plan, and with no terminal (cron, a pipe) and no YES the command cancels.
When nothing would change, it says "Nothing to do." and does not ask. `lc plan <x>` prints the same walk as a tree.

```
$ echo n | ./lc desktop          # Ubuntu 24.04 container, 2026-12-08 (abridged)
Plan for: lc dep swaylock fuzzel swaync grim slurp wl-clipboard cliphist brightnessctl ...
Distro packages to install first (needs root):
  swaylock               swaylock
  swaync                 sway-notification-center
  ...
  $ sudo apt-get install -y brightnessctl fuzzel grim libnotify-bin pulseaudio-utils slurp ...
Downloads (pinned, sha256-checked):
  cliphist               0.7.0        https://github.com/sentriz/cliphist/releases/download/v0.7.0/v0.7.0-linux-amd64
Will become active (linked into ~/.local):
  cliphist               0.7.0
Install the packages above, then do the rest? [y/N] FAIL cancelled (YES=1 skips the question)
```

Supported command-line assignments: `SWAY_VERSION=1.11`, `PROVIDERS_sway="source distro"`,
`MIN_sway=1.9`, `PROFILE_wayland=current`, `LOCAL_MIRROR=dir`, `CONFIG_SRC=dir`, `SKIP='dep ...'`, plus `REBUILD=1 FORCE=1 STRICT=1 YES=1 HOST= DISTRO=`.
A misspelled word is an error. `make` accepts the same words: `make dep-sway SWAY_VERSION=1.11`.

## Add an app

A recipe exists only if something in the repo calls it. Before adding one, find the config, script or kept recipe
that directly needs it, and note the reference in the recipe's description (for example `used by sway/template.config:355`).
Package lists such as `ubuntu.requirements` or `pacman/`, todo files and notes are not a reason to add a recipe.

Start with `lc new`, which drafts the recipe from what upstream publishes:

```
./lc new lazygit https://github.com/jesseduffield/lazygit arch=lazygit     # or: make new NAME=lazygit URL=... arch=lazygit
./lc new fuzzel https://codeberg.org/dnkl/fuzzel.git DRY_RUN=1             # print only
```

It finds the latest release tag (GitHub API, unauthenticated or with `GITHUB_TOKEN`; other hosts use
`git ls-remote --tags`), detects the build system from the top-level files at that tag (meson.build, CMakeLists.txt,
Cargo.toml, go.mod, configure.ac/autogen.sh, Makefile), and looks for a linux x86_64/amd64 release asset. If there is
one, it proposes a `[binary]` section with `{version}`/`{arch}`/`{goarch}` placeholders, downloads the asset once to
work out `strip` and `bins`, and records its sha256. It writes `deps/<name>.toml`, the pin in `versions.toml`, the
sha256 in `checksums.toml`, and the distro package names you pass (`arch=`, `ubuntu=`). Names you do not pass are
left as commented placeholders in `distros/<id>.toml`. Then it prints what it guessed and what to check by hand. It
refuses to overwrite an existing recipe without `FORCE=1`.

Always review the draft. `lc new` cannot know:
- `min`: the oldest version your config works with;
- the program name, when it differs from the repo (wl-clipboard installs `wl-copy`);
- the pkg-config modules and bootstrap groups a source build needs;
- binaries with the arch in their name (rename them in a `stage_hook`).

Then run `lc plan <name>` and `lc build <name>`, and add the app to a group in `groups.toml`.

A finished recipe only lists the fields it needs:

```toml
description = "fzf fuzzy finder"
min = "0.48"                                   # anything installed >= min is accepted (with a WARN naming its origin)
providers = ["binary", "distro", "source"]     # tried in order
check.cmd = "fzf"                              # or check.pkgconfig = "xkbcommon", check.find = "<shell>"

[binary]
url = "https://github.com/junegunn/fzf/releases/download/v{version}/fzf-{version}-linux_{goarch}.tar.gz"
into = "bin"
# kind = "zip" | "file" (a bare program: bins = ["name"]) | "script"; bins = ["lsd"] takes only those programs
# out of a loose archive (into bin/) instead of unpacking the whole tree

[source]
url = "https://github.com/junegunn/fzf"
type = "go"                                    # meson cmake cargo go autotools make
tag_prefix = "v"
```

To write one by hand, pin it in `versions.toml` (`fzf = "0.75.0"`). For a binary, also run `./lc checksum fzf` and
paste the line under `[sha256]` in `checksums.toml`.

Other fields:
- Libraries it links go in `requires = [...]`, with per-minor constraints in `[needs]` (`"1.12" = ["wlroots>=0.20,<0.21"]`).
- Shell snippets go in `stage_hook` / `post`. Anything bigger goes in `deps/<name>.py` with `stage(ctx)` / `post(ctx)` (see `deps/alacritty.py`).
- Placeholders: `{version} {majmin} {arch} {goarch}`, plus `{prefix}` in source `opts`.

When a GUI tool's `--version` needs a display (swaync, pavucontrol), the version comes from the package manager
instead (`dpkg-query`/`pacman -Q`).

## Add a distro

Copy `distros/_template.toml` to `distros/<ID>.toml`, where `<ID>` is the `ID` or an `ID_LIKE` token from
`/etc/os-release`. Set `package_manager` (pacman, apt or dnf), the `install` command, the bootstrap groups and the
package names. No Python is needed unless it is a new package-manager family, which takes one small class in
`lcengine/distro.py`.

## Add a provider

Drop a file in `plugins/` (see `plugins/README.md`), then list its name in a recipe's or layer's `providers`.

## Tests

```
python3 -m unittest discover -s tests -t tests -b     # versions, precedence, resolver, store, plan, lc new
python3 tests/smoke.py                                # hermetic end-to-end: toy git repos, fake $HOME
```

## Login target (`login-tty` / `login-revert`)

`lc login-tty` saves the current `systemctl get-default` in `~/.local/state/linux_config/login-target` (only if
nothing is saved yet) and runs `sudo systemctl set-default multi-user.target`. `DISABLE_DM=1` also runs
`sudo systemctl disable <display_manager>.service`, using `display_manager` from `distros/<id>.toml` (`gdm3` on
Ubuntu; empty on Arch). `lc login-revert` restores the saved target (falling back to `graphical.target` with a
warning), re-enables a display manager that login-tty disabled, and removes the state file. Both print what they
will run and ask first. They never run `systemctl isolate`, so the change applies at the next boot.

This only turns off the graphical login. To get into sway you still type `sway` (or the repo's `sway_start.sh`)
after logging in on the TTY, unless you add a TTY autostart yourself.
