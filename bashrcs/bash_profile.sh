# ~/.bash_profile: read by bash login shells only (the TTY login, `ssh`, `bash -l`).
# Placed by `make -C lc configs` (configs.toml [configs.bash]).
#
# Sets the session environment before Sway starts, so Sway and the programs it
# launches find ~/.local/bin (cliphist, etc.).
#
# Only environment variables are loaded here (session_env.sh); ~/.bashrc is not
# sourced so interactive-shell settings cannot affect the TTY login console.
# Aliases and the prompt come from ~/.bashrc in interactive terminals.
#
# Note: while this file exists bash ignores ~/.profile.

_lc_bash_dir=$(dirname "$(realpath "${BASH_SOURCE[0]}")")
[ -r "$_lc_bash_dir/session_env.sh" ] && . "$_lc_bash_dir/session_env.sh"
unset _lc_bash_dir
