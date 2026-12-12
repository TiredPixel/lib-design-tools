SHELL := bash
.SHELLFLAGS := -Eeuo pipefail -O inherit_errexit -O failglob -c

# A live workflow with a proposal is re-pinned once, in the proposal.
UPGRADE_PIN_ARGS = Dockerfile $(filter-out $(patsubst .github/workflows.new/%,.github/workflows/%,$(wildcard .github/workflows.new/*.yml)),$(wildcard .github/workflows/*.yml)) $(wildcard .github/workflows.new/*.yml) consumer.build.yml

build:
	lib/shell-common/docker/build-compose --profile test
format:
	docker compose --profile test run --rm --build -T tooling bin/format
lint:
	docker compose --profile test run --rm --build -T tooling_test bin/lint
test:
	docker compose --profile test run --rm --build -T tooling_test bin/test $(TESTS)
# Checks the library out on a fresh clone, since make first runs the rule for an
# included file that is missing. Under make -B, which runs it every time, the
# test leaves a checkout already there alone.
lib/shell-common/upgrade.mk:
	test -e lib/shell-common/.git || git submodule update --init lib/shell-common
include lib/shell-common/upgrade.mk
.PHONY: build format lint test
