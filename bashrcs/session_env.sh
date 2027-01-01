# Session environment: every variable that should be set for the whole login session,
# not just for interactive shells.
#
# Read by:
#   ~/.bash_profile  (bashrcs/bash_profile.sh) in login shells, i.e. the TTY login that
#                    runs `sway`. Sway and everything it launches (keybindings, exec lines,
#                    waybar, the clipboard watcher) inherit this environment.
#   ~/.bashrc        (bashrcs/main.bashrc.sh) in every interactive shell, so a terminal
#                    that was not started from that login still gets the same values.
#
# Rules for this file: only variable assignments. No aliases, no output, nothing that can
# fail, prompt or hang, because it runs on the TTY login, the rescue console when sway
# does not start. Safe to read more than once (nothing is added twice).

path_prepend() {
    case ":$PATH:" in
        *":$1:"*) ;;
        *) PATH="$1${PATH:+:$PATH}" ;;
    esac
}

# PATH, listed lowest to highest precedence (the last one ends up first).
# Golang
# curl -LO https://go.dev/dl/go1.24.1.linux-amd64.tar.gz
export GOROOT="$HOME/tmp/golang/go-1.24.1"
export GOPATH="$HOME/tmp/golang/go_roots/go-1.24.1"
path_prepend "$GOROOT/bin"
path_prepend "$GOPATH/bin"

path_prepend "$HOME/bin"
path_prepend "/usr/lib/jvm/java-11-openjdk/bin"   # Java
path_prepend "$HOME/.local/bin"                   # lc-managed apps (lsd, direnv, fzf, cliphist, ...)
path_prepend "${KREW_ROOT:-$HOME/.krew}/bin"      # Krew (kubectl plugins)
export PATH
unset -f path_prepend

# lc's generated environment (`make -C lc env`): ~/.local/bin on PATH (already there from
# above, so the order is kept), plus XDG_DATA_DIRS, XCURSOR_PATH, TERMINFO_DIRS, MANPATH and
# PKG_CONFIG_PATH so sway, portals and notifications find icons, D-Bus services and portal
# files that lc built into ~/.local. Some of its lines append unconditionally, so it is
# read once per session; LINUX_CONFIG_ENV marks that it was.
if [ -z "${LINUX_CONFIG_ENV:-}" ] && [ -r "$HOME/.config/linux_config/env.sh" ]; then
    . "$HOME/.config/linux_config/env.sh"
    export LINUX_CONFIG_ENV=1
fi

export TZ='America/New_York'
export XDG_CURRENT_DESKTOP=sway
export BROWSER="/usr/bin/firefox"
export EDITOR=nvim
export CSCOPE_EDITOR=nvim
export KUBE_EDITOR=nvim
