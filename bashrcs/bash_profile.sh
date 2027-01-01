# ~/.bash_profile: read by bash login shells only (the TTY login, `ssh`, `bash -l`).
# Placed by `make -C lc configs` (configs.toml [configs.bash]).
#
# Sway is started from the TTY login shell, and login shells do not read ~/.bashrc.
# Without this file sway only had the system PATH from /etc/profile, so anything it
# launched from ~/.local/bin (cliphist for the clipboard history, director, jug, ...)
# silently failed with "command not found".
#
# This file only sets the session environment (session_env.sh). It deliberately does
# NOT source ~/.bashrc: the TTY is the rescue console when sway does not start, and an
# interactive-shell setting that errors, exits or hangs must not break it. Aliases and
# the prompt come from ~/.bashrc in every terminal opened inside sway.
#
# Note: while this file exists bash ignores ~/.profile.

_lc_bash_dir=$(dirname "$(realpath "${BASH_SOURCE[0]}")")
[ -r "$_lc_bash_dir/session_env.sh" ] && . "$_lc_bash_dir/session_env.sh"
unset _lc_bash_dir
