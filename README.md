# lib-design-tools

Tools for a design system, a design built on one, or a repository of documents: generating a palette's CSS and JSON, checking and previewing pages, moving vendored fonts, checking glyph coverage, building and checking Word templates, and rendering Markdown to DOCX against one, with the image, Compose services, runners, and make targets that run them. A repository takes it as a submodule, includes its make and Compose files, and keeps eight small files of its own. Every convention is a default the repository can change (*Changing a default*); the guards are the strictest, kept unless its own needs call for something else (*Changing a guard*). Each tool's `--help`, or the docstring at its head, gives its options and what it checks.

## Adding the tools to a repository

The host needs Docker with Compose 2.26 or newer, git, GNU make 3.82 or newer, for `.SHELLFLAGS` (GNU make's NEWS, read 11 Dec 2026), and Bash 4.4 or newer, for `inherit_errexit` (lib-shell-common's *Adding the Library to a Repository*); `make docx` and `make dotx` also need `tar` and GNU `mv`, `make docx` GNU `realpath`, and `make upgrade` what lib-shell-common's *Adding the Library to a Repository* lists for `docker/` and `project/`.

```sh
git submodule add https://github.com/TiredPixel/lib-design-tools.git lib/design-tools
git submodule update --init --recursive lib/design-tools
```

Each clone of the repository is made with `git clone --recurse-submodules`, since without `lib/design-tools` checked out `make` stops on the `Makefile`'s include; `git submodule update --init --recursive` mends a clone made without it.

### The eight files

- `.gitmodules`, which `git submodule add` writes.

- `Makefile`, the include, then any setting or target of the repository's own (*Changing a default*):

  ```make
  include lib/design-tools/common.mk
  ```

- `compose.yml`:

  ```yaml
  ---
  include:
    - path:
        - lib/design-tools/consumer.compose.yml
        - mounts.yml
      project_directory: .
  ```

- `mounts.yml`, copied from `lib/design-tools/consumer.mounts.yml`: what each service mounts from the tree, in Compose's short syntax. Each entry names a path the repository has, since Compose makes a missing one an empty directory. `make format` writes to the tree through `tooling`'s mounts, and what it writes anywhere else stays in the container's copy, so they name each directory and top-level file it formats, and no make file.

- `.gitignore`, adding `/dist/*.docx` where rendered documents are not committed:

  ```text
  # The .env files and Compose overrides hold a checkout's settings, not the
  # tree's; the make targets keep their working files in tmp/.
  /.env*
  /compose.*.yml
  /docker-compose.*.yml
  /tmp/
  ```

- `.dockerrepo`, the image `make dev` tags and `make dev-push` pushes, such as `ghcr.io/OWNER/REPO`.

- `.github/workflows/ci.yml` and `.github/workflows/review.yml`, copies (*Running CI*).

An optional `bin/settings` names the sets `make lint` and `make format` check, as `md_files() { md_found; }`, the palette, and the tests folder, and the `Makefile` the document roots, template sources, and fonts folder (*The default layout*); with none named, the checks take only any built template left in `DOTX_OUT`, beside those lib-shell-common runs outside any set (*Checking a repository*).

### The default layout

Only `src/`, which `make preview` opens, and `dist/`, where the builds write, are defaults. Each other path is read only where the repository names it, in the `Makefile` or `bin/settings`, as its row gives, and one named that is missing fails `make test`; the examples below use these paths.

| Path                                      | Holds                                                                           | Named by                          | Read by                                                                    |
| ----------------------------------------- | ------------------------------------------------------------------------------- | --------------------------------- | -------------------------------------------------------------------------- |
| `src/`                                    | pages, design files and assets; `src/index.html`, the page `make preview` opens | always                            | lint, `make preview`                                                       |
| `src/NAME.dotx.yml`                       | a Word template's source                                                        | `DOTX_SOURCES = src/*.dotx.yml`   | `make dotx`, writing `dist/NAME.dotx`; lint                                |
| `src/palette/palette.yml`                 | a palette                                                                       | `palette=src/palette/palette.yml` | lint and `make format`, writing `palette.json` and `palette.css` beside it |
| `src/fonts/families.toml`                 | vendored fonts                                                                  | `FONTS_DIR = src/fonts`           | `make upgrade-fonts`, run by `make upgrade`                                |
| `src/fonts/SHA256SUMS`                    | the vendored fonts' checksums                                                   | `FONTS_DIR = src/fonts`           | lint; `make upgrade-fonts`, writing it                                     |
| `docs/NAME.md`, `docs/NAME.yml`           | a document and its sidecar                                                      | `DOCX_ROOTS = docs`               | `make test`'s draft render; `make docx`, writing `dist/NAME.docx`          |
| `docs/NAME/LANG.md`, `docs/NAME/LANG.yml` | a translation of `docs/NAME.md` and its sidecar                                 | `DOCX_ROOTS = docs`               | `make test`'s draft render; `make docx`, writing `dist/NAME.LANG.docx`     |
| `test/`                                   | pytest tests                                                                    | `test_dir='test'`                 | `make test`                                                                |
| `lib/` and every submodule                | others' files                                                                   | always                            | nothing: never checked or formatted                                        |

Built templates are committed, since lint, the gate and `make docx` read them from the tree and CI never builds them; rendered documents may be.

Two sidecars carry what differs per template and per document, each key failing the run where it is unknown:

- a template source, `src/NAME.dotx.yml`: the design system, tokens, part folders, logo, embedded and checked fonts, literal colours, and whether documents render against it and its glyphs and fields are checked (*Building a Word template*)
- a document's sidecar, `ROOT/NAME.yml`, or a translation's, `ROOT/NAME/LANG.yml`: its title, language, category, subtitle, author, version label, date format, template, kind, opening, contents and render options, each winning over the repository's `docx_render_args` (*Rendering Markdown to DOCX*).

### The image and its services

`lib/design-tools/Dockerfile` builds `dev`, the toolchain, pandoc and headless Chromium included, run as the unprivileged user `x`, and `test`, which adds a copy of the repository's tree at `/home/x/r`; `lib/design-tools/Dockerfile.dockerignore` keeps dot paths, Compose overrides and `tmp/` out of it. It installs its Debian packages and its Python and npm tools from the locks in `lib/design-tools/Dockerfile.lock` (lib-shell-common's *Locking Distribution Packages* and *Locking Python and npm Tools*). Its `org.opencontainers.image.source` label names the repository that builds it, so building it needs that repository's remote on GitHub (lib-shell-common's *Building and Pushing Images*).

`consumer.compose.yml` runs each service from `test`, mounting over the copy only what `mounts.yml` gives it:

- `tooling` runs `make format`, with no network, writing through its mounts.
- `tooling_test` runs lint, the gate and the builds, with no network, reading the copy, and `no_proxy` set to `*`, so a test reaches a loopback server past any proxy Docker passes in.
- `tooling_upgrade` runs `make upgrade-fonts`, with a network, writing through its mount of `FONTS_DIR`.
- `preview` serves the tree for `make preview`, `src` mounted read-only so an edit shows on a reload.

Every target works with no `.env`. To change a setting for one checkout, `cp lib/design-tools/consumer.env.example .env` and set it there:

- `DC_BIND_USER`, the user `tooling` and `tooling_upgrade` run as, the image's own where empty; `0:0` where Docker is rootless, so `make format` and `make upgrade-fonts` write to the tree as the host user.
- `DC_GID` and `DC_UID`, the image user's ids, 1000; the host user's where Docker is rootful and they differ, followed by `make build`.
- `DC_PREVIEW_ALLOWED_HOSTS`, the host names, space-separated, `make preview` answers to besides `localhost` and an IP address, none where empty (*Previewing pages*).
- `DC_PREVIEW_HOST` and `DC_PREVIEW_PORT`, where `make preview` publishes its port, `127.0.0.1` and `0`, one Docker assigns.
- `PYTEST_XDIST_AUTO_NUM_WORKERS`, the workers pytest-xdist's `-n auto` starts, one for each CPU the container may use where empty.

## Changing a default

Most defaults change in one of three ways; the rest by a file the repository owns, as its row says.

- **A Makefile variable,** set after `include lib/design-tools/common.mk`: `=` replaces, `+=` extends, `NAME =` empties; `make NAME=value` overrides for one run. A path in a variable takes no spaces.

