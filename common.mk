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
# lint and test are not here: CI runs test as the gate, so a check changes in
# bin/settings and a step goes before either as a prerequisite.
dt_own := build format preview dev dev-push docx dotx upgrade-fonts
$(foreach t,$(OWN_TARGETS),$(if $(filter $(t),$(dt_own)),,$(error OWN_TARGETS: common.mk has no target $(t) a repository may replace)))

# Read in the image too.
export DOCX_ROOTS ?= docs
export DOTX_OUT ?= dist
export DOTX_SOURCES ?= src/*.dotx.yml
# Read by Compose.
export DOCKERFILE ?= $(DESIGN_TOOLS)/Dockerfile
DOCX_OUT ?= dist
DOCX_RUN_ARGS ?=
# The key holds the name, which may hold a space; make cannot hold a path that
# does.
dt_submodules := $(shell git config -f .gitmodules --get-regexp '\.path$$' | sed 's/^.* //')
UPGRADE_PIN_ARGS ?= $(wildcard .github/workflows/*.yml .github/workflows/*.yaml)
# Run in order between upgrade-pre and upgrade-post; dotx last, since it reads
# the fonts upgrade-fonts moves.
UPGRADE_STEPS ?= $(if $(wildcard src/fonts/families.toml),upgrade-fonts) $(if $(wildcard $(DOTX_SOURCES)),dotx)
# Those checked out, which a .git file marks, since upgrade-pre initialises each
# it lists.
UPGRADE_SUBMODULES ?= $(foreach p,$(dt_submodules),$(if $(wildcard $(p)/.git),$(p)))

# For a target of the repository's own: the settings the image reads, the
# document roots' binds, and format's binds.
design_env = -e DOCX_ROOTS -e DOTX_OUT -e DOTX_SOURCES
# A -v for each of $(1) that exists, ending $(2), since Compose makes a missing
# path an empty directory.
dt_binds = $(foreach path,$(wildcard $(1)),-v ./$(path):/home/x/r/$(path)$(2))
design_doc_binds = $(call dt_binds,$(DOCX_ROOTS),:ro) $(DOCX_RUN_ARGS)
# Every top-level entry Git tracks or would add and the tree holds, less lib, the
# submodules and links, since Docker binds a link's target, so a write would
# leave the tree; bin/settings starts its search at each, so no write is lost.
# Read with -z, since git quotes a name it prints otherwise. A name holding a
# space, which make cannot bind, stops the listing; / ends one that succeeded,
# since make ignores the status of $(shell).
dt_top = $(shell git ls-files -z -co --exclude-standard | while IFS= read -r -d '' p; do p=$${p%%/*}; if [[ $$p == *' '* ]]; then echo "format: make cannot bind a name holding a space: $$p" >&2; exit 1; fi; [ -L "$$p" ] || printf '%s\n' "$$p"; done | LC_ALL=C sort -u && echo /)
dt_format_paths = $(if $(filter /,$(lastword $(1))),$(wildcard $(filter-out / lib $(dt_submodules),$(1))),$(error format: cannot list the tree's top-level entries))
dt_format_args = -e DESIGN_FORMAT_PATHS='$(1)' $(call dt_binds,$(1))
design_format_args = $(call dt_format_args,$(call dt_format_paths,$(dt_top)))

# Each .PHONY sits in its guard, so a name in OWN_TARGETS with no rule of the
# repository's fails rather than does nothing.
ifeq ($(filter build,$(OWN_TARGETS)),)
build:
	$(dt_lib)/docker/build-compose --profile test
.PHONY: build
endif
ifeq ($(filter format,$(OWN_TARGETS)),)
format:
	docker compose --profile test run --rm --build -T $(design_env) $(design_format_args) tooling $(DESIGN_TOOLS)/bin/format
.PHONY: format
endif
lint:
	docker compose --profile test run --rm --build -T $(design_env) $(design_doc_binds) tooling_test $(DESIGN_TOOLS)/bin/lint
test:
	docker compose --profile test run --rm --build -T $(design_env) $(design_doc_binds) tooling_test $(DESIGN_TOOLS)/bin/test $(TESTS)
.PHONY: lint test
# The tree as built, src bound read-only over it so an edit shows on a reload.
ifeq ($(filter preview,$(OWN_TARGETS)),)
preview:
	docker compose --profile preview run --rm --build --service-ports $(call dt_binds,src,:ro) preview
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
# wrote add, since --check-tree refuses any other change. DOCX_DRAFT stamps
# nothing and checks nothing. Built first, since run --build writes progress to
# stdout; through stdout as a tar and a partial file, so a run cut short writes
# no document.
dt_commit_version = $(patsubst %-dirty,%,$(shell $(dt_lib)/project/version))
DOCX_VERSION ?= $(dt_commit_version)
DOCX_DATE ?= $(shell git log -1 --no-show-signature --format=%cs)
DOCX_DRAFT ?=
# Where make dotx writes to the same folder, its *.dotx are dotx's; each folder
# resolved where it exists, so a link to the other reads as the same.
dt_where = $(or $(realpath $(1)),$(abspath $(1)))
dt_keep = $(if $(filter $(call dt_where,$(DOCX_OUT)),$(call dt_where,$(DOTX_OUT))),--keep-dotx)
ifeq ($(filter docx,$(OWN_TARGETS)),)
docx:
	$(if $(DOCX_DRAFT),,[ -n '$(DOCX_VERSION)' ] || { echo 'docx: no version to stamp' >&2; exit 1; }; [ -n '$(DOCX_DATE)' ] || { echo 'docx: no date to stamp' >&2; exit 1; }; [ '$(DOCX_VERSION)' != '$(dt_commit_version)' ] || $(DESIGN_TOOLS)/bin/build-docx --check-tree '$(DOCX_OUT)' $(dt_keep))
	mkdir -p tmp && docker compose --profile test build tooling_test
	docker compose --profile test run --rm -T $(design_env) $(design_doc_binds) tooling_test $(DESIGN_TOOLS)/bin/build-docx --version '$(if $(DOCX_DRAFT),,$(DOCX_VERSION))' --date '$(if $(DOCX_DRAFT),,$(DOCX_DATE))' > tmp/docx.partial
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
	docker compose --profile test run --rm --build -T -e GH_TOKEN -e GITHUB_TOKEN $(call dt_binds,src/fonts) tooling_upgrade $(DESIGN_TOOLS)/tools/fonts-upgrade src/fonts
	git add -A -- src/fonts
.PHONY: upgrade-fonts
endif

# lib-shell-common's Upgrading the library; OWN_TARGETS refuses these names.
# Checks the library out on a fresh clone, since make first runs the rule for an
# included file that is missing; under make -B, which runs it every time, the
# test leaves a checkout already there alone. upgrade-pre also refuses a change
# anywhere in this checkout, not only in its library, since the upgrade runs it.
$(dt_lib)/upgrade.mk:
	test -e $(dt_lib)/.git || git -C $(DESIGN_TOOLS) submodule update --init lib/shell-common
include $(dt_lib)/upgrade.mk
upgrade-pre: dt_upgrade_clean
dt_upgrade_clean:
	test -z "$$(git -C $(DESIGN_TOOLS) status --porcelain --untracked-files=normal)"
.PHONY: upgrade-pre dt_upgrade_clean
