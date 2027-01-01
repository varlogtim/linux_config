##########################################
# Session environment first
#
# PATH and the other session-wide variables live in session_env.sh, shared with
# ~/.bash_profile (which sway's TTY login reads). Read it before anything else in
# this file so later `command -v` checks (lsd, direnv, ...) see ~/.local/bin, ~/bin,
# Go and Krew.
BASHRC_DIR=$(dirname "$(realpath "${BASH_SOURCE[0]}")")
[ -r "${BASHRC_DIR}/session_env.sh" ] && source "${BASHRC_DIR}/session_env.sh"

# Emacs mode
set -o emacs


export TERMINFO="/usr/share/terminfo"

# Aliases
# The Linux console (TERM=linux, a bare TTY) uses a bitmap font without Nerd Font
# glyphs, so lsd's icons would show as boxes there: keep lsd, drop the icons.
if [ "$TERM" = linux ] && command -v lsd >/dev/null 2>&1; then
    alias ls='lsd --icon never'
elif command -v lsd >/dev/null 2>&1; then
    alias ls='lsd'
else
    alias ls='ls --color=always'
fi
alias cp='cp -v'
alias mv='mv -v'
alias rm='rm -iv'
alias less='less -R'
alias grepc='grep --color=always'
alias ct='ctags -R -o ~/.cache/ctags ./'
alias k='kubectl'
alias dt='date +"%Y%m%dT%H%M%S"'
alias topmem='top -bn1 -o%MEM | head -n 20'
alias wlc='wl-copy'

# TODO:
# - Break specific components out into separate bashrc files and/or functions.
# - Create a script which populates direnv files with specific versions of utils.
#   (done for python: pyvenv.bashrc.sh / $PY_VENVS; still TODO for go/node/java)


##########################################
# Global Environment Setup
#

### bash-completion
BASH_COMPLETION='/usr/share/bash-completion/bash_completion'
if [ -e ${BASH_COMPLETION} ]; then
    source ${BASH_COMPLETION}
fi

### Bash History
HISTSIZE=100  # commands in memory
HISTFILESIZE=100000  # commands in history file.
# NOTE: fzf searches the history file, so no need to increase in memory histsize.
shopt -s histappend  # append to HISTFILE instead of overwriting.
# Hack to merge history across terminals.
# NOTE: a command has to be run in the terminal in order for them to sync.
#
# I actually don't like this ... I need to think of something else...
# I get value out of having separate histories in my bash sessions.
# The real reason why I wanted these merged is to search command history from +1days ago.
# I think that I can solve this problem a different way.
# PROMPT_COMMAND="history -a; history -c; history -r; $PROMPT_COMMAND"

### Fuzzy Finder
# TODO: clean this up
if [ -e /usr/share/fzf/key-bindings.bash ]; then
    source /usr/share/fzf/key-bindings.bash
else
    # Ubuntu path
    if [ -e /usr/share/doc/fzf/examples/key-bindings.bash ]; then
        source /usr/share/doc/fzf/examples/key-bindings.bash
    else
        echo "Couldn't find fzf bash key-bindings"
    fi
fi
if [ -e /usr/share/fzf/completion.bash ]; then
    source /usr/share/fzf/completion.bash
else
    # Ubuntu path
    if [ -e /usr/share/bash-completion/completions/fzf ]; then
        source /usr/share/bash-completion/completions/fzf
    else
        echo "Couldn't find fzf bash completions"
    fi
fi

### Direnv
if [ -x "$(command -v direnv)" ]; then
    eval "$(direnv hook bash)"  # hack to only eval the _direnv_hook() functions
fi

### Title and direnv hook reset.
# There is an issue with a semi colon being printed trying to single line multiple PROMPT_COMMAND functions.
# Therefore, we need to make a single function.
# This sets %title (the raw window title). Sway title_format (see
# title.bashrc.sh / the `wt` command) then prepends any workstream label.
# NOTE: use printf + a bare BEL (\007). The old form "\0007;" printed a stray
# ';' into the title, which then leaked into Sway's %title.
update_title() {
    printf '\033]0;%s@%s:%s\007' "${USER}" "${HOSTNAME}" "${PWD}"
}

prompt_wrapper() {
    # Only defined when direnv was found above; skip it on machines without direnv.
    declare -F _direnv_hook >/dev/null && _direnv_hook
    update_title
    date -R
    echo
}

PROMPT_COMMAND=prompt_wrapper

### Git Config: set once via tools/git_set_global_config.sh, not on every shell start.


##########################################
# Global Language Paths
#
# TODO: 
#  - setup direnvs for each, where appropriate.
#  - create well-named symlinks, i.e., global -> somever
#

# NVM for Node.js
# https://github.com/nvm-sh/nvm
export NVM_DIR="$HOME/.nvm"
[ -s "$NVM_DIR/nvm.sh" ] && \. "$NVM_DIR/nvm.sh"  # This loads nvm
[ -s "$NVM_DIR/bash_completion" ] && \. "$NVM_DIR/bash_completion"  # This loads nvm bash_completion

# Golang, Java, ~/.local/bin and Krew PATH entries live in session_env.sh
# (read at the top of this file).

##########################################
# Extended Bashrcs:
#
# TODO:
# - Add host specific bashrc
# BASHRC_DIR is set at the top of this file.

# Prompt
if [ -f "${BASHRC_DIR}/prompt.bashrc.sh" ]; then
    source "${BASHRC_DIR}/prompt.bashrc.sh"
fi

# Per-terminal workstream titles (wt / pusht / popt)
if [ -f "${BASHRC_DIR}/title.bashrc.sh" ]; then
    source "${BASHRC_DIR}/title.bashrc.sh"
fi

# Python venvs outside the source tree ($PY_VENVS, pyvenv-create/use/adopt/ls)
if [ -f "${BASHRC_DIR}/pyvenv.bashrc.sh" ]; then
    source "${BASHRC_DIR}/pyvenv.bashrc.sh"
fi

# Work Aliases
if [ -f "${BASHRC_DIR}/work.bashrc.sh" ]; then
    source "${BASHRC_DIR}/work.bashrc.sh"
fi