- **A check's setting,** in an optional `bin/settings`, Bash, sourced after the defaults: an array set again (`=( )`) or extended (`+=( )`), or a function defined again. A default restated there no longer follows the library's later changes. lib-shell-common's *Linting and Formatting a Repository* covers its own arrays, sets and helpers, `found FIND-TEST...` among them; `design_lint`, `design_format` and `$tools`, the library's `tools/`, are available too. It opens with ShellCheck's shell directive, and each assignment the file does not read itself takes its own disable, since the runners read it:

  ```bash
  # shellcheck shell=bash
  # shellcheck disable=SC2034 # Read by the runners.
  palette=design/colours.yml
  ```

- **A target of the repository's own,** for `build`, `format`, `preview`, `dev`, `dev-push`, `docx`, `dotx` or `upgrade-fonts`: named in `OWN_TARGETS` before the `include` and written after it; `common.mk` leaves its own out, and refuses any other name. It may use `$(DESIGN_TOOLS)`, the submodule's path, and `$(design_env)`, the settings the image reads; a service's mounts are `mounts.yml`'s. `lint`, `test` and the upgrade targets cannot be replaced; a step goes before any target as a rule with no recipe. checkmake does not follow the `include`, so each target is declared `.PHONY`:

  ```make
  OWN_TARGETS = preview
  include lib/design-tools/common.mk
  preview:
  	docker compose --profile preview run --rm --build --service-ports preview lib/design-tools/tools/preview-serve --address=0.0.0.0 --port=8080 --root=. --start=/pages/
  test: projects-check
  projects-check:
  	bin/projects-check
  .PHONY: preview projects-check test
  ```

