# Thin wrapper that delegates targets to lc/Makefile.
.DEFAULT_GOAL := help

.PHONY: help doctor plan deps outdated bootstrap bootstrap-print system-setup system-setup-print env list configs config-status groups login-tty login-revert
help doctor plan deps outdated bootstrap bootstrap-print system-setup system-setup-print env list configs config-status groups login-tty login-revert:
	@$(MAKE) --no-print-directory -C lc $@

%:
	@$(MAKE) --no-print-directory -C lc $@
