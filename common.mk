# Included by the Makefile of a repository taking lib-design-tools, whose
# compose.yml includes consumer.compose.yml. A variable below is a default the
# repository sets after the include. A repository replacing a target that sits
# in an ifeq below lists it in OWN_TARGETS before the include, which leaves this
# one out. Names starting dt_ are this file's own.
SHELL := bash
.SHELLFLAGS := -Eeuo pipefail -O inherit_errexit -O failglob -c
# Not the first rule read, which an own build would make format.
.DEFAULT_GOAL := build

# This file's folder, wherever the submodule sits; Compose reads it.
export DESIGN_TOOLS := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
dt_lib := $(DESIGN_TOOLS)/lib/shell-common
# lint and test are not here: CI runs test as the gate, so a check, or test's
# lint through test_lint, changes in bin/settings and a step goes before either
# as a prerequisite.
dt_own := build format preview dev dev-push docx dotx upgrade-fonts
$(foreach t,$(OWN_TARGETS),$(if $(filter $(t),$(dt_own)),,$(error OWN_TARGETS: common.mk has no target $(t) a repository may replace)))

# Read in the image too. The document roots, template sources and fonts folder
# are none until the repository names them. These and DOCKERFILE are exported,
# so a sub-make, such as each step of make upgrade, finds its parent's in the
# environment; = rather than ?= sets this file's own default over that, and over
# any value set before the include.
export DOCX_ROOTS =
export DOTX_OUT = dist
export DOTX_SOURCES =
export FONTS_DIR =
# Read by Compose.
export DOCKERFILE = $(DESIGN_TOOLS)/Dockerfile
DOCX_OUT ?= dist
# The key holds the name, which may hold a space; make cannot hold a path that
# does.
dt_submodules := $(shell git config -f .gitmodules --get-regexp '\.path$$' | sed 's/^.* //')
UPGRADE_PIN_ARGS ?= $(wildcard .github/workflows/*.yml .github/workflows/*.yaml)
# Run in order between upgrade-pre and upgrade-post, each where its setting is
# made; dotx last, since it reads the fonts upgrade-fonts moves.
UPGRADE_STEPS ?= $(if $(FONTS_DIR),upgrade-fonts) $(if $(DOTX_SOURCES),dotx)
# Those checked out, which a .git file marks, since upgrade-pre initialises each
# it lists.
UPGRADE_SUBMODULES ?= $(foreach p,$(dt_submodules),$(if $(wildcard $(p)/.git),$(p)))

# For a target of the repository's own: the settings the image reads. Each
# service's mounts are the repository's mounts.yml's.
design_env = -e DOCX_ROOTS -e DOTX_OUT -e DOTX_SOURCES -e FONTS_DIR
# Stops a recipe reading documents where the repository still sets
# DOCX_RUN_ARGS, which nothing passes now; read as the recipe runs, after the
# repository's own settings.
dt_doc_mounts = $(if $(DOCX_RUN_ARGS),$(error DOCX_RUN_ARGS: gone; mount each folder it bound read-only under tooling_test in mounts.yml))

# Each .PHONY sits in its guard, so a name in OWN_TARGETS with no rule of the
# repository's fails rather than does nothing.
ifeq ($(filter build,$(OWN_TARGETS)),)
build:
	$(dt_lib)/docker/build-compose --profile test
.PHONY: build
endif
ifeq ($(filter format,$(OWN_TARGETS)),)
format:
	docker compose --profile test run --rm --build -T $(design_env) tooling $(DESIGN_TOOLS)/bin/format
.PHONY: format
endif
lint:
	$(dt_doc_mounts)docker compose --profile test run --rm --build -T $(design_env) tooling_test $(DESIGN_TOOLS)/bin/lint
test:
	$(dt_doc_mounts)docker compose --profile test run --rm --build -T $(design_env) tooling_test $(DESIGN_TOOLS)/bin/test $(TESTS)
.PHONY: lint test
ifeq ($(filter preview,$(OWN_TARGETS)),)
preview:
	docker compose --profile preview run --rm --build --service-ports preview
.PHONY: preview
endif
# The per-branch .dev image CI caches and pushes, under .dockerrepo's name.
ifeq ($(filter dev,$(OWN_TARGETS)),)
dev:
	$(dt_lib)/docker/build --file $(DOCKERFILE) --build-arg DESIGN_TOOLS=$(DESIGN_TOOLS) dev
.PHONY: dev
endif
ifeq ($(filter dev-push,$(OWN_TARGETS)),)
dev-push:
	$(dt_lib)/docker/build --file $(DOCKERFILE) --build-arg DESIGN_TOOLS=$(DESIGN_TOOLS) dev --push
.PHONY: dev-push
endif

# Read on the host, since the image holds no .git; the commit's date, so one
# version carries one date; less the -dirty that the documents the last render
# wrote add, since --check-tree refuses any other change. A stamped render, of
# whatever version, needs a clean tree; DOCX_DRAFT stamps nothing and checks
# nothing. Built first, since run --build writes progress to stdout; through
# stdout as a tar and a partial file, so a run cut short writes no document.
DOCX_VERSION ?= $(patsubst %-dirty,%,$(shell $(dt_lib)/project/version))
DOCX_DATE ?= $(shell git log -1 --no-show-signature --format=%cs)
DOCX_DRAFT ?=
# Where make dotx writes to the same folder, its *.dotx are dotx's; each folder
# resolved where it exists, so a link to the other reads as the same.
dt_where = $(or $(realpath $(1)),$(abspath $(1)))
dt_keep = $(if $(filter $(call dt_where,$(DOCX_OUT)),$(call dt_where,$(DOTX_OUT))),--keep-dotx)
ifeq ($(filter docx,$(OWN_TARGETS)),)
docx:
	$(if $(DOCX_DRAFT),,[ -n '$(DOCX_VERSION)' ] || { echo 'docx: no version to stamp' >&2; exit 1; }; [ -n '$(DOCX_DATE)' ] || { echo 'docx: no date to stamp' >&2; exit 1; }; $(DESIGN_TOOLS)/bin/build-docx --check-tree '$(DOCX_OUT)' $(dt_keep))
	mkdir -p tmp && docker compose --profile test build tooling_test
	$(dt_doc_mounts)docker compose --profile test run --rm -T $(design_env) tooling_test $(DESIGN_TOOLS)/bin/build-docx --version '$(if $(DOCX_DRAFT),,$(DOCX_VERSION))' --date '$(if $(DOCX_DRAFT),,$(DOCX_DATE))' > tmp/docx.partial
	$(DESIGN_TOOLS)/bin/build-docx --extract '$(DOCX_OUT)' $(dt_keep) < tmp/docx.partial && rm tmp/docx.partial
.PHONY: docx
endif
# Every template source, or with TEMPLATE=NAME that one, adding it and removing
# nothing.
ifeq ($(filter dotx,$(OWN_TARGETS)),)
dotx:
	mkdir -p tmp && docker compose --profile test build tooling_test
	docker compose --profile test run --rm -T $(design_env) tooling_test $(DESIGN_TOOLS)/bin/build-dotx $(if $(TEMPLATE),'$(TEMPLATE)') > tmp/dotx.partial
	$(DESIGN_TOOLS)/bin/build-dotx --extract '$(DOTX_OUT)' $(if $(TEMPLATE),--add) < tmp/dotx.partial && rm tmp/dotx.partial
.PHONY: dotx
endif
# Adds what it writes, since upgrade-commit commits only tracked files.
ifeq ($(filter upgrade-fonts,$(OWN_TARGETS)),)
upgrade-fonts:
	[ -n '$(FONTS_DIR)' ] || { echo 'upgrade-fonts: FONTS_DIR names no fonts folder' >&2; exit 1; }
	docker compose --profile test run --rm --build -T -e GH_TOKEN -e GITHUB_TOKEN tooling_upgrade $(DESIGN_TOOLS)/tools/fonts-upgrade '$(FONTS_DIR)'
	git add -A -- '$(FONTS_DIR)'
.PHONY: upgrade-fonts
endif

# lib-shell-common's Upgrading the Library; OWN_TARGETS refuses these names.
# Checks the library out on a fresh clone, since make first runs the rule for an
# included file that is missing. The -c settings refuse to fetch it unencrypted,
# as the library's own scripts do. Under make -B, which runs it every time, the
# test leaves a checkout already there alone. upgrade-pre also refuses a change
# anywhere in this checkout, not only in its library, since the upgrade runs it.
$(dt_lib)/upgrade.mk:
	test -e $(dt_lib)/.git || git -C $(DESIGN_TOOLS) -c protocol.http.allow=never -c protocol.git.allow=never -c protocol.ftp.allow=never submodule update --init lib/shell-common
include $(dt_lib)/upgrade.mk
upgrade-pre: dt_upgrade_clean
dt_upgrade_clean:
	test -z "$$(git -C $(DESIGN_TOOLS) status --porcelain --untracked-files=normal)"
.PHONY: upgrade-pre dt_upgrade_clean
