# Paths here are found from this file's own location, so the same include works
# wherever the submodule sits.
DESIGN_TOOLS := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))

UPGRADE_PIN_ARGS ?= .github/workflows/*.yml
UPGRADE_STEPS ?=
UPGRADE_SUBMODULES ?= lib/design-tools

SHELL := bash
.SHELLFLAGS := -Eeuo pipefail -O inherit_errexit -O failglob -c

# Each bin/ script is named by path, so one missing, as a link is in a clone
# without its submodules, fails at exec rather than PATH finding another command
# of that name, such as coreutils' test, which passes having run nothing.

build:
	$(DESIGN_TOOLS)/lib/shell-common/docker/build-compose --profile test
# FORMAT_PATHS, which the including Makefile sets, names the directories and
# top-level files the format passes write, each bound over the image's copy,
# since what bin/format writes anywhere else is lost with the container.
format:
	test -n '$(FORMAT_PATHS)'
	docker compose run --rm --build -T $(foreach path,$(FORMAT_PATHS),-v ./$(path):/home/x/r/$(path)) \
		tooling bin/format
lint:
	docker compose --profile test run --rm --build -T tooling_test bin/lint
preview:
	docker compose --profile preview up --build preview
test:
	docker compose --profile test run --rm --build -T tooling_test bin/test $(TESTS)
# A clean tree first, since upgrade-post commits every tracked change. The mark
# lets upgrade-post commit, and upgrade-discard remove untracked files, only
# once an upgrade has begun.
upgrade-pre:
	test -z "$$(git status --porcelain --ignore-submodules=all)"
	git submodule sync $(UPGRADE_SUBMODULES) && git submodule update --init --checkout --recursive $(UPGRADE_SUBMODULES)
	$(DESIGN_TOOLS)/lib/shell-common/github/workflows-pending && mkdir -p tmp && touch tmp/upgrading
	$(DESIGN_TOOLS)/lib/shell-common/project/submodule-upgrade $(UPGRADE_SUBMODULES)
	$(DESIGN_TOOLS)/lib/shell-common/docker/upgrade $(UPGRADE_PIN_ARGS)
# One step at a time even under -j, since each needs the one before it done.
upgrade:
	$(MAKE) upgrade-pre
	for step in $(UPGRADE_STEPS); do $(MAKE) "$$step"; done
	$(MAKE) upgrade-post
upgrade-post:
	$(MAKE) upgrade-check
	$(MAKE) build
	$(MAKE) format
	$(MAKE) test
	$(MAKE) upgrade-commit
# Refuses, listing it, an untracked file docker/upgrade does not write, such as
# a credential.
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
UPGRADE_STEPS += dotx
# Built first, since run --build writes its progress to stdout. Through stdout,
# since the test service mounts nothing, and through a partial file, since a
# redirect into the template would empty it before a failed build.
dotx:
	docker compose --profile test build tooling_test
	mkdir -p tmp
	docker compose --profile test run --rm -T tooling_test bin/build-dotx > tmp/dotx.partial
	mv tmp/dotx.partial '$(DOTX)'
.PHONY: dotx
endif

ifdef DOCX
# The version and date the documents are stamped with, read on the host, since
# the image's copy of the tree holds no .git: lib/shell-common's version of the
# commit, which needs a tag in reach and ends -dirty where the tree has changes
# or untracked files, and the commit's date rather than the render's, so one
# version always carries one date however often it is rendered.
DOCX_VERSION ?= $(shell $(DESIGN_TOOLS)/lib/shell-common/project/version)
DOCX_DATE ?= $(shell git log -1 --no-show-signature --format=%cs)
# A version or date that cannot be read, as with no tag in reach or no .git,
# stops the render rather than stamp the documents with none; bin/build-docx
# renders an unstamped draft only when run directly. Built first, since run
# --build writes its progress to stdout. Through stdout as a tar, since the test
# service mounts nothing, rather than copied out of a container kept for it,
# which would need finding and removing by hand; and through a partial file,
# unpacked only once the run succeeds, so a run cut short writes no document.
# bin/build-docx --extract, on the host, puts the set in place of DOCX's, as its
# header gives.
docx:
	[ -n '$(DOCX_VERSION)' ] || { echo 'docx: no version to stamp' >&2; exit 1; }; [ -n '$(DOCX_DATE)' ] || { echo 'docx: no date to stamp' >&2; exit 1; }
	docker compose --profile test build tooling_test
	mkdir -p tmp
	docker compose --profile test run --rm -T tooling_test bin/build-docx --version '$(DOCX_VERSION)' --date '$(DOCX_DATE)' > tmp/docx.partial
	$(DESIGN_TOOLS)/bin/build-docx --extract '$(DOCX)' < tmp/docx.partial && rm tmp/docx.partial
.PHONY: docx
endif
