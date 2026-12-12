SHELL := bash
.SHELLFLAGS := -Eeuo pipefail -O inherit_errexit -O failglob -c

UPGRADE_SUBMODULES = lib/shell-common

build:
	lib/shell-common/docker/build-compose --profile test
format:
	docker compose --profile test run --rm --build -T tooling bin/format
lint:
	docker compose --profile test run --rm --build -T tooling_test bin/lint
test:
	docker compose --profile test run --rm --build -T tooling_test bin/test $(TESTS)
# A clean tree and library first, since upgrade-post commits every tracked
# change and the upgrade runs the library. The mark lets upgrade-post commit,
# and upgrade-discard remove untracked files, only once an upgrade has begun. A
# live workflow with a proposal is re-pinned once, in the proposal.
upgrade-pre:
	test -z "$$(git status --porcelain --untracked-files=normal --ignore-submodules=all)"
	git submodule sync $(UPGRADE_SUBMODULES) && git submodule update --init --checkout --recursive $(UPGRADE_SUBMODULES)
	test -z "$$(git -C lib/shell-common status --porcelain --untracked-files=normal)" && mkdir -p tmp && touch tmp/upgrading
	lib/shell-common/project/submodule-upgrade $(UPGRADE_SUBMODULES)
	lib/shell-common/docker/upgrade Dockerfile $(filter-out $(patsubst .github/workflows.new/%,.github/workflows/%,$(wildcard .github/workflows.new/*.yml)),$(wildcard .github/workflows/*.yml)) $(wildcard .github/workflows.new/*.yml) consumer.build.yml
# One step at a time even under -j, since each needs the one before it done.
upgrade:
	$(MAKE) upgrade-pre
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
	! git ls-files -o --exclude-standard -- Dockerfile.lock \
		| grep -Ev '^Dockerfile\.lock/[^/]+/(package(-lock)?\.json|requirements\.txt|amd64|arm64|snapshot\.sources)$$'
upgrade-commit:
	git add -A -- Dockerfile.lock
	git diff --quiet HEAD || git commit -a -m 'Upgrade pins'
	rm tmp/upgrading
upgrade-discard:
	git reset --hard
	git submodule update --checkout --recursive $(UPGRADE_SUBMODULES)
	test ! -e tmp/upgrading || git clean -fd -- Dockerfile.lock
	rm -f tmp/upgrading
.PHONY: build format lint test upgrade-pre upgrade upgrade-post \
	upgrade-check upgrade-commit upgrade-discard