| Default                                                                                                                                                                                                                                                             | Change it with                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| No documents rendered                                                                                                                                                                                                                                               | `DOCX_ROOTS = docs`, rendered at its top level; several: `DOCX_ROOTS = docs alpha/docs`; only those checked out: `DOCX_ROOTS = docs $(wildcard alpha/docs)`. A listed root that is missing stops `make docx` and `make test`                                                                                                                                                                                                                                                                                                                                                                                          |
| Documents rendered to `dist`, beside the built templates; `make docx` owns its `*.docx`, and refuses a `kind: template` document while it shares the folder                                                                                                         | `DOCX_OUT = out`, with `ci.yml`'s upload paths and any `.gitignore` line                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| No documents outside the tree                                                                                                                                                                                                                                       | `- ../handbook/docs:/home/x/r/handbook:ro` under `tooling_test` in `mounts.yml`, with `DOCX_ROOTS = handbook`; CI needs the same files at that path                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| Cover stamped with the commit's version and date; refused on a changed tree                                                                                                                                                                                         | `make docx DOCX_VERSION=2.0 DOCX_DATE=2026-01-31`; unstamped: `make docx DOCX_DRAFT=1`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `docx-render` options: none                                                                                                                                                                                                                                         | `docx_render_args=(--author 'Example Author' --number-headings)`; options: `--author`, `--version-label`, `--date-format`, `--opening`, `--no-contents`, `--no-smart`, `--character-styles`, `--nbsp-digit-groups`, `--number-headings`, `--new-page-chapters`, `--header-title`, `--list-styles`                                                                                                                                                                                                                                                                                                                     |
| Templates found: `DOTX_OUT/NAME.dotx` for each template source, and `SUB/dist/NAME.dotx` for each `SUB/src/NAME.dotx.yml` in a submodule, less one setting `pandoc: false`                                                                                          | `docx_templates() { printf '%s\0' lib/house/out/*.dotx; }`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| No template sources                                                                                                                                                                                                                                                 | `DOTX_SOURCES = src/*.dotx.yml`, a word matching nothing stopping `make lint`, `make test` and `make dotx`; where not `src/*.dotx.yml`, repositories taking this one set `docx_templates`                                                                                                                                                                                                                                                                                                                                                                                                                             |
| Templates built to `dist`; `make dotx` owns its `*.dotx`                                                                                                                                                                                                            | `DOTX_OUT = templates`, with the upload paths; repositories taking this one set `docx_templates`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| Built templates committed                                                                                                                                                                                                                                           | ignore them in `.gitignore` and add `make dotx` before `make test` in `ci.yml`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| Paths no check takes and `make format` leaves: lib-shell-common's `skip_paths`, such as `lib`, every submodule, and each `*.lock` (its *Linting and Formatting a Repository*)                                                                                       | `skip_paths+=(vendor 'src/legacy/*.css')`, each a path or `find -path` glob from the root, pruned with all below it                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| No set checked (*Checking a repository*)                                                                                                                                                                                                                            | each set to check as its search: `yaml_files() { yaml_found; }`; another search: `md_files() { found -name '*.md' -o -name '*.markdown'; }`; key order kept: `yaml_unsorted_files() { printf '%s\0' conf/order.yml; }`                                                                                                                                                                                                                                                                                                                                                                                                |
| Every check runs                                                                                                                                                                                                                                                    | `skip_checks=(glyph-check)`, each named as a failed run names it: this repository's `palette-generate`, `prettier-svg`, `references-check`, `render-check`, `fonts-check`, `glyph-check`, `ooxml-check`, `dotx`, `dotx-stale`, `build-docx`, and `pytest`, or lib-shell-common's (its README)                                                                                                                                                                                                                                                                                                                         |
| External resources refused                                                                                                                                                                                                                                          | `references_check_args=()`; stricter: `references_check_args+=(--require-integrity)`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `render-check` options: none                                                                                                                                                                                                                                        | `render_check_args=(--timeout-s 30 --budget-ms 500)`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| Site root `.` for the page checks and preview                                                                                                                                                                                                                       | `site_root=site`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| Preview opens `/src/`, showing `src` live                                                                                                                                                                                                                           | an own `preview`, as above                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| No palette                                                                                                                                                                                                                                                          | `palette=src/palette/palette.yml`, writing `palette.json` and `palette.css` beside it, prefix `palette`, a missing one failing lint and `make format`; other outputs or prefix: `skip_paths+=(dist/brand.css dist/brand.json)`, and `lint_extra() { design_lint; check palette-generate "$tools/palette-generate" design/c.yml --prefix brand --json dist/brand.json --css dist/brand.css --check; }` with the same in `format_extra() { design_format; …; }` less `--check`                                                                                                                                          |
| Templates and documents checked: each template source's                                                                                                                                                                                                             | another: `lint_extra() { design_lint; check ooxml-check "$tools/ooxml-check" --pandoc vendor/House.dotx; }`; `glyph-check` likewise                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| Built templates compared with a build of each template source                                                                                                                                                                                                       | some: `compared_sources() { printf '%s\0' src/Letter.dotx.yml; }`; none: `compared_sources() { :; }`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| Fonts checked against their `SHA256SUMS`: `FONTS_DIR`, failing where it is missing or holds none                                                                                                                                                                    | others: `summed_fonts() { printf '%s\0' assets/fonts lib/brand/fonts; }`; none: `summed_fonts() { :; }`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| No tests                                                                                                                                                                                                                                                            | `test_dir='test'`, a missing folder failing the gate                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| pytest options: `pytest_args` (*Testing a design in Python*)                                                                                                                                                                                                        | `pytest_args+=(--maxfail=1)`; a root `pytest.ini` is also read, but its `filterwarnings` exceptions lose to `-W error`: `pytest_args+=(-W 'ignore::UserWarning')`                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| No network for tooling                                                                                                                                                                                                                                              | a `network.yml` listed after `lib/design-tools/consumer.compose.yml` in `compose.yml`'s `include` `path`, as below                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| Preview on `127.0.0.1`, a port Docker assigns; UID and GID 1000; bind user; pytest workers                                                                                                                                                                          | `.env` (*The image and its services*)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| No fonts folder                                                                                                                                                                                                                                                     | `FONTS_DIR = src/fonts`, with `- ./src/fonts:/home/x/r/src/fonts` under `tooling_upgrade` in `mounts.yml`: `make upgrade-fonts` moves it, lint checks it against its `SHA256SUMS` and the `glyph` set against it; `check-fonts` in each template source checked against it                                                                                                                                                                                                                                                                                                                                            |
| Upgrade steps: `upgrade-fonts` where `FONTS_DIR` is set, then `dotx` where `DOTX_SOURCES` is                                                                                                                                                                        | `UPGRADE_STEPS += notes`, `notes` being a target of the repository's own that ends `git add -A -- PATH...` for what it writes                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Files re-pinned: `.github/workflows/*.yml` and `*.yaml`                                                                                                                                                                                                             | `UPGRADE_PIN_ARGS += compose.yml`; an own image: `UPGRADE_PIN_ARGS += Dockerfile`, its `Dockerfile.lock` committed with it                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| Submodules moved: those checked out; `make upgrade` initialises each it lists                                                                                                                                                                                       | `UPGRADE_SUBMODULES = lib/design-tools`, leaving the rest where they are                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| Image `lib/design-tools/Dockerfile`, with `Dockerfile.dockerignore`                                                                                                                                                                                                 | other exclusions: `DOCKERFILE = Dockerfile`, a root link to `lib/design-tools/Dockerfile`, and a `.dockerignore` copied from `lib/design-tools/Dockerfile.dockerignore` with lines added                                                                                                                                                                                                                                                                                                                                                                                                                              |
| Tool configs: this repository's `ruff.toml` and `checkmake.ini`, and lib-shell-common's options: yamllint's defaults save one space before an inline comment, mdformat's `--wrap no`, ShellCheck's `-x -P SCRIPTDIR`, and ruff's `PERF`, `RUF100`, and `E501` rules | one at the root: `ruff.toml`, `.ruff.toml`, `pyproject.toml`, `.yamllint*`, `.mdformat.toml`, `.shellcheckrc`, `.hadolint.y*ml`, `.prettierrc*`, `.taplo.toml`, `.editorconfig`, `.github/actionlint.yaml`, `checkmake.ini`; a ruff config or `checkmake.ini` replaces this repository's whole, and a `.yamllint`, `.yamllint.yaml`, `.yamllint.yml`, or `.mdformat.toml` drops yamllint's or mdformat's option, while ShellCheck's and ruff's apply alongside its config; the options themselves: `yamllint_args`, `mdformat_args`, `shellcheck_args`, and `ruff_args` in `bin/settings` (lib-shell-common's README) |
| Submodule at `lib/design-tools`                                                                                                                                                                                                                                     | the path in the `Makefile`'s and `compose.yml`'s `include` and in `ci.yml`; outside `lib/`, an own `.dockerignore` keeps its `tmp/` and Compose overrides out                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| CI: branch `latest`, `ubuntu-latest`, 15 minutes, LFS, artifact `documents`                                                                                                                                                                                         | edit `ci.yml`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |

`network.yml`:

```yaml
---
services:
  tooling_test:
    network_mode: bridge
```

A plain `docker compose run` reads none of the Makefile's settings and stops, so the checks run through make.

## Changing a guard

These defaults guard the repository's secrets, token and tree. A repository keeps each as it is unless its own needs call for something else, and one departing from a guard keeps what it protects safe itself.

- **The review gate** (`review.yml`, copied whole, and its `review` environment): keeps an unreviewed pull request from running with the repository's secrets.
- **`ci.yml`'s token limits** (each of its jobs' `permissions`, `persist-credentials: false`, the `cache` job's `if:`): keep a pull request's code from writing with the token. A job the repository adds sets its own, on the same pattern.
- **`make lint` and `make test`:** CI runs `make test` as the gate; a check changes in `bin/settings`, as does the gate's lint, defining `test_lint` again as lib-shell-common's README gives, and a step goes before either. `OWN_TARGETS` takes neither name, so a repository wanting another gate copies what it needs of `common.mk` in place of the `include`.
- **`make upgrade`'s refusals and commit:** it commits every tracked change and runs the library's code, so it refuses to start on any change, staged or untracked, or a changed library checkout, and commits tracked files only, with each new file `git add -N` marks, as `docker/upgrade` does each lock it writes, as `Upgrade pins`.
- **The image's layout:** its tree at `/home/x/r` and user `x`, which a repository changes only by building an image of its own; `tmp/` for working files; `make format` writing to the tree through `tooling`'s mounts, which `skip_paths` narrows.

## Running the make targets

`common.mk` runs every recipe, the `Makefile`'s own included, in Bash with `-Eeuo pipefail`, `inherit_errexit` and `failglob`.

- `make build`, the default – the image, through Compose.
- `make lint` – the checks (*Checking a repository*).
- `make test` – the gate: lint, a draft render of the documents where `DOCX_ROOTS` names a root, then pytest where `test_dir` names a folder; `make test TESTS='test/test_a.py test/test_b.py'` runs those tests alone.
- `make format` – the formatters, writing to the tree.
- `make preview` – *Previewing pages*.
- `make docx` – *Rendering Markdown to DOCX*; `DOCX_VERSION`, `DOCX_DATE` or `DOCX_DRAFT=1` for one run.
- `make dotx` – *Building a Word template*; `make dotx TEMPLATE=NAME` builds `NAME.dotx` alone, adding it and removing nothing.
- `make dev` – the `.dev` image, under `.dockerrepo`'s name, its cache taken from the registry; `make dev-push` pushes it.
- `make upgrade-fonts` – *Upgrading fonts*.
- `make upgrade` -- lib-shell-common's *Upgrading the Library*, its `UPGRADE_PIN_ARGS` the workflows by default.

Where an upgrade step stops, fix it, then run it and each later step with `make STEP`, then `make upgrade-post`; where the build, format or tests fail, fix them, then `make upgrade-post`. `make upgrade-discard` abandons the upgrade instead, discarding every change to a tracked file, returning each submodule to the commit the tree records and removing each new file added to the index, `git add -N` included; an untracked file nothing added stays.

## Running CI

```sh
mkdir -p .github/workflows
cp lib/design-tools/consumer.ci.yml .github/workflows/ci.yml
cp lib/design-tools/lib/shell-common/github/review.yml .github/workflows/review.yml
```

A repository whose copy is an earlier release's `.github/workflows/build.yml` deletes it, since two workflows named `CI` share one concurrency group and cancel each other.

`ci.yml` runs on each pull request to `latest`, each push to it and each tag: once the `cache` job has pushed the `.dev` image or been skipped, it builds the image from the cache, then `make build` and `make test`, and renders and uploads the documents; its `workflows` job fails while a workflow proposal waits (lib-shell-common's *Checking for Workflow Proposals in CI*), its `cache` job pushes the `.dev` image on a push to a branch, its `lfs` job checks no new commit stores a raw file at a path `.gitattributes` route to Git LFS (lib-shell-common's *Checking Files Stay in Git LFS*), and its `pins` job checks the submodules' pins and those of `.github/workflows/*.yml` are reachable from what they track (lib-shell-common's *Checking Pins Are Reachable*), blocking a merge where a ruleset requires its check. In the copy:

- With no documents, drop *Render documents*, *Upload documents* and the `upload-artifact` `# TRACK USES` line; otherwise the upload paths follow `DOCX_OUT` and `DOTX_OUT`.
- The `workflows` job, lib-shell-common's *Checking for Workflow Proposals in CI*, is optional; a ruleset requiring `build` requires its check too.
- The `lfs` job is optional, serving only where `.gitattributes` route files to Git LFS; a ruleset requiring `build` requires its check too.
- The `pull_request` branches, runner, timeouts, LFS and upload may be edited, as may the branch *Check the library's pin* fetches, to match one `.gitmodules` names for `lib/design-tools`, and the `lib/design-tools` paths follow the submodule; the template's jobs keep their token limits (*Changing a guard*), and the `push` branches stay the default branch alone, so only it writes the cache later builds take layers from.
- The `build` job's `needs` and `if:` may be dropped, so it runs beside `cache` from the layers an earlier push left; with no cache image, drop them, the `cache` job, `make dev` and `.dockerrepo`.
- Where tags release nothing, the `tags` trigger and *Check tag* may be dropped.
- A repository may add jobs of its own, each with its own `permissions`, such as one on a tag that builds the documents and attaches them to the tag's GitHub release with `contents: write`.
- A job added that waits on `build` checks its own needs' results, as `if: ${{ !cancelled() && needs.build.result == 'success' }}`, since a job whose `if:` has no status check function runs only where every job it needs, directly or through others, succeeded, and `cache` is skipped on tags and pull requests.
- With private submodules, the `pins` job, like each job, mints a token for its checkout (lib-shell-common's *Checking Out Private Submodules in CI*) and gives it to *Check pins are reachable* as `GH_TOKEN`.

`review.yml` needs its app, environment and ruleset (lib-shell-common's *Setting a Repository Up*). `make upgrade` re-pins both copies' actions; any other change to either template reaches the repository only when it copies the template again.

## Checking a repository

`make lint` runs `lib/design-tools/bin/lint`, and `make format` `lib/design-tools/bin/format`, links to lib-shell-common's runners, so each reads the library's `bin/settings` and then the repository's own. A set runs only where the repository's `bin/settings` defines it, most often as its search, such as `yaml_files() { yaml_found; }`, the workflows included, as `workflow_files() { workflow_found; }`; lint fails where `group_vars/*/*vault.yml` files exist and `vault_files`, as `vault_files() { vault_found; }`, is undefined. A search finds every regular file under the root its tests match, less `skip_paths`; a link is never taken, so no rewrite reaches the file it points to. A set defined that names nothing fails the run. The searches are lib-shell-common's, which its *Linting and Formatting a Repository* gives with the names each takes, save those this repository defines for the sets below. `make format` writes to the tree through `tooling`'s mounts (lib-shell-common's *Linting and Formatting a Repository*).

| Set                                                                                                                                                            | Search                                                | Files                                                                                           | Checked by                                                                             |
| -------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------- | ----------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------- |
| `shell_files`, `docker_files`, `compose_files`, `make_files`, `yaml_files`, `toml_files`, `md_files`, `dotenv_files`, `python_files`, `js_files`, `html_files` | lib-shell-common's `SET_found`, such as `shell_found` | lib-shell-common's                                                                              | as lib-shell-common's README gives                                                     |
| `json_files`                                                                                                                                                   | `json_found`, lib-shell-common's                      | lib-shell-common's, less the palette's                                                          | jq with sorted keys                                                                    |
| `css_files`                                                                                                                                                    | `css_found`                                           | lib-shell-common's, less the palette's                                                          | Prettier                                                                               |
| `svg_files`                                                                                                                                                    | `svg_found`                                           | `*.svg`                                                                                         | Prettier with `@prettier/plugin-xml`                                                   |
| `xml_files`                                                                                                                                                    | `xml_found`                                           | `*.xml`                                                                                         | `xmlwf "${xmlwf_args[@]}"`, lint only, since Word takes a part's whitespace as content |
| `references_files`                                                                                                                                             | `references_found`                                    | `*.html`, `*.css`, less the palette's                                                           | `tools/references-check "${references_check_args[@]}" --root "$site_root"`, lint only  |
| `render_files`                                                                                                                                                 | `render_found`                                        | `*.html`                                                                                        | `tools/render-check "${render_check_args[@]}" --root "$site_root"`, lint only          |
| `glyph_files`                                                                                                                                                  | `glyph_found`                                         | `*.html`, `*.css`, `*.prompt.md`, less those under `.github/`, as GitHub Copilot's prompt files | `tools/glyph-check --fonts DIR` for each folder `glyph_fonts` gives, lint only (below) |

`references-check` fails a local reference that does not resolve under `site_root`, and one whose fragment names no id, or `<a>` name, in the HTML file it targets, the file holding it for a lone fragment in HTML, or no id in the SVG file it targets. `render-check` fails a page that, rendered in headless Chromium, fails a load, a fetch or XMLHttpRequest answered with an error status included, is refused something by its Content Security Policy, throws an uncaught error or unhandled rejection, calls `console.error`, or links an icon the served tree lacks. Each tool's docstring gives the rest.

A repository defines lib-shell-common's other sets, such as `yaml_unsorted_files`, `yaml_lint_files`, `json_ordered_files`, `envrc_files`, `kube_files` and `ansible_files`, as its README gives. Left untooled: INI, ignore, Git attribute and plain-text files.

The design passes, run by lib-shell-common's `lint_extra` and `format_extra` hooks through `design_lint` and `design_format`:

- **The palette,** where `palette` names one, none by default, a missing one failing both: `make format` runs `tools/palette-generate` after every other pass, and `make lint` runs it with `--check` (*Generating a palette*).
- **The fonts,** in each folder `summed_fonts` gives, by default `FONTS_DIR` where the `Makefile` sets it: `tools/fonts-check`, failing on a folder that is missing or holds no `SHA256SUMS`, on a listed file missing or not matching its checksum, as a font edited by hand or a Git LFS pointer in a font's place, and on any other file but `README.md`, `RELEASES` and `families.toml` (*Upgrading fonts*).
- **The pages' glyphs,** where `bin/settings` defines the `glyph` set: `tools/glyph-check` over the set against each folder `glyph_fonts` gives, by default `FONTS_DIR` where set, else each template source's `DESIGN_SYSTEM/CHECK_FONTS`, a folder two share checked once. With neither, lint fails, so a repository whose pages use the reader's own fonts leaves the set undefined.
- **Each template source** `DOTX_SOURCES` matches, none by default, a word matching nothing failing lint (*Building a Word template*): `tools/ooxml-check --fonts DESIGN_SYSTEM/CHECK_FONTS DOTX_OUT/NAME.dotx`, with `--pandoc` unless the source sets `pandoc: false` and `--no-fields` where it sets `fields: false`, then, unless it sets `glyphs: false`, `tools/glyph-check --fonts DESIGN_SYSTEM/CHECK_FONTS` over the source itself, the `*.xml` in its `source` folders and each document and translation in the document roots, with its sidecar, read whole. `ooxml-check` checks a template's parts against each other, as its docstring gives, reports a list id defined twice, and checks that each `DOCPROPERTY` field shows the property it names as its stored text, which Word shows until it updates the field, cased as a `\* Upper`, `Lower`, `Caps` or `FirstCap` switch after the name sets it, and fails one with any other `\*` switch but `MERGEFORMAT` and `CHARFORMAT`, and one inside another field's stored result, unless `--no-fields` is given; `--pandoc` also checks for the style ids pandoc's DOCX writer reads, and `--fonts DIR` that each face a style names is one a TrueType file in `DIR` names. `glyph-check` fails where a face in `DIR` lacks a character the files use, a Markdown or HTML file's counting those its character references, as `&nbsp;`, stand for, and a document's and its sidecar's also counting the curly quotes, primes, dashes, ellipsis and no-break space that `smart` and `nbsp-digit-groups` may make of them (*Rendering Markdown to DOCX*).
- **Each built template** `DOTX_OUT/NAME.dotx` that exists for a source `compared_sources` gives, by default each template source: a build of the source compared with it byte for byte, failing where they differ until `make dotx` rebuilds it. A repository building its templates another way, or with a template whose build differs from machine to machine, gives fewer or none (*Changing a default*). A name it gives that `DOTX_SOURCES` does not match fails, naming it, since a typo would otherwise drop its template from the comparison unseen.
- **Each `*.dotx` at the top of `DOTX_OUT`,** where it exists: failing, as `dotx-stale`, where no template source builds it, as one left by a source renamed or removed, until it is removed, as `make dotx` does while a template source remains.

A run that bypasses make, such as a plain `docker compose run`, has no `DOCX_ROOTS`, `DOTX_OUT`, `DOTX_SOURCES` or `FONTS_DIR` and stops where one is read. A `bin/settings` that still defines a setting of a release with links stops every run, naming it (*Migrating from a release with links*).

## Previewing pages

`make preview` serves `site_root` through `tools/preview-serve`, from the image's copy with each folder `mounts.yml` mounts under `preview` read-only over it, `src/` by default, so an edit there shows on reload and one anywhere else needs `make preview` again. `/` redirects to `/src/`, so a site's index is `src/index.html`. `docker compose port preview 8080` prints the address it publishes, which `DC_PREVIEW_HOST` and `DC_PREVIEW_PORT` set. It answers 421 to a request whose `Host` is not `localhost`, an IP address or a name in `DC_PREVIEW_ALLOWED_HOSTS`, so a site whose name is rebound to that address cannot read the tree. Another folder is another entry there; another start page takes a `preview` target of the repository's own (*Changing a default*), with `pages` in the example mounted under `preview` in `mounts.yml`.

## Generating a palette

`tools/palette-generate YAML --prefix P --json OUT --css OUT` writes a palette's JSON, the YAML in its own key order with a `$comment` naming its source, and its CSS, a `:root` rule with a custom property for each colour; `--check` writes nothing and fails with a diff where either is stale. A colour is a string leaf starting with `#`, which must be `#RGB`, `#RGBA`, `#RRGGBB` or `#RRGGBBAA`, quoted, since YAML reads an unquoted `#` as a comment. Its property is `--`, `P`, a hyphen and its key path joined by hyphens, lowercased, with `_` as `-` and list items numbered from 1, so `greys: {warm: [a, b]}` with prefix `x` gives `--x-greys-warm-1` and `--x-greys-warm-2`. A prefix that is not a lowercase CSS name, an empty leaf, a YAML with no colour or whose top level is not a mapping, a name holding anything but lowercase letters, digits, hyphens and non-ASCII characters, and two leaves sharing a name fail the run. Booleans are YAML 1.2's, so `yes`, `no`, `on`, `off` and dates stay strings, and merge keys are expanded in both outputs alike.

