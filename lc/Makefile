# Make wrapper for lc commands: `make dep-sway SWAY_VERSION=1.11` runs `./lc dep sway SWAY_VERSION=1.11`.
# All logic lives in ./lc (Python, standard library only).
SHELL := /bin/bash
LC    := $(patsubst %/,%,$(dir $(abspath $(firstword $(MAKEFILE_LIST)))))/lc
# every NAME=VALUE given on the make command line goes to lc, quoted
VARS  := $(foreach v,$(sort $(filter-out MAKEFLAGS SHELL,$(.VARIABLES))),$(if $(filter command line,$(origin $(v))),'$(v)=$($(v))'))
.DEFAULT_GOAL := help
ifeq ($(shell command -v python3),)
$(error lc needs python3 >= 3.11 (standard library only). Install it first: sudo apt-get install python3 / sudo pacman -S python)
endif
.PHONY: help doctor plan deps outdated bootstrap bootstrap-print system-setup system-setup-print env list configs config-status groups login-tty login-revert
help doctor deps outdated bootstrap bootstrap-print system-setup system-setup-print env list configs config-status login-tty login-revert:
	@$(LC) $@ $(VARS)
plan:   ; @$(LC) plan $(VARS)
groups: ; @$(LC) list --groups $(VARS)
# make new NAME=lsd URL=https://github.com/lsd-rs/lsd [arch=lsd ubuntu=lsd] [FORCE=1] [DRY_RUN=1]
.PHONY: new
new:
	@test -n "$(NAME)" -a -n "$(URL)" || { echo "usage: make new NAME=<dep> URL=<git-url> [arch=pkg] [ubuntu=pkg] [FORCE=1] [DRY_RUN=1]" >&2; exit 2; }
	@$(LC) new '$(NAME)' '$(URL)' $(filter-out 'NAME=% 'URL=%,$(VARS))
PER_DEP := dep build install use uninstall info check version checksum pack plan pending toolpath
$(foreach c,$(PER_DEP),$(eval $(c)-%: ; @$$(LC) $(c) $$* $$(VARS)))
config-%: ; @$(LC) configs $* $(VARS)
# anything else (a group name such as `make wayland-core`) goes to lc as a command
%: ; @$(LC) $@ $(VARS)
