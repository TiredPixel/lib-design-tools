# This file's directory, wherever the submodule sits.
DESIGN_TOOLS := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))

UPGRADE_PIN_ARGS ?= $(if $(wildcard .github/workflows/*.yml),.github/workflows/*.yml)
UPGRADE_STEPS ?=
UPGRADE_SUBMODULES ?= lib/design-tools

SHELL := bash
.SHELLFLAGS := -Eeuo pipefail -O inherit_errexit -O failglob -c

build:
	$(DESIGN_TOOLS)/lib/shell-common/docker/build-compose --profile test
# FORMAT_PATHS, set by the including Makefile, names what bin/format writes,
# each bound over the image's copy; a write anywhere else is lost.
format:
	test -n '$(FORMAT_PATHS)'
	docker compose run --rm --build -T $(foreach path,$(FORMAT_PATHS),-v ./$(path):/home/x/r/$(path)) \
		tooling bin/format
lint:
	docker compose --profile test run --rm --build -T tooling_test bin/lint
preview:
	docker compose --profile preview up --build preview
# With what DOCX_RUN_ARGS binds, since the gate renders the documents.
test:
	docker compose --profile test run --rm --build -T $(DOCX_RUN_ARGS) tooling_test bin/test $(TESTS)
# A clean tree first, since upgrade-post commits every tracked change. The mark
# lets upgrade-post commit, and upgrade-discard clean, only mid-upgrade. Nothing
# to re-pin skips docker/upgrade, which would read ./Dockerfile, a link it
# refuses.
upgrade-pre:
	test -z "$$(git status --porcelain --ignore-submodules=all)"
	git submodule sync $(UPGRADE_SUBMODULES) && git submodule update --init --checkout --recursive $(UPGRADE_SUBMODULES)
	$(DESIGN_TOOLS)/lib/shell-common/github/workflows-pending && mkdir -p tmp && touch tmp/upgrading
	$(DESIGN_TOOLS)/lib/shell-common/project/submodule-upgrade $(UPGRADE_SUBMODULES)
	$(if $(UPGRADE_PIN_ARGS),$(DESIGN_TOOLS)/lib/shell-common/docker/upgrade $(UPGRADE_PIN_ARGS))
# In order even under -j; dotx last, since it reads the fonts a step may move.
upgrade:
	$(MAKE) upgrade-pre
	for step in $(UPGRADE_STEPS) $(if $(DOTX),dotx); do $(MAKE) "$$step"; done
	$(MAKE) upgrade-post
upgrade-post:
	$(MAKE) upgrade-check
	$(MAKE) build
	$(MAKE) format
	$(MAKE) test
	$(MAKE) upgrade-commit
# Refuses, listing it, an untracked file docker/upgrade does not write.
upgrade-check:
	test -e tmp/upgrading
	! git ls-files -o --exclude-standard -- Dockerfile.lock .github/workflows.new \
		| grep -Ev -e '^Dockerfile\.lock/[^/]+/(package(-lock)?\.json|requirements\.txt)$$' \
		-e '^\.github/workflows\.new/[^/.][^/]*\.ya?ml$$'
upgrade-commit:
	git add -A -- Dockerfile.lock $(wildcard .github/workflows.new)
	git diff --quiet HEAD || git commit -a -m 'Upgrade pins'
	rm tmp/upgrading
upgrade-discard:
	git reset --hard
	git submodule update --checkout --recursive $(UPGRADE_SUBMODULES)
	test ! -e tmp/upgrading || git clean -fd -- Dockerfile.lock .github/workflows.new
	rm -f tmp/upgrading
# Adds what it writes, since upgrade-commit commits only tracked files.
upgrade-fonts:
	docker compose run --rm --build -T -e GH_TOKEN -e GITHUB_TOKEN tooling_upgrade \
		$(DESIGN_TOOLS)/tools/fonts-upgrade src/fonts
	git add -A -- src/fonts
.PHONY: build format lint preview test upgrade-pre upgrade upgrade-post \
	upgrade-check upgrade-commit upgrade-discard upgrade-fonts

# After every other target, so that build stays the default goal.
ifdef DOTX
# Built first, since run --build writes its progress to stdout. Through stdout,
# since the test service mounts nothing, and through a partial file, since a
# redirect into the template would empty it before a failed build.
dotx:
	docker compose --profile test build tooling_test
	mkdir -p tmp $(dir $(DOTX))
	for file in $(DOTX); do \
		docker compose --profile test run --rm -T tooling_test bin/build-dotx "$$file" > tmp/dotx.partial; mv tmp/dotx.partial "$$file"; \
	done
.PHONY: dotx
endif

ifdef DOCX
# Read on the host, since the image's copy holds no .git; the commit's date
# rather than the render's, so one version always carries one date. Less the
# -dirty a changed tree adds, since the check below, reading the tree as
# project/version does, refuses any change but the rendered documents.
docx_commit_version = $(patsubst %-dirty,%,$(shell $(DESIGN_TOOLS)/lib/shell-common/project/version))
DOCX_VERSION ?= $(docx_commit_version)
DOCX_DATE ?= $(shell git log -1 --no-show-signature --format=%cs)
# Exported so the refusal's hint prints it as written, quotes and all.
export DOCX_RUN_ARGS ?=
# An unreadable version or date stops the render rather than stamp none, as does
# a change under the commit's version, which would stamp what the commit does
# not hold; the *.docx and *.dotx at the top of the directory DOCX resolves to
# are left out where it lies in the tree, since git cannot name one outside.
# Nothing checks what DOCX_RUN_ARGS binds, which takes the commit's version and
# date all the same unless DOCX_VERSION and DOCX_DATE are set.
# Built first, since run --build writes its progress to stdout; through stdout
# as a tar, since the test service mounts nothing but what DOCX_RUN_ARGS binds;
# through a partial file, so a run cut short writes no document.
docx:
	[ -n '$(DOCX_VERSION)' ] || { echo 'docx: no version to stamp' >&2; exit 1; }; [ -n '$(DOCX_DATE)' ] || { echo 'docx: no date to stamp' >&2; exit 1; }; [ '$(DOCX_VERSION)' != '$(docx_commit_version)' ] || { docs=$$(realpath -m --relative-to=. -- '$(DOCX)'); exclude=(); case $$docs in ..|../*) ;; *) exclude=(":(exclude,glob)$$docs/*.docx" ":(exclude,glob)$$docs/*.dotx") ;; esac; changes=$$(git status --porcelain --untracked-files=normal --ignore-submodules=none -- "$${exclude[@]}"); [ -z "$$changes" ] || { printf '%s\n' "$$changes" "docx: the tree has changes; set DOCX_VERSION, or render a draft by docker compose --profile test run --rm -T $$DOCX_RUN_ARGS tooling_test bin/build-docx --version '' --date '' > docx.tar" >&2; exit 1; }; }
	docker compose --profile test build tooling_test
	mkdir -p tmp
	docker compose --profile test run --rm -T $(DOCX_RUN_ARGS) tooling_test bin/build-docx --version '$(DOCX_VERSION)' --date '$(DOCX_DATE)' > tmp/docx.partial
	$(DESIGN_TOOLS)/bin/build-docx --extract '$(DOCX)' < tmp/docx.partial && rm tmp/docx.partial
.PHONY: docx
endif