`make format` writes `NAME.json` and `NAME.css` beside the palette `palette` names in `bin/settings`, as `palette=src/palette/palette.yml`, none by default, with prefix `NAME`, and `make lint` fails where either is stale; a palette named that is missing fails both. No other set takes them, since another formatter would rewrite them.

## Upgrading fonts

`make upgrade-fonts` runs `tools/fonts-upgrade` on `FONTS_DIR`, which the `Makefile` sets, as `FONTS_DIR = src/fonts`, in the `tooling_upgrade` service, with `GH_TOKEN` and `GITHUB_TOKEN` passed in, writing through the mount of that folder `mounts.yml` gives it there, then stages the folder for the upgrade's commit; it fails where `FONTS_DIR` is empty, as by default. `make upgrade` runs it where `UPGRADE_STEPS` names it, by default where `FONTS_DIR` is set. The folder holds the fonts and licences, `SHA256SUMS`, `RELEASES` and `families.toml`, as `tools/fonts-upgrade`'s docstring gives. `RELEASES` holds a line for each family, `OWNER/REPO TAG` for one following a repository's releases and `OWNER/REPO/PATH COMMIT` for one following a folder; tools outside the library read it, as for a third-party notices page, so its format changes only as a breaking change.

## Building a Word template

`make dotx` builds a Word template from each template source `DOTX_SOURCES` matches, none by default, so a repository building templates sets it, as `DOTX_SOURCES = src/*.dotx.yml`, a word matching nothing stopping `make dotx` and lint; it builds through `tools/dotx.py` in the image; `src/NAME.dotx.yml` builds `NAME.dotx`. Once every template has built and the set has unpacked, it replaces every `*.dotx` at the top of `DOTX_OUT`, `dist` by default, made where missing, so a template renamed or removed leaves none behind, and a failed build leaves the last set in place. Anything else there, such as `dist/README.md` or the documents `make docx` renders, is left alone, so a hand-made template lies outside `DOTX_OUT`. `make dotx TEMPLATE=NAME` builds only `NAME.dotx`, adding it and removing nothing. `make upgrade` runs `make dotx` as its last step where `DOTX_SOURCES` is set, so the templates take the fonts it moves. Both variables change in the `Makefile` (*Changing a default*). A template source, `src/House.dotx.yml`:

