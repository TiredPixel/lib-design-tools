include common.mk

UPGRADE_PIN_ARGS = Dockerfile .github/workflows/*.yml
UPGRADE_SUBMODULES = lib/shell-common
FORMAT_PATHS = .env.example .github .hadolint.yaml .mdformat.toml .yamllint.yaml \
	Dockerfile Dockerfile.lock README.md bin docker-compose.yml ruff.toml test tools
