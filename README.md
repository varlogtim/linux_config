# linux_config

This repository provides a composable Sway desktop environment and the `lc` installer.
Small, independent pieces combine per machine without tight coupling between components.

## Philosophy

The user decides how the computer works, not the Linux distribution.
The distribution supplies a small base: the kernel, drivers, core system libraries, and root services.
Daily user-space programs (compositor, status bar, terminal, editor, CLI tools) install under `~/.local`.
This repository pins their versions and supplies their configs.

Because user space is separate from the distribution, different machines behave the same way.
Changing distribution changes only a thin layer: package names and root setup commands in `lc/distros/<id>.toml`.

In `lc`, every installed tool is managed through a small set of rules:

- Distribution package installs stay small.
- Managed builds install into `~/.local/opt/<app>/<version>` and link into `~/.local`.
- An existing installation is accepted only if it meets the minimum version in the recipe.
- When `lc` accepts an existing installation, it prints a warning that names its source.
- On Arch Linux, current distro defaults prefer distribution packages for many recipes because Arch packages are current.
- To prefer pinned user-space builds on Arch, set `PROVIDERS_<name>="source distro"` on the command line or in a host file.

## Design

This repository uses composable parts that work alone or together:

- **Settings layers**: Values merge in fixed order: `lc/versions.toml` < `lc/distros/<id>.toml` < `lc/hosts/<host>.toml` < command line.
- **Recipe**: A TOML file in `lc/deps/` that defines one dependency, its minimum version, its check command, and its providers.
- **Provider**: A method that supplies a dependency (`distro`, `binary`, or `source`). Each recipe or override layer sets the provider order.
- **Group**: A named list of recipes in `lc/groups.toml` (for example `cli`, `wayland-core`, `desktop`).
- **Config**: An entry in `lc/configs.toml` that links static files or runs a generator. You can place one config alone (for example `make -C lc config-sway`).
- **Generator**: A Python script (`gen_*.py`) that renders a Mako template with shared helpers from `gen_helpers.py`.
- **Host file**: A TOML file in `lc/hosts/<hostname>.toml` that overrides versions, providers, and `[config]` values for one machine.

You can install one dependency (`./lc dep ripgrep`) or place one config (`make -C lc config-sway`) without running the full setup.

## Supported distributions

- Arch Linux (and Arch derivatives via `ID_LIKE`)
- Ubuntu 24.04

## Requirements

- `python3` 3.11 or newer (Python standard library only for `lc`)
- `git`
- `sudo` (used only for distribution packages, `system-setup`, and `login-tty`)

## Directory layout

| Path | Purpose |
| --- | --- |
| `lc/` | The `lc` installer, recipes, distro files, host files, and tests. See [`lc/README.md`](lc/README.md). |
| `sway/` | Sway config template, generator, `fuzzel` config, and [`sway/KEYBINDINGS.md`](sway/KEYBINDINGS.md). |
| `waybar/` | Waybar JSONC and CSS templates and generators. |
| `alacritty/` | Alacritty template and generator. |
| `nvim/` | Neovim `init.lua` and `chromat` theme templates, generators, and `lazy-lock.json`. |
| `bashrcs/` | Shell startup files (`bash_profile.sh`, `session_env.sh`, `main.bashrc.sh`, and helpers). |
| `lsd/` | Static `lsd` config and color palette files. |
| `xdg-desktop-portal/` | Portal routing config for Sway (`sway-portals.conf`). |
| `chrome/policies/` | Managed Chromium/Chrome Memory Saver policy file. |
| `tools/` | Standalone helper scripts (for example `git_set_global_config.sh`). |
| `bin/` | Optional personal tools (for example `director`). |
| `gen_helpers.py` | Shared helper module imported by all generators. |
| `config.py` | Shared color palette imported by generators. |

## First-time setup on a new machine

WARNING: Steps 3, 6, and 7 run `sudo` commands that change system packages or system configuration. Review the printed commands before you confirm.

1. Clone this repository and enter its root directory:
   ```sh
   git clone https://github.com/varlogtim/linux_config.git
   cd linux_config
   ```
2. Preview the dependency plan for the current machine:
   ```sh
   make -C lc plan
   ```
3. Install the base distribution packages and runtime libraries:
   ```sh
   make -C lc bootstrap
   ```
4. Install all user-space dependencies:
   ```sh
   make -C lc deps
   ```
5. Generate the shell environment files and place all configs:
   ```sh
   make -C lc env configs
   ```
6. Review and run the root-only system setup steps (PAM file for `swaylock`, Chrome policy, Docker):
   ```sh
   make -C lc system-setup
   ```
   CAUTION: Answer `n` to `brightness-udev` if `brightnessctl` already works through `systemd-logind`.
7. Configure the machine to boot to a text TTY login instead of a graphical display manager:
   ```sh
   make -C lc login-tty
   ```
8. Log out of the current session and log back in on the TTY.
9. Start Sway from the TTY:
   ```sh
   ./sway_start.sh
   ```

## Host settings

Each host file lives at `lc/hosts/<hostname>.toml`, where `<hostname>` matches `hostname -s`.
When `make -C lc configs` runs, `lc` exports every key in the `[config]` table as an environment variable named `CFG_<KEY>`.
Generators read those variables through `cfg_str` and `cfg_flag` in `gen_helpers.py`.