```yaml
design-system: lib/house
tokens:
  - tokens/colour.css
  - tokens/type.css
source:
  - src/word
  - src/letter
logo: logo/house.svg
fonts: fonts
literal:
  - word/theme/theme1.xml=838486
```

| Key             | Values                                                                                         | Default                                                                                                                                                                      |
| --------------- | ---------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `design-system` | a folder, from the root                                                                        | required                                                                                                                                                                     |
| `tokens`        | stylesheets, in the design system                                                              | required                                                                                                                                                                     |
| `source`        | part folders, from the root, base first                                                        | required                                                                                                                                                                     |
| `logo`          | an SVG, in the design system                                                                   | none                                                                                                                                                                         |
| `fonts`         | a folder of TrueType files, in the design system, that a multiple line's leading reads         | none                                                                                                                                                                         |
| `literal`       | `PART=RRGGBB` colours a part may write as literals rather than tokens                          | none                                                                                                                                                                         |
| `lang`          | a language tag                                                                                 | none: the languages the parts name                                                                                                                                           |
| `title`         | text                                                                                           | none: the title `docProps/core.xml` holds                                                                                                                                    |
| `check-fonts`   | a folder of TrueType files, in the design system, that `make lint` checks the template against | `fonts`'s folder, else `src/fonts`                                                                                                                                           |
| `pandoc`        | `true`, `false`                                                                                | `true`: checked for the styles pandoc reads, and found for documents to render against (*Rendering Markdown to DOCX*); `false` for a template used by hand in Word           |
| `glyphs`        | `true`, `false`                                                                                | `true`: every face in `check-fonts` must map every character of the template's parts and the documents                                                                       |
| `fields`        | `true`, `false`                                                                                | `true`: each `DOCPROPERTY` field must store as its text the property it names, as its `\*` case switches show it; `false` for a template whose fields Word is left to update |

Each value is read as the text written, so `pandoc: no` fails rather than reads as false, and a null or empty list is absent. `source`, `tokens` and `literal` take a list or one value. Any other key fails the build.

`make lint` checks each built template, that it is what its source builds, and its glyphs (*Checking a repository*); a template built elsewhere is checked by a `lint_extra` of the repository's own (*Changing a default*).

The keys:

- `source` lists layers of parts from the base. Each file in a layer is a part, its package path flattened, so `word__styles.xml` is `word/styles.xml` and `-Content_Types-.xml` is `[Content_Types].xml`; a subdirectory fails the build. A later layer's part replaces the one below whole, but for `word/styles.xml` and `word/numbering.xml`, whose root holds only the layer's own `w:style` elements, or its own `w:abstractNum` and `w:num` elements, each added after the last of its kind below, else at the root's end, and anything else there failing the build; and for a `word/document.xml` whose `w:body` holds no `w:sectPr` of its own, that body's content going before the `w:sectPr` ending the body below, else at that body's end, so a layer builds on the body below without copying it, its root holding only that one body, which declares no namespace, and anything else there failing the build. Each such root declares only namespaces the root below declares, with the same prefixes. Where a wholly empty paragraph, `<w:p/>` or `<w:p></w:p>`, comes just before where added content goes, the content goes at its start, and the paragraph is dropped only where the content's last element is a `w:p`, so the body ends on a paragraph as Word saves it; any other paragraph stays. A layer adding to a body keeps the `w:id` of each bookmark and content control it adds clear of those below, which the build does not check. No layer holds the glossary's styles, numbering and font table, which are built from the template's where the parts hold `word__glossary__document.xml`.
- `design-system` is the folder the `tokens`, `logo`, `fonts` and `check-fonts` paths are read from.
- Each of `tokens` is a stylesheet whose custom properties, in a rule whose selector list holds a plain `:root`, at the top level or in `@layer` but in no other at-rule, are the tokens a part names as `{--name}`, a later file's winning and one declared more than once with `@layer` or `!important` failing the build. A token is a colour, a hex colour, a `var()` of another token or a `color-mix()` in `srgb`, its alpha flattened over white, wherever a part names it but in a `w:spacing` of `word/styles.xml`.
- In `word/styles.xml`, a token as a `w:spacing`'s only attribute, `w:val`, in the `w:rPr` of a style or its `w:tblStylePr` is a letter-spacing in `em`, worked out from the style's size, and a token as `w:line` in the `w:pPr` of a style, its `w:tblStylePr` or `w:pPrDefault` is a leading, a plain number. An exact or at-least line takes the leading times the style's size, and a multiple line, whose `w:lineRule` as the style inherits it is `auto` or absent, the leading over the single line of the `w:rFonts` `w:ascii` face the style takes, read from `fonts`; a face whose hhea, OS/2 typographic and OS/2 Windows lines differ, or a family whose faces differ, fails the build. So does a style inheriting a spacing or line worked out for another face, size or line rule, and a table style whose conditional formatting would put such a token in a cell of another.
- `logo` is embedded as `word/media/image2.svg`, with a PNG fallback as `word/media/image1.png`, the names the template's relationships target.
- Each of `literal`, `PART=RRGGBB`, lets `PART` write that colour as a literal; any other literal but the page's `FFFFFF`, and a `literal` no part writes, fail the build. Tokens and literals are worked out on the merged parts.
- `lang` is the template's language, so a variant in another language is its base's layers and one of its own, with its own `lang`. The tag goes in the attribute pandoc writes a document's language in, `w:eastAsia` for `zh`, `jp` and `ko`, `w:bidi` for `he` and `ar`, else `w:val`, of each `w:lang` in `word/styles.xml`, as pandoc sets a rendered document's, and of each settings part's `w:themeFontLang`, and is `docProps/core.xml`'s `dc:language` where it has one; the document defaults' `w:lang` and each `w:themeFontLang` must hold that attribute, or the build fails.
- `title` is `docProps/core.xml`'s `dc:title`, which the part must hold with an opening and a closing tag, as `<dc:title></dc:title>`, so a variant takes a title of its own without its own `docProps__core.xml`, and the stored text of each `DOCPROPERTY Title` field, cased as a `\* Upper`, `Lower`, `Caps` or `FirstCap` switch after the name sets it, so a running header shows it before Word updates its fields; such a field with neither stored text nor a separator in a run before its end's, or with any other `\*` switch but `MERGEFORMAT` and `CHARFORMAT`, fails the build, as does any `DOCPROPERTY` field inside another field's stored result. A `{--name}` in it is text, not a token.

