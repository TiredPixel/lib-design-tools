# lib-design-tools

Tools for a design system, a design built on one, or a repository of documents: generating a palette's CSS and JSON, checking and previewing pages, moving vendored fonts, checking glyph coverage, building and checking Word templates, rendering Markdown to DOCX against one and diffing Word files, with the image, Compose services, runners and make targets that run them. A repository takes it as a submodule and wires in the parts it wants. Each tool's `--help`, or the docstring at its head, gives its options and what it checks.

## Adding the tools to a repository

The host needs Docker with Compose v2, git, GNU make 3.82 or newer, for `.SHELLFLAGS` (GNU make's NEWS, read 2026-12-11), and the Bash lib-shell-common's *Adding the library to a repository* gives; `make docx` also needs `tar`, GNU `mv` and GNU `realpath`, and `make upgrade` what lib-shell-common's *Adding the library to a repository* lists for `docker/` and `github/`.

```sh
git submodule add https://github.com/TiredPixel/lib-design-tools.git lib/design-tools
git submodule update --init --recursive lib/design-tools
```

A repository links the image, the services, their settings and the runners it uses, each runner finding this repository by resolving its link:

```sh
ln -s lib/design-tools/Dockerfile Dockerfile
ln -s lib/design-tools/Dockerfile.lock Dockerfile.lock
ln -s lib/design-tools/docker-compose.yml docker-compose.yml
ln -s lib/design-tools/.env.example .env.example
mkdir -p bin
for runner in format lint test preview; do ln -s "../lib/design-tools/bin/$runner" "bin/$runner"; done
```

The linked files are this repository's, so the repository's `bin/settings` sets and `FORMAT_PATHS` leave them out: a rewrite through a link would change the submodule.

### Linking the image

The `Dockerfile` builds `dev`, the toolchain, pandoc and headless Chromium included, run as the unprivileged user `x`, and `test`, which adds a copy of the repository's tree at `/home/x/r` and which every service runs. The repository's `.dockerignore` keeps `.git`, `.env*`, `tmp/` and local files out of that copy but lets in `Dockerfile.lock`, `lib/design-tools`, `.github` and the dot files its passes read, as this repository's own `.dockerignore` does. The image's `org.opencontainers.image.source` label names the repository that builds it, so building it needs an `origin` on GitHub (lib-shell-common's *Building and pushing images*).

### Linking the services

`docker-compose.yml` holds four services, each run from the `test` stage on the image's copy of the tree, Compose resolving their paths and reading `.env` against the repository holding the link:

- `tooling` runs `bin/format` for `make format`, with no network.
- `tooling_test` runs the lint, the gate, the builds and `bin/docx-txt`'s tool, with no network, no mount but what `DOCX_RUN_ARGS` binds, and `no_proxy` set to `*`, so a test reaches a loopback server past any proxy Docker passes in.
- `tooling_upgrade` runs `make upgrade-fonts`, with a network and `src/fonts` bound.
- `preview` serves the tree for `make preview` (*Checking pages*).

Every target works with no `.env`; `.env.example` lists its settings, each with its default:

- `DC_BIND_USER`, the user `tooling` and `tooling_upgrade` run as, the image's own where empty; `0:0` where Docker is rootless, so `make format` and `make upgrade-fonts` write to the tree as the host user.
- `DC_GID` and `DC_UID`, the image user's ids; the host user's where Docker is rootful and they differ, followed by `make build`.
- `DC_PREVIEW_HOST` and `DC_PREVIEW_PORT`, where `make preview` publishes its port, `0` for one Docker assigns.
- `PYTEST_XDIST_AUTO_NUM_WORKERS`, the workers pytest-xdist's `-n auto` starts where `pytest_args` passes it, one for each CPU the container may use where empty.

### Configuring the passes

`bin/settings` is the repository's own, sourced by every runner; lib-shell-common's *Linting and formatting a repository* gives its generic sets, such as `shell_files` and `md_files`. It sources `lib/design-tools/bin/layer`, which adds the passes below, each reading a function that prints NUL-separated paths or arguments as lib-shell-common's sets are read, though `pytest_args` may print nothing. `bin/layer` defines lib-shell-common's `lint_extra` and `format_extra` hooks, so `bin/settings` defines neither.

`bin/format` and `bin/lint`:

- `svg_files` – Prettier with `@prettier/plugin-xml`.
- `palette_args` – `tools/palette-generate`'s arguments, run by `bin/format` after every other pass and by `bin/lint` with `--check` (*Generating a palette*).

`bin/lint` alone:

- `xml_lint_files` – XML a reader takes byte for byte, such as an OOXML part, checked by `xmlwf -n` and never formatted, so left out of `svg_files`.
- `references_args` and `render_args` – `tools/references-check`'s and `tools/render-check`'s arguments (*Checking pages*).
- `ooxml_args` and `glyph_args` – `tools/ooxml-check`'s and `tools/glyph-check`'s arguments (*Checking templates and glyphs*).

`bin/test`, the gate, runs `bin/lint`, then, where `docx_args` is defined, renders every document `bin/build-docx` would as an unstamped draft and discards it, then runs pytest where `pytest_args` is defined; named tests skip the lint and the render, and fail the run where `pytest_args` is not defined.

- `pytest_args` – pytest's options, which may be none, with `tools/pytest_no_skips.py` loaded for its `--no-skips`. With no tests named, pytest is given no paths, so a configuration that does not confine collection, as `testpaths` does, also collects this repository's tests.

The rest:

- `dotx_args` – read by `bin/build-dotx` (*Building a Word template*).
- `docx_args` – read by `bin/build-docx` and `bin/test` (*Rendering Markdown to DOCX*).
- `preview_start`, a variable – read by `bin/preview` (*Checking pages*).

A `bin/settings` for a design system with a palette and a preview page:

```bash
# shellcheck shell=bash
# shellcheck source=lib/design-tools/bin/layer
source lib/design-tools/bin/layer

palette_args() {
    printf '%s\0' src/palette/palette.yml --prefix x --json src/palette/palette.json --css src/palette/palette.css
}

# The palette's CSS is palette-generate's alone.
css_files() {
    files_sorted preview src -type f -name '*.css' ! -path src/palette/palette.css
}

render_args() {
    printf '%s\0' --root . preview/index.html
}

pytest_args() {
    printf '%s\0' --no-skips
}

# shellcheck disable=SC2034 # Read by bin/preview, which sources this file.
preview_start=/preview/
```

### Running the make targets

A repository's `Makefile` includes `common.mk`, setting `DOTX` and `DOCX` before the include and its other variables after it:

```make
include lib/design-tools/common.mk

FORMAT_PATHS = .github README.md bin preview src
UPGRADE_STEPS += upgrade-fonts
```

`common.mk` runs every recipe, the including `Makefile`'s own among them, in Bash with `-Eeuo pipefail`, `inherit_errexit` and `failglob`, and gives:

- `make build` – the image.
- `make lint` – `bin/lint`.
- `make test` – `bin/test`, with `TESTS` naming tests as paths from the root, and with what `DOCX_RUN_ARGS` binds, as `make docx` has, so the gate renders documents held outside the tree; CI's `make test` needs the same binds, and so the documents checked out where they read them, which `actions/checkout`'s `path` places only under the workspace.
- `make format` – `bin/format`, with each of `FORMAT_PATHS`, the directories and top-level files its passes write, bound over the image's copy; a file written anywhere else is lost, and with no `FORMAT_PATHS` it refuses to run.
- `make preview` – *Checking pages*.
- `make upgrade` – lib-shell-common's *Upgrading the library*, with its `upgrade-pre`, `upgrade-post`, `upgrade-check`, `upgrade-commit` and `upgrade-discard`. `UPGRADE_SUBMODULES` names the submodules it moves, `UPGRADE_PIN_ARGS` what `docker/upgrade` re-pins and `UPGRADE_STEPS` the targets run between, each defaulting as the head of `common.mk` gives; `dotx` runs after them where `DOTX` is set, so the template takes the fonts a step moves.
- `make upgrade-fonts` – *Upgrading fonts*.
- `make dotx`, where `DOTX` is set – *Building a Word template*.
- `make docx`, where `DOCX` is set – *Rendering Markdown to DOCX*.

The targets keep their working files in `tmp/`, which the repository's `.gitignore` names as `/tmp/`. A repository naming its `Makefile` in `make_files` turns off checkmake's `minphony` rule, as this repository's `checkmake.ini` does, since checkmake does not follow the include.

### Upgrading from a release without FORMAT_PATHS

A repository whose `lib/design-tools` predates `FORMAT_PATHS` sets it in its `Makefile`, and drops any use of `make workflows-approve`, which lib-shell-common's *Approving workflows* replaces. Its old `common.mk` passes `--record` to the new `docker/upgrade`, which refuses it, so it finishes that first `make upgrade` by hand, leaving `lib/design-tools` moved: it runs `rm -f tmp/upgrade.record && touch tmp/upgrading`, then, where its `UPGRADE_PIN_ARGS` names any, `lib/design-tools/lib/shell-common/docker/upgrade` with them, then `make` for each of its `UPGRADE_STEPS`, then `make dotx` where it sets `DOTX`, then `make upgrade-post`. `make upgrade-discard` instead returns it to the old pin and the same refusal.

### Running CI

A repository's CI copies this repository's `.github/workflows/build.yml`, with `lib/design-tools/lib/shell-common` in place of `lib/shell-common`, a step minting a token for the checkout where a submodule is private, and `lfs: true` on the checkout where it keeps files in Git LFS. It names its image in `.dockerrepo`, and a repository rendering documents on a tag runs lib-shell-common's `github/tags-fetch` straight after the checkout, so `make docx` reads the tag's version (lib-shell-common's *Building and pushing images*).

## Checking pages

`bin/lint` runs `tools/references-check` and `tools/render-check` from `references_args` and `render_args`, such as `--root . preview/index.html`.

`make preview` serves the tree through `tools/preview-serve`, from the image's copy with `src/` and `preview/` bound read-only over it, which Compose creates where missing, so an edit in either shows on reload and one anywhere else needs `make preview` again. `/` redirects to `preview_start`, such as `/preview/`. `docker compose port preview 8080` prints the address it publishes, which `DC_PREVIEW_HOST` and `DC_PREVIEW_PORT` set.

## Generating a palette

`tools/palette-generate YAML --prefix P --json OUT --css OUT` writes a palette's JSON, the YAML in its own key order with a `$comment` naming its source, and its CSS, a `:root` rule with a custom property for each colour; `--check` writes nothing and fails with a diff where either is stale. A colour is a string leaf starting with `#`, which must be `#RGB`, `#RGBA`, `#RRGGBB` or `#RRGGBBAA`, quoted, since YAML reads an unquoted `#` as a comment. Its property is `--`, `P`, a hyphen and its key path joined by hyphens, lowercased, with `_` as `-` and list items numbered from 1, so `greys: {warm: [a, b]}` with prefix `x` gives `--x-greys-warm-1` and `--x-greys-warm-2`. A prefix that is not a lowercase CSS name, an empty leaf, a YAML with no colour or whose top level is not a mapping, a name holding anything but lowercase letters, digits, hyphens and non-ASCII characters, and two leaves sharing a name fail the run. Booleans are YAML 1.2's, so `yes`, `no`, `on`, `off` and dates stay strings, and merge keys are expanded in both outputs alike.

`bin/format` writes the files from `palette_args`, so they lie under `FORMAT_PATHS`, and no other set names them, since another formatter would rewrite them.

## Upgrading fonts

`make upgrade-fonts` runs `tools/fonts-upgrade src/fonts` in the `tooling_upgrade` service, with `GH_TOKEN` and `GITHUB_TOKEN` passed in, then stages `src/fonts` for the upgrade's commit; `make upgrade` runs it where `UPGRADE_STEPS` names it. `src/fonts` holds the fonts and licences, `SHA256SUMS`, `RELEASES` and `families.toml`, as `tools/fonts-upgrade`'s docstring gives.

## Checking templates and glyphs

`tools/ooxml-check` checks each Word template's parts against each other, as its docstring gives, and reports a list id defined twice; `--pandoc` also checks for the style ids pandoc's DOCX writer reads, and `--fonts DIR` that each face a style names is one a TrueType file in `DIR` names. `bin/lint` runs it and `tools/glyph-check` from `ooxml_args`, such as `--pandoc --fonts src/fonts Template.dotx`, and `glyph_args`, such as `--fonts src/fonts docs/*.md src/word/word__document.xml`.

## Building a Word template

`bin/build-dotx TEMPLATE` builds a Word template from its parts and a design system, in the image, writing it to stdout. A repository links it and names in `dotx_args`, given a template's path, that template's arguments, a template it names none for failing the build:

```sh
ln -s ../lib/design-tools/bin/build-dotx bin/build-dotx
```

```bash
dotx_args() {
    case $1 in
    House.dotx)
        printf '%s\0' --source src/house --design-system design --tokens tokens.css
        ;;
    dist/Letter.dotx)
        printf '%s\0' --source src/house --source src/letter --design-system design \
            --tokens tokens.css
        ;;
    esac
}
```

A repository setting `DOTX` to one or more template paths before including `common.mk` gets `make dotx`, which builds each in turn, making its directory where missing, and replaces it only once its build succeeds, a failed build stopping the run; `make upgrade` runs it too. `make docx` owns the `*.dotx` files at the top of the `DOCX` directory, so a template lies outside it:

```make
DOTX = House.dotx dist/Letter.dotx

include lib/design-tools/common.mk
```

The arguments:

- `--source DIR`, `src` by default, is a layer of parts, given once per layer from the base. Each file in it is a part, its package path flattened, so `word__styles.xml` is `word/styles.xml` and `-Content_Types-.xml` is `[Content_Types].xml`; a subdirectory fails the build. A later layer's part replaces the one below whole, but for `word/styles.xml` and `word/numbering.xml`, whose root holds only the layer's own `w:style` elements, or its own `w:abstractNum` and `w:num` elements, each added after the last of its kind below, else at the root's end; that root declares only namespaces the root below declares, with the same prefixes. No layer holds the glossary's styles, numbering and font table, which are built from the template's where the parts hold `word__glossary__document.xml`.
- `--design-system PATH` is the directory the `--tokens`, `--logo` and `--fonts` paths are read from.
- Each `--tokens FILE` is a stylesheet whose custom properties, in a rule whose selector list holds a plain `:root`, at the top level or in `@layer` but in no other at-rule, are the tokens a part names as `{--name}`, a later file's winning and one declared more than once with `@layer` or `!important` failing the build. A token is a colour, a hex colour, a `var()` of another token or a `color-mix()` in `srgb`, its alpha flattened over white, wherever a part names it but in a `w:spacing` of `word/styles.xml`.
- In `word/styles.xml`, a token as a `w:spacing`'s only attribute, `w:val`, in the `w:rPr` of a style or its `w:tblStylePr` is a letter-spacing in `em`, worked out from the style's size, and a token as `w:line` in the `w:pPr` of a style, its `w:tblStylePr` or `w:pPrDefault` is a leading, a plain number. An exact or at-least line takes the leading times the style's size, and a multiple line, whose `w:lineRule` as the style inherits it is `auto` or absent, the leading over the single line of the `w:rFonts` `w:ascii` face the style takes, read from `--fonts DIR`; a face whose hhea, OS/2 typographic and OS/2 Windows lines differ, or a family whose faces differ, fails the build. So does a style inheriting a spacing or line worked out for another face, size or line rule, and a table style whose conditional formatting would put such a token in a cell of another.
- `--logo FILE`, an SVG, is embedded as `word/media/image2.svg`, with a PNG fallback as `word/media/image1.png`, the names the template's relationships target.
- Each `--literal PART=RRGGBB` lets `PART` write that colour as a literal; any other literal but the page's `FFFFFF`, and a `--literal` no part writes, fail the build. Tokens and literals are worked out on the merged parts.

Every entry is dated at `docProps/core.xml`'s `dcterms:modified`, which must be a date at midnight UTC, `YYYY-MM-DDT00:00:00Z`, so the same parts give the same bytes.

## Rendering Markdown to DOCX

`bin/build-docx` renders a repository's documents through `tools/docx-render`, in the image, writing them to stdout as a tar once every one is rendered. A repository links it and names in `docx_args` `tools/docx-render`'s arguments but `--out`, `--version`, `--date` and the name, which `bin/build-docx` gives itself: the template, each root, and the author and flags, the same in every document:

```sh
ln -s ../lib/design-tools/bin/build-docx bin/build-docx
```

```bash
docx_args() {
    printf '%s\0' --template Template.dotx --root docs --author 'Example Ltd' \
        --number-headings
}
```

`tools/docx-render`'s docstring gives a document's files and its sidecar's keys, among them `kind`, which makes a template render to a `.dotx`, and `tools/docx-finish`'s what the template must hold for each opening and flag. A document is named for its sidecar's category, where it has one, and title, each space a hyphen, so `category: Example` and `title: User Guide` are `Example-User-Guide.md`; every `*.md` in a root is a document, so a root holds no `README.md`. pandoc reads it as GitHub-flavoured Markdown, any warning failing the run, as does an image that is a git-lfs pointer; `tools/docx_filter.py`'s docstring gives what else fails it and how a passage in another language is tagged.

A draft, with no version line on its covers, renders from the image as built, so after `make build`:

```sh
docker compose --profile test run --rm -T tooling_test bin/build-docx --version '' --date '' > docx.tar
```

A repository setting `DOCX = DIR` before including `common.mk` gets `make docx`, which renders every document and, once the set has unpacked, replaces each `*.docx` and `*.dotx` file at the top of `DIR`, or of the directory it links to, so a document renamed or removed leaves none behind. It stamps them with the commit's version, as lib-shell-common's `project/version` prints it less any `-dirty`, which needs a tag in reach, and the commit's date. It refuses to run where it can read no version or date, or where, under the commit's version, `git status` lists any change but those `*.docx` and `*.dotx` files, since the stamp would name a commit that does not hold what was rendered. `DOCX_VERSION` and `DOCX_DATE` set either instead, and a `DOCX_VERSION` other than the commit's skips the check on changes:

```make
DOCX = dist

include lib/design-tools/common.mk
```

`make docx` renders from the image's copy of the tree, at `/home/x/r`. A repository whose documents live elsewhere, such as in other checkouts, sets `DOCX_RUN_ARGS` to the `docker compose run` options that bind them read-only into `tooling_test`, and names each bound directory in `docx_args` by `--root`. Only the repository's own tree is checked for changes, so bound documents take the commit's version and date whatever their state, unless `DOCX_VERSION` and `DOCX_DATE` are set:

```make
DOCX = dist
DOCX_RUN_ARGS = -v $(abspath ../handbook/docs):/home/x/r/handbook:ro

include lib/design-tools/common.mk
```

```bash
docx_args() {
    printf '%s\0' --template Template.dotx --root handbook --author 'Example Ltd'
}
```

A repository holding a Word template tests it with a sample render through `tools/docx-render`, with its own `--template`, `--root` and flags, rather than through `bin/build-docx` and `docx_args`.

## Diffing Word files

`bin/docx-txt FILE` writes the text of a Word document or template as `tools/docx-txt` reads it, in the image, for git's `textconv`; it runs the image as built, since a build's progress would go to stdout, so `make build` comes first. A repository links it and names it the diff driver for Word files, the attributes committed and the driver set in each clone:

```sh
ln -s ../lib/design-tools/bin/docx-txt bin/docx-txt
printf '%s\n' '*.docx diff=word' '*.dotx diff=word' >> .gitattributes
git config diff.word.textconv bin/docx-txt
git config diff.word.cachetextconv true
```

## Testing a design in Python

`bin/test` runs pytest with `tools/` on `PYTHONPATH`, so a repository's tests import:

- `design_colour` – WCAG luminance and contrast, compositing at an opacity over a ground, CIELAB and CIE76 ΔE on opaque colours, and `flatten`, the opaque colour an alpha form shows over a ground.
- `design_render` – serving a tree, and rendering or taking a screenshot of a page in headless Chromium, the harness under `tools/render-check`.
- `design_ttf` – a TrueType font's tables, single lines, Windows US English names, the ones Word reads, and `coverage`, the characters it maps to a glyph.
- `design_fonts` – a fonts directory checked against its `SHA256SUMS`, and a stylesheet's `@font-face` rules against the font files they name.

## Working on this repository

### Setting up a working copy

Working on this repository needs Docker with Compose v2, git, GNU make 3.82 or newer, whose recipes run under Bash 4.4 or newer, and, for `make upgrade`, which runs on the host, what lib-shell-common's *Adding the library to a repository* lists for `docker/` and `project/`.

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

`make format` rewrites the tree in place with each tool's safe fixes, through the mounts `docker-compose.yml` names for the `tooling` service; a write anywhere else is lost, so a new top-level file or folder a tool formats gets a mount there:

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

`make upgrade` is lib-shell-common's *Upgrading the library*: it refuses a tree with changes, moves `lib/shell-common`, re-pins each `# TRACK` line in the `Dockerfile`, the workflows and `consumer.build.yml` (lib-shell-common's *Pinning versions*), then builds, formats, tests and commits the result as `Upgrade pins`, and never pushes. A workflow with a proposal in `.github/workflows.new/` is re-pinned there alone.

```sh
make upgrade
```

Where the build or tests fail, fix them, then finish with `make upgrade-post`; to abandon the upgrade instead, run `make upgrade-discard`.

### Changing the workflows

A change to a workflow is proposed as the whole file under `.github/workflows.new/`, for a maintainer to move into `.github/workflows/`; `make lint` checks it there.

### Reviewing pull requests

Reviews gate merges as lib-shell-common's *Gating merges on reviews* gives.

## Licence

Copyright © [Nicolas Williams](https://tiredpixel.com). It is free software, released under the BSD 3-Clause licence, and may be redistributed under the terms specified in `LICENSE`.
