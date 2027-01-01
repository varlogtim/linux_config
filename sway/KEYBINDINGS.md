# Sway Key Bindings

Generated from `sway/template.config`; update this file when you change a binding.

`Super` is `Mod4` (`$mod`).

## Applications and launchers

| Keys | Action |
| --- | --- |
| `Super+Return` | Open the Alacritty terminal. |
| `Super+Shift+Return` | Open the Alacritty terminal. |
| `Super+B` | Open the personal browser (`firefox -P default-release`). |
| `Super+Shift+B` | Open the work browser (`chromium` on Profile 1). |

## Windows and focus

| Keys | Action |
| --- | --- |
| `Super+H` | Move focus left. |
| `Super+J` | Move focus down. |
| `Super+K` | Move focus up. |
| `Super+L` | Move focus right. |
| `Super+Shift+H` | Move the focused window left. |
| `Super+Shift+J` | Move the focused window down. |
| `Super+Shift+K` | Move the focused window up. |
| `Super+Shift+L` | Move the focused window right. |
| `Super+Shift+Q` | Close the focused window. |
| `Super+Left-Drag` | Move a floating window (`floating_modifier`). |
| `Super+Right-Drag` | Resize a floating window (`floating_modifier`). |

## Workspaces

| Keys | Action |
| --- | --- |
| `Super+1` .. `Super+9`, `Super+0` | Switch to workspace 1 through 9 or workspace 0. |
| `Super+Shift+1` .. `Super+Shift+9`, `Super+Shift+0` | Move the focused container to workspace 1 through 9 or workspace 0. |

## Layout

| Keys | Action |
| --- | --- |
| `Super+S` | Set the current container to stacking layout. |
| `Super+E` | Toggle the current container between horizontal and vertical split. |
| `Super+M` | Split the current container horizontally. |
| `Super+V` | Split the current container vertically. |
| `Super+N` | Clear the split direction on the current container. |
| `Super+F` | Toggle fullscreen on the focused window. |
| `Super+Shift+Space` | Toggle the focused window between tiling and floating mode. |
| `Super+Space` | Toggle focus between the tiling area and the floating area. |
| `Super+A` | Move focus to the parent container. |
| `Super+Shift+Minus` | Move the focused window to the scratchpad. |
| `Super+Minus` | Show the next scratchpad window or hide the focused scratchpad window. |

## Resize mode

Press `Super+R` to enter resize mode.

| Keys | Action |
| --- | --- |
| `H` | Shrink container width by 30 px. |
| `J` | Grow container height by 30 px. |
| `K` | Shrink container height by 30 px. |
| `L` | Grow container width by 30 px. |
| `Return` | Exit resize mode. |
| `Escape` | Exit resize mode. |

## Clipboard

| Keys | Action |
| --- | --- |
| `Super+Ctrl+P` | Open clipboard history in `fuzzel` and copy the selected entry to the regular clipboard. |

## Screenshots

| Keys | Action |
| --- | --- |
| `Print` | Select an area with `slurp`, save a PNG screenshot with `grim`, and send a notification. |
| `Scroll_Lock` | Capture the full screen with `grim`, save a PNG screenshot, and send a notification. |

## Audio, brightness, and media keys

These bindings also work while the screen is locked (`--locked`).

| Keys | Action |
| --- | --- |
| `XF86AudioMute` | Toggle mute on the default audio output. |
| `XF86AudioLowerVolume` | Lower the default audio output volume by 5%. |
| `XF86AudioRaiseVolume` | Raise the default audio output volume by 5%. |
| `XF86AudioMicMute` | Toggle mute on the default microphone input. |
| `XF86MonBrightnessDown` | Decrease screen brightness by 5%. |
| `XF86MonBrightnessUp` | Increase screen brightness by 5%. |

## Notifications

| Keys | Action |
| --- | --- |
| `Pause` | Toggle Do Not Disturb mode in `swaync`. |
| `Super+Pause` | Toggle the `swaync` notification panel. |

## Session

| Keys | Action |
| --- | --- |
| `Super+Escape` | Lock the screen with `swaylock`. |
| `Super+Shift+C` | Reload the Sway configuration. |
| `Super+Shift+E` | Open the confirmation bar to exit Sway. |

## Recording, dictation, and workstreams

| Keys | Action |
| --- | --- |
| `Super+Ctrl+R` | Start or stop screen recording in the `screen` layout (`director`). |
| `Super+Ctrl+Shift+R` | Start or stop screen recording in the `pip` layout (`director`). |
| `Super+Ctrl+Pause` | Pause or resume the active screen recording (`director`). |
| `Super+Ctrl+I` | Start or stop speech-to-text typing (`dictator`). |
| `Super+Ctrl+N` | Record a dictated note into the active workstream or default notes directory (`jug dictate`). |
| `Super+T` | Open the workstream picker (`juggler`; only when juggler is on in the host file, via `~/.config/sway/juggler.conf`). |
| `Super+Shift+T` | Toggle the workstream slot (`juggler`; only when juggler is on in the host file, via `~/.config/sway/juggler.conf`). |
| `Super+W` | Enter workstream mode (`juggler`; only when juggler is on in the host file, via `~/.config/sway/juggler.conf`). |