Every entry is dated at `docProps/core.xml`'s `dcterms:modified`, which must be a date at midnight UTC, `YYYY-MM-DDT00:00:00Z`, so the same parts give the same bytes.

## Rendering Markdown to DOCX

`make docx` renders every document in the document roots against a Word template, through `tools/docx-render` in the image, and puts the set in `DOCX_OUT`. A document is `ROOT/NAME.md`, with its images under `ROOT/NAME/` and its sidecar `ROOT/NAME.yml`. Every `*.md` at the top of a root is a document, so a root holds no `README.md`. `NAME` is the sidecar's `category`, where it has one, and `title`, each space a hyphen and, whatever `smart`, each backslash that escapes a mark under it left out, so `category: Example` and `title: User Guide` make `Example-User-Guide.md`, and `title: Pages 1\--2` makes `Pages-1--2.md`. A translation of it is `ROOT/NAME/LANG.md`, beside its images, with its sidecar `ROOT/NAME/LANG.yml`, whose `lang` is `LANG`, a well-formed IETF language tag by RFC 5646's grammar, and whose `title` is in its own language: `Example-User-Guide/cs-CZ.md` with `lang: cs-CZ` translates `Example-User-Guide.md` and renders to `Example-User-Guide.cs-CZ.docx`. Any other `*.md` in a folder at the top of a root fails the render, as does a translation into its source's own `lang`. A document's links and images are relative to its own folder, as GitHub shows them, so a translation links its images as `figure.png` where its source links `Example-User-Guide/figure.png`. Only the DOCX ships, so a link to another document becomes its text, said on stderr, and a relative one to a document that does not exist, or one to any other file in the repository, fails the render. pandoc reads it as GitHub-flavoured Markdown, any warning failing the render, as does an image that is a git-lfs pointer; `tools/docx_filter.py`'s docstring gives what else fails it and how a passage in another language is tagged, and `tools/docx-finish`'s what pandoc takes from the template as its reference document and what the template must hold for each opening and flag. A span in a character style the template names, as `[<span custom-style="Plain Link">example.com</span>](https://example.com/)`, puts its text in that style, a style the template lacks failing the render. Paragraphs between `<div custom-style="Block Text">` and `</div>`, each tag on a line of its own between blank lines, take that paragraph style. A style the template lacks fails the render, as does such a div holding anything but paragraphs or standing inside a list, block quote, footnote, table or another div.

```yaml
category: Example
title: User Guide
subtitle: Installing and running
lang: en-GB
template: House
opening: letterhead
number-headings: false
```

A key with an option of its name defaults to that option where `docx_render_args` in `bin/settings` gives it, the same for every document, and wins over it:

| Key                                                                                                            | Values                                                                                                                       | Default                                                                                           |
| -------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------- |
| `title`                                                                                                        | text                                                                                                                         | required                                                                                          |
| `category`, `subtitle`                                                                                         | text                                                                                                                         | none                                                                                              |
| `lang`                                                                                                         | a language tag                                                                                                               | required                                                                                          |
| `author`                                                                                                       | text                                                                                                                         | `--author`, else none                                                                             |
| `version-label`                                                                                                | text, the word before the cover's version, in the document's language                                                        | `--version-label`, else `Version`                                                                 |
| `date-format`                                                                                                  | a CLDR date pattern, such as `d MMM y`                                                                                       | `--date-format`, else the language's long form                                                    |
| `template`                                                                                                     | `NAME`, picking `NAME.dotx` among the templates found                                                                        | the only template found; required where more than one is found                                    |
| `opening`                                                                                                      | `cover`, `letterhead`, `none`                                                                                                | `--opening`, else `cover`                                                                         |
| `contents`, `smart`                                                                                            | `true`, `false`                                                                                                              | `false` with the `--no-` option of that name, else `true`                                         |
| `character-styles`, `nbsp-digit-groups`, `number-headings`, `new-page-chapters`, `header-title`, `list-styles` | `true`, `false`                                                                                                              | `true` with the option of that name, else `false`; `new-page-chapters` applies only after a cover |
| `kind`                                                                                                         | `document`; `template`, rendering `NAME.dotx` in place of `NAME.docx`, refused while `DOCX_OUT` is `DOTX_OUT`, as by default | `document`                                                                                        |

Each value is read as the text written, so `contents: yes` fails rather than reads as true, and a null or empty value is absent. Any other key fails the render. `character-styles` puts bold and italic in the template's character styles `Strong` and `Emphasis`, failing where the template lacks either. `smart` reads the document with pandoc's smart extension, so it is typed plainly: `"` and `'` become curly quotes and apostrophes, or directly after a digit, where no letter follows but a dimension's x or X, a double prime and a prime, and two `'` there a double prime, so `5'10"` reads 5′10″, `12"x10"` 12″x10″ and `5''` 5″, and `1990's` keeps its apostrophe, though a quotation ending in a digit, as `"Mar 2018"`, keeps its closing mark, `--` between spaces a spaced en dash, `2018--2020` a closed one, `---` an em dash and `...` an ellipsis, leaving code, curly quotes typed as such and headings' ids, which stay GitHub's, as they are; a leading apostrophe, as in rock ’n’ roll, is typed curly, as smart takes it for an opening quote where a later `'` in the paragraph closes one, and → and ≥ as characters, as it converts neither; a double quotation ending in feet and inches, as `"6'2"`, is closed with a `”` typed as such, as `"6'2”`, as its closing mark is otherwise read as the inches', and a quotation holding a measurement in its own mark, as `'a 5'' b'` or `"a 12"x10" b"`, is typed with its quotation marks curly, as `‘a 5'' b’` or `“a 12"x10" b”`, as smart otherwise closes it on the measurement's mark; and a quotation ending in any other digit is typed plainly, as a `’` typed directly after a digit becomes a prime, as smart's does. It is on by default and writes English marks whatever the `lang`, so a document or translation in another language sets `smart: false`, and a repository whose documents are not in English, or that wants plain marks, passes `--no-smart`. `nbsp-digit-groups` makes the space between digit groups a no-break space, so `260 000` stays on one line; it is off by default, as grouping by spaces is a house style, not a language's. Each of the two converts the `category`, `title` and `subtitle` the document shows as it converts the body, reading each line alone as plain text, so any other Markdown character stays as written, and the line's spaces are trimmed and each run of them made one, as in a paragraph; the sidecar and the document's `NAME` keep them unconverted, and only turning the flag off for the document leaves them as written. Under `smart`, a backslash there escapes a mark as in the body, so `\--` stays two hyphens, `\"` and `\'` straight quotes and `\...` three dots, the backslash not shown; one before anything else is shown as typed. A double-quoted YAML value reads a backslash as its own escape, so a value holding one is written plain or in single quotes, as `subtitle: The \"Plain\" edition`. The other four flags are `tools/docx-finish`'s. `docx_render_args` is empty by default, and takes `--author NAME`, `--version-label WORD`, `--date-format PATTERN`, `--opening cover|letterhead|none`, `--no-contents`, `--no-smart`, `--character-styles`, `--nbsp-digit-groups`, `--number-headings`, `--new-page-chapters`, `--header-title` and `--list-styles`:

```bash
docx_render_args=(--author 'Example Author' --number-headings)
```