| Key | Type | Default | Effect |
| --- | --- | --- | --- |
| `output_name` | string | `DP-1` | Sway output name for monitor mode and scale. |
| `output_mode` | string | `3840x2160@60Hz` | Sway output resolution and refresh rate. |
| `scale` | string | unset | Sway output scale factor (omitted when unset). |
| `adaptive_sync` | bool | `true` | Enable or disable `adaptive_sync` on the output. |
| `touchpad_scroll_factor` | string | `1.0` | Two-finger scroll distance multiplier in Sway. |
| `touchpad_accel` | string | unset | Touchpad `pointer_accel` from `-1.0` to `1.0` (omitted when unset). |
| `touchpad_tap` | bool | `true` | Enable or disable touchpad tap-to-click in Sway. |
| `screenshot_dir` | string | `~/screenshots` | Directory where Sway saves `grim` screenshots. |
| `personal_browser` | string | `firefox -P default-release` | Command launched by `Super+B` in Sway. |
| `work_browser` | string | `chromium --profile-directory='Profile 1' ...` | Command launched by `Super+Shift+B` in Sway. |
| `juggler` | bool | `true` | Include optional `juggler` bindings in Sway and module in Waybar. |

## Add a host

1. Find the short hostname of the machine:
   ```sh
   hostname -s
   ```
2. Create `lc/hosts/<hostname>.toml` with a `[config]` table and any per-host overrides:
   ```toml
   [config]
   output_name = "eDP-1"
   output_mode = "2256x1504@60Hz"
   scale = "1.0"
   ```
3. Preview the config changes without writing files:
   ```sh
   make -C lc configs DRY_RUN=1
   ```
4. Apply the configs:
   ```sh
   make -C lc configs
   ```

## Add or update a dependency

1. Draft a new recipe from an upstream Git repository:
   ```sh
   ./lc/lc new <name> <git-url> [arch=<pkg>] [ubuntu=<pkg>]
   ```
2. Review the generated file in `lc/deps/<name>.toml` and add its version pin to `lc/versions.toml`.
3. Add the recipe name to a group in `lc/groups.toml`.
4. Check for newer upstream releases against current pins:
   ```sh
   make -C lc outdated
   ```
5. To update a pinned version, edit `lc/versions.toml`. For binary providers, run `./lc/lc checksum <name>` and paste the result into `lc/checksums.toml`.

For full recipe syntax and build options, see [`lc/README.md`](lc/README.md).

## How configs are placed

`lc/configs.toml` lists every managed config.
Each file entry uses one of two kinds:

- `gen`: `lc` runs `python3 <src> --out <rendered>`, saves the rendered file under `~/.local/state/linux_config/rendered/`, and links the destination to it.
- `link`: `lc` links the destination directly to the static file in this repository.

Relative destinations resolve under `~/.config/`.
Destinations that start with `~/` resolve under `$HOME` (for example `~/.bashrc` and `~/.bash_profile`).
`lc` never overwrites an existing non-matching file or symlink; it renames the existing target to `<name>.lc-bak.<timestamp>` first.

## Shell environment

Bash reads different startup files depending on how the shell starts:

- `~/.bash_profile` (`bashrcs/bash_profile.sh`): Read by login shells (TTY login, `ssh`, `bash -l`). It sources `bashrcs/session_env.sh` only. It does not source `~/.bashrc`, so interactive settings cannot affect the TTY login shell.
- `bashrcs/session_env.sh`: Sets session-wide variables (`PATH`, `EDITOR`, `BROWSER`, `TZ`, `XDG_CURRENT_DESKTOP`) and sources `~/.config/linux_config/env.sh`.
- `~/.bashrc` (`bashrcs/main.bashrc.sh`): Read by interactive non-login shells. It sources `session_env.sh`, then loads aliases, completion, `fzf`, `direnv`, and the prompt.

Go tools installed with `go install` are placed on `PATH` through `~/go/bin`.
`GOROOT` is not set; the `go` binary locates its own root and downloads per-project toolchains from `go.mod` (`GOTOOLCHAIN=auto`).

## Common commands

Run these from the repository root (the root `Makefile` forwards targets to `lc/Makefile`):

| Command | Action |
| --- | --- |
| `make plan` | Show which provider and version each dependency will use. |
| `make doctor` | Check the status of every installed dependency. |
| `make deps` | Install all dependencies after printing the plan. |
| `make dep-<name>` | Install one dependency (for example `make dep-ripgrep`). |
| `make <group>` | Install one group from `lc/groups.toml` (for example `make cli`). |
| `make configs` | Render and link all managed configs. |
| `make config-<name>` | Render and link one config entry (for example `make config-sway`). |
| `make config-status` | Show whether each managed config link is linked, foreign, or missing. |
| `make env` | Write `~/.config/linux_config/env.sh` and systemd environment files. |
| `make system-setup` | Prompt for and run root-only system setup steps. |
| `make outdated` | List dependencies with newer upstream tags than `lc/versions.toml`. |

Add `DRY_RUN=1` to preview changes without modifying files. Add `YES=1` to skip confirmation prompts.

## Troubleshooting

**Programs launched by Sway cannot find tools in `~/.local/bin` (for example `cliphist`)**

1. Check that `~/.bash_profile` links to `bashrcs/bash_profile.sh`:
   ```sh
   make config-status
   ```
2. If the link is missing, run `make env configs`.
3. Exit Sway, log out of the TTY, and log back in so the login shell loads `session_env.sh` before Sway starts.

**Check dependency health**

Run `make doctor` to verify which dependencies are installed, which version is active, and where each binary came from.

**Test Sway input settings live before editing the host file**

Use `swaymsg` to test values in the running session:

```sh
swaymsg input type:touchpad scroll_factor 0.4
swaymsg input type:touchpad pointer_accel 0.3
```

After you choose values, save them in `lc/hosts/<hostname>.toml` and run `make config-sway`.

## Further reading

- [`lc/README.md`](lc/README.md): Detailed reference for the `lc` engine, recipes, profiles, and tests.
- [`sway/KEYBINDINGS.md`](sway/KEYBINDINGS.md): Complete list of Sway key bindings.