The words the finisher writes follow the document's `lang`: the contents heading is pandoc's translation of Contents, a language pandoc has none for failing the render unless `contents` is `false`; the cover's date is in `date-format`, a CLDR pattern, through Babel, by default the language's long form, `4 September 2026` in `en-GB` and `4. září 2026` in `cs-CZ`, and `4 Sept 2026` in `en-GB` with `d MMM y`; and `version-label` gives the word before the version, so a Czech repository sets `--version-label Verze`.

### Choosing the templates

`docx_templates` in `bin/settings` prints the templates documents may render against, NUL-separated: by default `DOTX_OUT/NAME.dotx` for each template source `make dotx` builds (*Building a Word template*), and `SUB/dist/NAME.dotx` for each `SUB/src/NAME.dotx.yml` in each submodule `SUB`, less one whose sidecar sets `pandoc: false`. Two found with one `NAME` stop the render. A repository naming its own:

```bash
docx_templates() {
    printf '%s\0' lib/house/out/House.dotx lib/house/out/Letter.dotx
}
```

### Choosing the roots

`DOCX_ROOTS`, none by default, names the roots in the `Makefile`, each word a folder from the root, a glob expanded in order. Documents come from each in turn; a glob matching nothing, a listed folder that is missing, two documents rendering to one name and a run finding no document at all stop the render, and so `make test`, though one empty root among others passes. `make docx`, `make lint` and `make test` read the roots from the image's copy of the tree, which each rebuilds first:

```make
include lib/design-tools/common.mk

DOCX_ROOTS = docs $(wildcard alpha/docs beta/docs)
```

`$(wildcard)` keeps only the roots checked out. With none, as by default, no Markdown is taken for documents and `make docx` refuses to run, so a repository rendering documents sets `DOCX_ROOTS`. Documents the image leaves out, or kept outside the tree, are mounted read-only under `tooling_test` in `mounts.yml`, with `DOCX_ROOTS = handbook` here; CI needs the same files at that path:

```yaml
services:
  tooling_test:
    volumes:
      - ../handbook/docs:/home/x/r/handbook:ro
```

### Stamping and drafts

`make docx` stamps each cover with the commit's version, as lib-shell-common's `project/version` prints it less any `-dirty`, which needs a tag in reach, and the commit's date, so the same sources, template, version and date give the same bytes. It refuses where it can read no version or date, and, whatever the version, where `git status` shows any change but the files it writes, a change inside a submodule included whatever its `ignore` setting, since the stamp would name a commit not holding what was rendered. Only the repository's own tree is checked, so documents bound from elsewhere take the commit's version and date whatever their state.

- `make docx DOCX_VERSION=2.0 DOCX_DATE=2026-01-31` stamps those instead, on a clean tree all the same; a changed tree renders only as a draft.
- `make docx DOCX_DRAFT=1` stamps nothing and checks nothing, each document dated as it renders.

`make test` renders every document as a draft and discards it, where `DOCX_ROOTS` names a root, so one that fails to render fails the gate. A repository building a Word template tests it the same way: a sample document in its document roots renders against the template it builds.

### Choosing the output folder

`DOCX_OUT`, `dist` by default, is where `make docx` puts the set. Once every document has rendered and the set has unpacked, it replaces every `*.docx` at the top of the folder, made where missing, and every `*.dotx`, which a `kind: template` document renders, so a document renamed or removed leaves none behind, and a failed render leaves the last set in place. Anything else there, such as `dist/README.md` or a subfolder, is left alone.

Where `DOCX_OUT` is `DOTX_OUT`, as by default, the folder's `*.dotx` are `make dotx`'s: `make docx` leaves them, refuses a stamped render while one differs from the commit, and refuses a `kind: template` document. A repository rendering one sets the folders apart, changing `ci.yml`'s upload paths and any `.gitignore` line with it:

```make
DOCX_OUT = out
```

## Testing a design in Python

`make test` runs `bin/test`, the gate: `test_lint`, by default `make lint`'s checks, which `bin/settings` may define again (lib-shell-common's README); then, where `DOCX_ROOTS` names a root, every document rendered as an unstamped draft and discarded, so documents that lose their template fail; then pytest on `test_dir`, which `bin/settings` sets, as `test_dir='test'`, none by default, a folder named that is missing failing the gate. `make test TESTS='test/test_a.py'` runs only the tests named, skipping the checks and the render. pytest runs with `tools/` on `PYTHONPATH` as:

```sh
pytest -p pytest_no_skips -o testpaths="$test_dir" -o pythonpath="$test_dir" "${pytest_args[@]}"
```

with `pytest_args` by default:

```sh
-n auto --dist worksteal --strict-config --strict-markers -W error -o xfail_strict=true --no-skips
```

`--no-skips`, from `tools/pytest_no_skips.py`, fails a run in which any test skipped, since the image carries every tool a suite looks for. A test expected to fail, by a mark, `pytest.xfail()`, or unittest's `expectedFailure`, fails it too, so a known failure cannot be parked. A root `pytest.ini` is also read, but an option `pytest_args` gives wins, and `-W error` over its `filterwarnings` exceptions. A repository's tests import:

- `design_colour` – WCAG luminance and contrast, compositing at an opacity over a ground, CIELAB and CIE76 ΔE on opaque colours, and `flatten`, the opaque colour an alpha form shows over a ground.
- `design_render` – serving a tree, and rendering or taking a screenshot of a page in headless Chromium, the harness under `tools/render-check`.
- `design_ttf` – a TrueType font's tables, single lines, Windows US English names, the ones Word reads, and `coverage`, the characters it maps to a glyph.
- `design_fonts` -- a fonts directory checked against its `SHA256SUMS`, as `make lint` checks `FONTS_DIR`, and a stylesheet's `@font-face` rules against the font files they name.

## Moving to mounts.yml

A repository from a release whose make targets bound its paths has no `mounts.yml`, so what `make format` and `make upgrade-fonts` write stays in the container's copy, and a set `DOCX_RUN_ARGS` stops `make lint`, `make test` and `make docx`. In one commit:

1. Copy `lib/design-tools/consumer.mounts.yml` to `mounts.yml` and list it in `compose.yml`'s `include` path (*The eight files*).
1. Keep each entry to a path the repository has, and list under `tooling` each further top-level entry `make format` formats.
1. Mount each folder `DOCX_RUN_ARGS` bound read-only under `tooling_test`, and delete the setting.
1. Where `FONTS_DIR` is set, or an own `upgrade-fonts` writes elsewhere, mount that folder under `tooling_upgrade`.
1. In a target of the repository's own, drop `$(design_doc_binds)`, `$(design_format_args)` and each `-v`, mounting those paths in `mounts.yml` instead.
1. Run `make format test`. Commit.

## Naming the sets to check

A repository from a release that checked each set its search found, and the documents, templates, palette, fonts, and tests at their default paths, names those it wants checked, since a set left undefined, or an input left unnamed, now runs no check (*Checking a repository*). In the upgrade's commit:

1. Define in `bin/settings` each set to check that it does not define, as its search, such as `yaml_files() { yaml_found; }` and `svg_files() { svg_found; }`, and `workflow_files() { workflow_found; }` where it has workflows and `vault_files() { vault_found; }` where it has `group_vars/*/*vault.yml` files, which lib-shell-common no longer checks unnamed; a search defined again there, such as `md_found`, serves its set once named.
1. Rename `workflow_files_found`, where a `workflow_files` of the repository's own calls it, to `workflow_found`.
1. Delete each `SET_found() { :; }` that turned a set off, leaving its set undefined.
1. Set in the `Makefile` those it has that it does not set: `DOCX_ROOTS = docs` where it renders documents, `DOTX_SOURCES = src/*.dotx.yml` where it builds templates, and `FONTS_DIR = src/fonts` where it keeps fonts, deleting a `DOCX_ROOTS =` that turned documents off.
1. Set in `bin/settings` those it has that it does not set: `palette=src/palette/palette.yml` where it has a palette and `test_dir='test'` where it has tests, deleting a `palette=''` that turned the palette off.
1. Where it set `summed_fonts`, `glyph_fonts`, or an own `upgrade-fonts` for one fonts folder, set `FONTS_DIR` to it and delete them, with `upgrade-fonts` in `OWN_TARGETS`; where a `glyph` set has no fonts to be checked against, delete the set.
1. Run `make format test`. Commit.

## Migrating from a release with links

A repository that links this repository's `Dockerfile`, `docker-compose.yml` or runners, sources `bin/layer` or sets `DOTX`, `DOCX` or `FORMAT_PATHS` is on a release with links. Since then, a repository includes `common.mk` and `consumer.compose.yml` and links nothing; `bin/settings` names each set to check as its search, such as `yaml_files() { yaml_found; }`, and holds otherwise only what differs from the defaults; each template's settings live in its source; and each service mounts what `mounts.yml` lists.

In one commit, by hand, since the old `make upgrade` re-pins through links this commit deletes:

1. Move the submodule and its library: `git -C lib/design-tools fetch && git -C lib/design-tools checkout COMMIT && git submodule update --init --recursive lib/design-tools`.
1. Delete those present: the root links (`Dockerfile`, `Dockerfile.lock`, `docker-compose.yml`, `.env.example`, `checkmake.ini`, `ruff.toml`, `.mdformat.toml`, `.shellcheckrc`, `.yamllint.yaml`), every link in `bin/`, and `.dockerignore` unless the repository builds its own image (*Changing a default*).
1. Trim `bin/settings` and the `Makefile` by the table below; the runners stop on a setting that is gone, naming it.
1. Define in `bin/settings` each set to check that it does not define, as its search, such as `svg_files() { svg_found; }`, and name the inputs to check, as *Naming the sets to check* gives, since a set left undefined, or an input left unnamed, runs no check (*Checking a repository*).
1. Make the `Makefile` the `include`, then any setting or target left; add `compose.yml`, `mounts.yml` and the `.gitignore` lines, dropping `!/.env.example` (*Adding the tools to a repository*).
1. Move a `preview/` index to `src/index.html`, or write an own `preview` target.
1. Write a template source for each template.
1. Copy `ci.yml` and `review.yml` (*Running CI*), dropping the steps and `# TRACK USES` lines that do not apply.
1. Make the changes lib-shell-common's *Replacing Removed Scripts and Settings*, *Passing the Checks an Upgrade Adds* and *Keeping a Repository's Own Files in Step* list that touch the repository.
1. Run `make build test`, then `make docx`, `make dotx` or `make preview` where used; a file a check newly finds is fixed or added to `skip_paths`. Commit.
1. On GitHub: make the required checks the new workflow's (`build`, `pins` and, where kept, `lfs` and `workflows`); set the review gate up where it is not (lib-shell-common's *Setting a Repository Up*).

| Was                                                                            | Becomes                                                                                                                                                                                                                                             |
| ------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `source lib/design-tools/bin/layer`                                            | nothing                                                                                                                                                                                                                                             |
| a `*_files` set                                                                | `SET_files() { SET_found; }` where the search finds the same files; else kept, or the search with `skip_paths`                                                                                                                                      |
| `md_links_files`                                                               | nothing                                                                                                                                                                                                                                             |
| `xml_lint_files`                                                               | `xml_files() { xml_found; }` where the search finds the same files; else `xml_files` or `skip_paths`                                                                                                                                                |
| `palette_args`                                                                 | `palette`; other outputs or prefix: own passes (*Changing a default*)                                                                                                                                                                               |
| `references_args`                                                              | `references_check_args`, `--no-external` now the default; `site_root`; `references_found`                                                                                                                                                           |
| `render_args`                                                                  | `render_check_args`, `site_root`, `render_found`                                                                                                                                                                                                    |
| `ooxml_args` and `glyph_args`                                                  | each template source's `pandoc`, `check-fonts` and `glyphs`; another template or file through `lint_extra`                                                                                                                                          |
| `dotx_args` and `DOTX = dist/NAME.dotx`                                        | a template source `src/NAME.dotx.yml`, a key for each long option (*Building a Word template*), and `DOTX_SOURCES = src/*.dotx.yml`; `DOTX_OUT` where not `dist`                                                                                    |
| `docx_args`                                                                    | `DOCX_ROOTS` for `--root`; for `--template`, nothing where it is the only template found, else `template: NAME` in each document's sidecar or `docx_templates` naming it; `docx_render_args` for the rest                                           |
| `DOCX = DIR`                                                                   | `DOCX_OUT = DIR` where not `dist`                                                                                                                                                                                                                   |
| `DOCX_RUN_ARGS`                                                                | each folder it bound, mounted read-only under `tooling_test` in `mounts.yml` and named in `DOCX_ROOTS`                                                                                                                                              |
| a draft by `docker compose run ... bin/build-docx`                             | `make docx DOCX_DRAFT=1`                                                                                                                                                                                                                            |
| `pytest_args` (a function) and `pytest.ini`                                    | `pytest_args` (an array) and `test_dir`, or `pytest.ini` kept; the defaults add `-W error`, which beats the ini's `filterwarnings` exceptions (each moves to `pytest_args+=(-W 'ignore::CATEGORY')`), `--strict-markers` and `-o xfail_strict=true` |
| `preview_start`                                                                | an own `preview` target; the start is now `/src/`                                                                                                                                                                                                   |
| `FORMAT_PATHS`                                                                 | `tooling`'s mounts in `mounts.yml`; `skip_paths` narrows them                                                                                                                                                                                       |
| `UPGRADE_PIN_ARGS` with `--workflows`                                          | nothing where it named the workflows; else the files                                                                                                                                                                                                |
| `UPGRADE_SUBMODULES`, default `lib/design-tools`                               | now every submodule checked out                                                                                                                                                                                                                     |
| `UPGRADE_STEPS`, default none, then `dotx` where `DOTX` was set                | nothing where it added only `upgrade-fonts`, now a default step where `FONTS_DIR` is set, with `dotx` where `DOTX_SOURCES` is; else each other step it added, with `+=`                                                                             |
| `lib/design-tools/bin/NAME` linked as `bin/NAME` and run by a target or script | `lib/design-tools/bin/NAME`, or `$(DESIGN_TOOLS)/bin/NAME` in the `Makefile`                                                                                                                                                                        |
| `docker/build-dev-latest-nopush` and `docker/build-dev-latest` in CI           | `make dev` and `make dev-push`                                                                                                                                                                                                                      |
| this repository's `.hadolint.yaml`, ignoring the package-pin rules             | nothing ignored: a `Dockerfile` of the repository's own locks its packages (lib-shell-common's *Locking Distribution Packages*) or keeps a `.hadolint.yaml` of its own                                                                              |

## Working on this repository

### Setting up a working copy

Working on this repository needs Docker with Compose v2, git, GNU make 3.82 or newer, whose recipes run under Bash 4.4 or newer, and, for `make upgrade`, which runs on the host, what lib-shell-common's *Adding the Library to a Repository* lists for `docker/` and `project/`.

```sh
git clone --recurse-submodules https://github.com/TiredPixel/lib-design-tools.git
cd lib-design-tools
```

It works with no `.env`. `.env.example` lists each setting `docker-compose.yml` reads, each commented out with its default or an example; copy it to `.env` only to change one:

```sh
cp .env.example .env
```

### Testing

`make test` runs the lint, then the tests; CI runs it on each pull request to `latest` and each push to it:

```sh
make test
```

Named tests, as paths from the root, skip the lint:

```sh
make test TESTS=test/tools/test_dotx.py
```

### Formatting

`make format` rewrites the tree in place with each tool's safe fixes, through the mounts `docker-compose.yml` names for the `tooling` service, and only under them, so a new top-level file or folder a tool formats gets a mount there:

```sh
make format
```

### Linting

`make lint` runs the lint alone and writes nothing:

```sh
make lint
```

### Building the image

```sh
make build
```

### Upgrading

`make upgrade` is lib-shell-common's *Upgrading the Library*, re-pinning each `# TRACK` line in the `Dockerfile`, its locks in `Dockerfile.lock` included, the workflows and `consumer.ci.yml` (lib-shell-common's *Pinning Versions*).

```sh
make upgrade
```

Where the build or tests fail, fix them, then finish with `make upgrade-post`; to abandon the upgrade instead, run `make upgrade-discard`.

### Reviewing pull requests

Reviews gate merges as lib-shell-common's *Gating Merges on Reviews* gives.

## Licence

Copyright © [Nicolas Williams](https://tiredpixel.com). It is free software, released under the BSD 3-Clause licence, and may be redistributed under the terms specified in `LICENSE`.
