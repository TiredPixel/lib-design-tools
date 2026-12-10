"""tools/docx-render: what it builds, hands pandoc and the finisher, and refuses.

Each case runs the real script, from a repository holding only what the script reads,
with stand-ins first on PATH for pandoc, which records how it was called and writes a
fixed DOCX, and for python3, which the finisher starts through env: given the finisher,
it records how it was called in its place, and it runs the real python3 for anything
else, as for the script's own checks. yq is the real one, since the script decides on
what it prints. bin/build-docx, the real pandoc and the real finisher are left to
test/bin/test_build_docx.py.
"""

import os
import pathlib
import shlex
import shutil
import subprocess

import temp_tree
import tools_loader
from child import WAIT_S
from docx_fixture import LFS, zipped

SCRIPT = tools_loader.TOOLS / "docx-render"
FINISHER = tools_loader.TOOLS / "docx-finish"
FILTER = tools_loader.TOOLS / "docx-styles"
PLAIN_CODE = tools_loader.TOOLS / "docx-code"
RAW = tools_loader.TOOLS / "docx-raw"
PYTHON3 = shutil.which("python3")
if PYTHON3 is None:
    raise RuntimeError("no python3 on PATH for the stand-in to run")
USAGE = (
    "Usage: docx-render --template DOTX --out DIR --root DIR [--root DIR]... "
    "--version VERSION --date DATE [--author NAME] [--character-styles] "
    "[--number-headings] [--new-page-chapters] [--header-title] [--list-styles] "
    "[NAME]\n"
)

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

STAND_IN = """\
#!/usr/bin/env bash
set -Eeuo pipefail
shopt -s inherit_errexit failglob

"""

# The arguments a stand-in was called with, NUL-separated so that an empty one
# survives; pandoc's also keeps the defaults file it was given, which the script deletes
# on exit.
RECORD = """\
n=0
while [ -e "{record}/{tool}.$n" ]; do
    n=$((n + 1))
done
printf '%s\\0' "$@" > "{record}/{tool}.$n"
"""

PANDOC = """\
while [ $# -gt 0 ]; do
    case $1 in
        -o)
            cp -- "{rendered}" "$2"
            shift
            ;;
        --defaults=*)
            cp -- "${{1#--defaults=}}" "{record}/pandoc.$n.defaults"
            ;;
    esac
    shift
done
exit {status}
"""

# Only where python3 is handed the finisher, its path dropped from what is recorded;
# anything else, such as the checks beside the script, runs the real python3 unchanged.
PYTHON = """\
if [ $# -eq 0 ] || [ "$(readlink -f -- "$1" || true)" != {finisher} ]; then
    exec {python3} "$@"
fi
shift
"""

FINISH = "exit {status}\n"

PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"


def styles(*held):
    """A template holding only a styles part, with each (type, id, name) in `held`."""
    return zipped(
        {
            "word/styles.xml": f'<w:styles xmlns:w="{W}">'
            + "".join(
                f'<w:style w:type="{kind}" w:styleId="{style_id}">'
                + ("" if name is None else f'<w:name w:val="{name}"/>')
                + "</w:style>"
                for kind, style_id, name in held
            )
            + "</w:styles>"
        }
    )


class Case(temp_tree.TempTreeTestCase):
    """A repository holding a template, and no documents yet."""

    def setUp(self):
        super().setUp()
        self.repo = self.root / "repo"
        self.stubs = self.root / "stubs"
        self.record = self.root / "record"
        self.record.mkdir()
        self.script = SCRIPT
        self.write("repo/Template.dotx", b"")
        self.render({"word/document.xml": "<w:document/>"})
        self.stub_pandoc()
        self.stub_finish()

    def executable(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def render(self, parts):
        """Have the stand-in pandoc write a DOCX of `parts`."""
        self.write("rendered.docx", zipped(parts))

    def stub_pandoc(self, status=0):
        self.executable(
            self.stubs / "pandoc",
            STAND_IN
            + RECORD.format(record=self.record, tool="pandoc")
            + PANDOC.format(
                record=self.record, rendered=self.root / "rendered.docx", status=status
            ),
        )

    def stub_finish(self, status=0):
        self.executable(
            self.stubs / "python3",
            STAND_IN
            + PYTHON.format(
                finisher=shlex.quote(str(FINISHER)), python3=shlex.quote(PYTHON3)
            )
            + RECORD.format(record=self.record, tool="finish")
            + FINISH.format(status=status),
        )

    def copy_script(self, *beside):
        """Run a copy of the script, alone in a directory but for each of `beside`.

        Resolved, as the script resolves its own path.
        """
        tools = self.root.resolve() / "tools"
        tools.mkdir()
        shutil.copy2(SCRIPT, tools)
        for name in beside:
            self.executable(tools / name, "")
        self.script = tools / SCRIPT.name
        return tools

    def document(
        self, docs, title="Guide", category=None, subtitle=None, lang="en", name=None
    ):
        """A document whose sidecar carries each field not None.

        It is named after its category and title by default, as the script demands.
        """
        if name is None:
            name = " ".join(filter(None, [category, title])).replace(" ", "-")
        fields = {"category": category, "title": title, "subtitle": subtitle}
        fields["lang"] = lang
        self.write(f"repo/{docs}/{name}.md", "# Body\n")
        self.write(
            f"repo/{docs}/{name}.yml",
            "".join(f"{k}: {v}\n" for k, v in fields.items() if v is not None),
        )
        return f"{docs}/{name}.md"

    def run_script(self, *args, **env):
        environment = {**os.environ, **env}
        environment["PATH"] = f"{self.stubs}{os.pathsep}{environment['PATH']}"
        return subprocess.run(
            [self.script, *args],
            cwd=self.repo,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=WAIT_S,
        )

    def docx(self, *args, roots=("docs",), version="1.2", date="2026-09-04", **env):
        """Run the script on `roots`, whose stdout must stay empty.

        Everything it says is on stderr.
        """
        options = ["--template", "Template.dotx", "--out", "dist"]
        for root in roots:
            options += ["--root", root]
        options += ["--version", version, "--date", date]
        result = self.run_script(*options, *args, **env)
        self.assertEqual(result.stdout, "")
        return result

    def calls(self, tool):
        """The argument lists `tool` was called with, in order."""
        calls = []
        while (path := self.record / f"{tool}.{len(calls)}").exists():
            calls.append(path.read_text(encoding="utf-8").split("\0")[:-1])
        return calls

    def defaults(self, call=0):
        return (self.record / f"pandoc.{call}.defaults").read_text(encoding="utf-8")

    def wrote(self, name):
        return f"docx-render: wrote {name}.docx\n"

    def built(self, count):
        return f"docx-render: built {count} document(s)\n"

    def out(self):
        """The names in --out, which must exist."""
        return sorted(p.name for p in (self.repo / "dist").iterdir())


class TestArguments(Case):
    """The template, output directory, roots, version and date the caller gives."""

    def setUp(self):
        super().setUp()
        self.document("docs")
        self.required = {
            "--template": "Template.dotx",
            "--out": "dist",
            "--root": "docs",
            "--version": "1.2",
            "--date": "2026-09-04",
        }

    def test_refuses_a_run_missing_a_required_argument(self):
        for missing in self.required:
            with self.subTest(missing):
                args = [
                    x
                    for flag, value in self.required.items()
                    if flag != missing
                    for x in (flag, value)
                ]
                result = self.run_script(*args)
                self.assertEqual(
                    (result.returncode, result.stdout, result.stderr), (2, "", USAGE)
                )
                self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_a_malformed_command_line(self):
        given = [x for pair in self.required.items() for x in pair]
        for args in (
            [*given, "Guide", "Other"],
            [*given, "--template", "Template.dotx"],
            [*given, "--out", "dist"],
            [*given, "--version", "1.3"],
            [*given, "--date", ""],
            [*given, "--author"],
            [*given, "--out"],
            [*given, "--root"],
            [*given, "--date"],
            [*given, "--bogus"],
            ["--template", "", *given[2:]],
            [*given[:2], "--out", "", *given[4:]],
        ):
            with self.subTest(args):
                result = self.run_script(*args)
                self.assertEqual(
                    (result.returncode, result.stdout, result.stderr), (2, "", USAGE)
                )
                self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_a_date_other_than_a_calendar_day_before_rendering(self):
        for date in (
            "20260904",
            "2026-W36-5",
            "2026-247",
            "2026-9-4",
            "2026-09-04T10:00",
            "2026-09-04 ",
            "2026-02-30",
            "2026-13-01",
            "0000-01-01",
            "٢٠٢٦-٠٩-٠٤",
            "tomorrow",
        ):
            with self.subTest(date):
                result = self.docx(date=date)
                self.assertEqual(
                    (result.returncode, result.stderr),
                    (
                        2,
                        f"{USAGE}docx-render: --date {date}: not a YYYY-MM-DD date\n",
                    ),
                )
                self.assertEqual(self.calls("pandoc"), [])

    def test_takes_one_author_and_refuses_a_second(self):
        """Even after an empty one, as with each option given at most once."""
        self.assertEqual(self.docx("--author", "A").returncode, 0)
        for repeat in (["A", "B"], ["", "B"]):
            with self.subTest(repeat):
                shutil.rmtree(self.record)
                self.record.mkdir()
                result = self.docx("--author", repeat[0], "--author", repeat[1])
                self.assertEqual((result.returncode, result.stderr), (2, USAGE))
                self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_a_blank_author_before_rendering(self):
        """It would blank the Author property and every Author field filled."""
        for author in ("", " ", "\t \n"):
            with self.subTest(author=author):
                result = self.docx("--author", author)
                self.assertEqual(
                    (result.returncode, result.stderr),
                    (2, f"{USAGE}docx-render: --author is blank\n"),
                )
                self.assertEqual(self.calls("pandoc"), [])

    def test_accepts_a_leap_day(self):
        result = self.docx(date="2028-02-29")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_prints_its_usage_on_request(self):
        result = self.run_script("--help")
        self.assertEqual((result.returncode, result.stdout), (0, USAGE))

    def test_refuses_a_template_that_is_no_file(self):
        result = self.run_script(
            "--template",
            "Gone.dotx",
            *[x for pair in list(self.required.items())[1:] for x in pair],
        )
        self.assertEqual(
            (result.returncode, result.stderr),
            (1, "docx-render: Gone.dotx: no such file\n"),
        )
        self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_a_root_that_is_no_directory(self):
        result = self.docx(roots=("docs", "gone"))
        self.assertEqual(
            (result.returncode, result.stderr),
            (1, "docx-render: gone: no such directory\n"),
        )
        self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_to_run_without_the_finisher_beside_it(self):
        tools = self.copy_script("docx-code")
        result = self.docx()
        message = f"docx-render: {tools}/docx-finish: no such executable\n"
        self.assertEqual((result.returncode, result.stderr), (1, message))
        self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_to_run_without_the_code_filter_beside_it(self):
        tools = self.copy_script("docx-finish")
        result = self.docx()
        message = f"docx-render: {tools}/docx-code: no such executable\n"
        self.assertEqual((result.returncode, result.stderr), (1, message))
        self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_to_run_without_the_raw_markup_filter_beside_it(self):
        tools = self.copy_script("docx-finish", "docx-code")
        result = self.docx()
        message = f"docx-render: {tools}/docx-raw: no such executable\n"
        self.assertEqual((result.returncode, result.stderr), (1, message))
        self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_to_run_without_the_media_check_beside_it(self):
        tools = self.copy_script("docx-finish", "docx-code", "docx-raw")
        result = self.docx()
        message = f"docx-render: {tools}/docx-lfs-media: no such executable\n"
        self.assertEqual((result.returncode, result.stderr), (1, message))
        self.assertEqual(self.calls("pandoc"), [])

    def test_writes_into_the_out_given_making_it(self):
        result = self.run_script(
            *[x for pair in self.required.items() for x in pair][:2],
            "--out",
            "a/b",
            *[x for pair in self.required.items() for x in pair][4:],
        )
        self.assertEqual(
            (result.returncode, result.stderr), (0, self.wrote("Guide") + self.built(1))
        )
        self.assertTrue((self.repo / "a" / "b" / "Guide.docx").is_file())

    def test_refuses_a_run_that_renders_nothing(self):
        (self.repo / "empty").mkdir()
        (self.repo / "bare").mkdir()
        result = self.docx(roots=("empty", "bare"))
        self.assertEqual(
            (result.returncode, result.stderr),
            (1, "docx-render: no documents under: empty bare\n"),
        )
        self.assertEqual(self.calls("pandoc"), [])

    def test_passes_an_empty_root_beside_one_holding_documents(self):
        (self.repo / "empty").mkdir()
        result = self.docx(roots=("empty", "docs"))
        self.assertEqual(
            (result.returncode, result.stderr), (0, self.wrote("Guide") + self.built(1))
        )


class TestEnvironment(Case):
    """Variables named as the script's options, which count for nothing."""

    def setUp(self):
        super().setUp()
        self.document("docs", title="Guide")
        self.given = {
            "--template": "Template.dotx",
            "--out": "dist",
            "--root": "docs",
            "--version": "1.2",
            "--date": "2026-09-04",
        }

    def args(self, missing=None):
        return [
            x
            for flag, value in self.given.items()
            if flag != missing
            for x in (flag, value)
        ]

    def test_takes_no_missing_option_from_the_environment(self):
        # Each alone, since one given as well would be refused as a repeat.
        for missing in ("--template", "--out", "--version", "--date"):
            with self.subTest(missing):
                env = {missing.removeprefix("--"): self.given[missing]}
                result = self.run_script(*self.args(missing), **env)
                self.assertEqual(
                    (result.returncode, result.stdout, result.stderr), (2, "", USAGE)
                )
                self.assertEqual(self.calls("pandoc"), [])

    def test_takes_no_author_from_the_environment(self):
        """Neither as the author nor as one given already, refusing --author."""
        for given, handed in (
            (["--author", "Given"], ["--author=Given"]),
            ([], []),
        ):
            with self.subTest(given):
                shutil.rmtree(self.record)
                self.record.mkdir()
                result = self.run_script(*self.args(), *given, author="Env")
                self.assertEqual(result.returncode, 0, result.stderr)
                [call] = self.calls("finish")
                self.assertEqual([a for a in call if "--author" in a], handed)

    def test_takes_no_name_from_the_environment(self):
        result = self.run_script(*self.args(), name="Missing")
        self.assertEqual(
            (result.returncode, result.stderr), (0, self.wrote("Guide") + self.built(1))
        )


class TestNamed(Case):
    """docx-render NAME, which builds the one document of that name."""

    def setUp(self):
        super().setUp()
        self.document("docs", title="Guide")
        (self.repo / "engine" / "docs").mkdir(parents=True)

    def test_builds_it_from_the_root_holding_it(self):
        src = self.document("engine/docs", title="Manual")
        result = self.docx("Manual", roots=("docs", "engine/docs"))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, self.wrote("Manual"))
        [call] = self.calls("pandoc")
        self.assertEqual(call[-1], src)
        self.assertIn("--resource-path=.:engine/docs", call)
        self.assertEqual(len(self.calls("finish")), 1)
        self.assertEqual(self.out(), ["Manual.docx"])

    def test_refuses_a_name_no_root_holds(self):
        result = self.docx("Missing", roots=("docs", "engine/docs"))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr,
            "docx-render: no Missing.md in any docs root: docs engine/docs\n",
        )

    def test_refuses_a_name_two_roots_hold(self):
        self.document("engine/docs", title="Guide")
        result = self.docx("Guide", roots=("docs", "engine/docs"))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr,
            "docx-render: ambiguous: Guide.md exists in docs engine/docs\n",
        )
        self.assertEqual(self.calls("pandoc"), [])


class TestAll(Case):
    """docx-render with no name, which builds every document in every root."""

    def test_writes_each_document_and_counts_them(self):
        self.document("docs", title="Guide")
        self.document("docs", title="Handbook")
        self.document("engine/docs", title="Manual")
        result = self.docx(roots=("docs", "engine/docs"))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            result.stderr,
            self.wrote("Guide")
            + self.wrote("Handbook")
            + self.wrote("Manual")
            + self.built(3),
        )
        self.assertEqual(self.out(), ["Guide.docx", "Handbook.docx", "Manual.docx"])
        self.assertEqual(len(self.calls("finish")), 3)

    def test_takes_the_roots_in_the_order_given(self):
        self.document("engine/docs", title="Alpha")
        self.document("docs", title="Zulu")
        result = self.docx(roots=("docs", "engine/docs"))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            result.stderr, self.wrote("Zulu") + self.wrote("Alpha") + self.built(2)
        )

    def test_refuses_two_roots_building_one_name(self):
        self.document("docs", title="Guide")
        self.document("engine/docs", title="Guide")
        result = self.docx(roots=("docs", "engine/docs"))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr,
            self.wrote("Guide")
            + "docx-render: name collision: engine/docs/Guide.md and "
            "docs/Guide.md both build Guide.docx\n",
        )
        self.assertEqual(len(self.calls("pandoc")), 1)


class TestPlacing(Case):
    """--out, which gains a document only once it is finished."""

    def setUp(self):
        super().setUp()
        self.document("docs", title="Guide")
        self.previous = self.write("repo/dist/Guide.docx", b"previous")

    def test_renders_and_finishes_outside_the_out(self):
        self.assertEqual(self.docx().returncode, 0)
        [pandoc] = self.calls("pandoc")
        rendered = pathlib.Path(pandoc[pandoc.index("-o") + 1])
        self.assertEqual(rendered.name, "Guide.docx")
        self.assertTrue(rendered.is_absolute())
        self.assertEqual(self.calls("finish")[0][0], f"--input={rendered}")
        self.assertEqual(
            (self.repo / "dist" / "Guide.docx").read_bytes(),
            (self.root / "rendered.docx").read_bytes(),
        )
        self.assertEqual(self.out(), ["Guide.docx"])

    def test_leaves_the_previous_document_where_a_step_fails(self):
        for step in ("pandoc", "finish", "media"):
            with self.subTest(step):
                self.stub_pandoc(status=3 if step == "pandoc" else 0)
                self.stub_finish(status=4 if step == "finish" else 0)
                media = {"word/media/image1.png": LFS} if step == "media" else {}
                self.render({"word/document.xml": "<w:document/>", **media})
                result = self.docx()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.previous.read_bytes(), b"previous")
                self.assertEqual(self.out(), ["Guide.docx"])


class TestImages(Case):
    """Images, which must be the files themselves rather than git-lfs pointers."""

    def setUp(self):
        super().setUp()
        self.document("docs", title="Guide")
        self.image = "docs/Guide/shots/home.png"

    def test_refuses_a_git_lfs_pointer_under_the_document_s_directory(self):
        self.write("repo/docs/Guide/logo.png", PNG)
        self.write(f"repo/{self.image}", LFS)
        result = self.docx()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr,
            f"docx-render: {self.image}: a git-lfs pointer, not the file itself; run "
            "git lfs pull in the repository that owns it\n",
        )
        self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_a_git_lfs_pointer_pandoc_embedded_from_elsewhere(self):
        """An image outside <root>/<name>/, which only the rendered DOCX shows."""
        self.write("repo/docs/Guide.md", "# Body\n\n![Shot](../shared/shot.png)\n")
        self.write("repo/shared/shot.png", LFS)
        self.render(
            {
                "word/document.xml": "<w:document/>",
                "word/media/rId20.png": PNG,
                "word/media/rId21.png": LFS,
            }
        )
        result = self.docx()
        message = (
            "docx-render: docs/Guide.md: word/media/rId21.png is a git-lfs pointer, "
            "not the image; run git lfs pull in the repository that owns it\n"
        )
        self.assertEqual((result.returncode, result.stderr), (1, message))
        self.assertEqual(self.calls("finish"), [])
        self.assertFalse((self.repo / "dist").exists())

    def test_accepts_a_real_file(self):
        cases = {
            "png": PNG,
            "empty": b"",
            "shorter than a pointer": b"version https://git-lfs",
        }
        for case, content in cases.items():
            with self.subTest(case):
                shutil.rmtree(self.repo / "dist", ignore_errors=True)
                self.write(f"repo/{self.image}", content)
                self.render(
                    {"word/document.xml": "<w:document/>", "word/media/a.png": content}
                )
                result = self.docx()
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stderr, self.wrote("Guide") + self.built(1))


class TestSidecar(Case):
    """The sidecar's fields, and the file name they dictate."""

    def test_refuses_a_document_without_one_naming_it(self):
        self.document("docs", title="Guide")
        self.write("repo/docs/README.md", "# Read me\n")
        result = self.docx()
        self.assertEqual(
            (result.returncode, result.stderr),
            (
                1,
                self.wrote("Guide") + "docx-render: docs/README.yml: no such file; "
                "every docs/*.md is a document, with its sidecar beside it\n",
            ),
        )
        self.assertEqual(len(self.calls("pandoc")), 1)

    def test_refuses_one_that_is_not_a_mapping_naming_it(self):
        for case, text in {
            "list": "- title\n- lang\n",
            "scalar": "Guide\n",
            "empty": "",
            "two documents": "title: Guide\nlang: en\n---\ntitle: Guide\nlang: en\n",
        }.items():
            with self.subTest(case):
                self.document("docs", title="Guide")
                self.write("repo/docs/Guide.yml", text)
                result = self.docx()
                self.assertEqual(
                    (result.returncode, result.stderr),
                    (1, "docx-render: docs/Guide.yml: not a YAML mapping\n"),
                )
                self.assertEqual(self.calls("pandoc"), [])

    def test_puts_yq_s_complaint_about_one_that_does_not_parse_as_its_own(self):
        self.document("docs", title="Guide")
        self.write("repo/docs/Guide.yml", "title: [Guide\n")
        result = self.docx()
        self.assertEqual(result.returncode, 1)
        # The rest is yq's to word.
        [line] = result.stderr.splitlines()
        self.assertTrue(line.startswith("docx-render: docs/Guide.yml: "), line)
        self.assertNotIn("Error:", line)
        self.assertEqual(self.calls("pandoc"), [])

    def test_stops_on_a_missing_or_null_title_or_lang(self):
        for key in ["title", "lang"]:
            for value in [None, "null", "~"]:
                with self.subTest(key=key, value=value):
                    fields = {"title": "Guide", "lang": "en", key: value}
                    src = self.document("docs", name="Guide", **fields)
                    result = self.docx()
                    meta = pathlib.PurePath(src).with_suffix(".yml")
                    self.assertEqual(
                        (result.returncode, result.stderr),
                        (1, f"docx-render: {meta}: no {key}\n"),
                    )
                    self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_a_field_that_is_a_list_or_a_mapping(self):
        for key in ["category", "title", "subtitle", "lang"]:
            for value, kind in [("[a]", "list"), ("{a: b}", "mapping")]:
                with self.subTest(key=key, kind=kind):
                    fields = {"title": "Guide", "lang": "en", key: value}
                    src = self.document("docs", name="Guide", **fields)
                    result = self.docx()
                    meta = pathlib.PurePath(src).with_suffix(".yml")
                    self.assertEqual(
                        (result.returncode, result.stderr),
                        (1, f"docx-render: {meta}: {key}: a {kind}, not text\n"),
                    )
                    self.assertEqual(self.calls("pandoc"), [])

    def test_takes_an_alias_as_the_node_its_anchor_names(self):
        """Not as the alias's own name, which yq gives an alias for its text."""
        self.document("docs", title="Guide")
        self.write(
            "repo/docs/Guide.yml",
            "a: &x Release notes\ntitle: Guide\nsubtitle: *x\nlang: en\n",
        )
        result = self.docx()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.defaults(),
            'metadata:\n  title: "Guide"\n  subject: "Release notes"\n'
            '  lang: "en"\n  toc-title: "Contents"\n  Version: "1.2"\n',
        )
        [call] = self.calls("finish")
        self.assertIn("--subtitle=Release notes", call)

    def test_refuses_an_alias_to_what_it_would_refuse_written_out(self):
        for key, anchored, complaint in [
            ("title", "~", "no title"),
            ("lang", "~", "no lang"),
            ("subtitle", "{b: c}", "subtitle: a mapping, not text"),
            ("category", "[b]", "category: a list, not text"),
        ]:
            with self.subTest(key=key):
                fields = {"title": "Guide", "lang": "en", key: "*x"}
                src = self.document("docs", name="Guide")
                meta = pathlib.PurePath(src).with_suffix(".yml")
                self.write(
                    f"repo/{meta}",
                    f"a: &x {anchored}\n"
                    + "".join(f"{k}: {v}\n" for k, v in fields.items()),
                )
                result = self.docx()
                self.assertEqual(
                    (result.returncode, result.stderr),
                    (1, f"docx-render: {meta}: {complaint}\n"),
                )
                self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_a_name_other_than_category_and_title(self):
        src = self.document("docs", category="Example", title="Guide", name="Guide")
        result = self.docx()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr,
            f"docx-render: name mismatch: {src} declares 'Example Guide', so it must "
            "be named Example-Guide.md\n",
        )
        self.assertEqual(self.calls("pandoc"), [])

    def test_quotes_the_title_alone_when_there_is_no_category(self):
        src = self.document("docs", title="User Guide", name="Guide")
        result = self.docx()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr,
            f"docx-render: name mismatch: {src} declares 'User Guide', so it must be "
            "named User-Guide.md\n",
        )

    def test_names_a_document_with_no_category_after_its_title(self):
        for category in [None, "null"]:
            with self.subTest(category=category):
                shutil.rmtree(self.repo / "docs", ignore_errors=True)
                self.document(
                    "docs", category=category, title="User Guide", name="User-Guide"
                )
                result = self.docx()
                self.assertEqual(result.returncode, 0)
                self.assertEqual(
                    result.stderr, self.wrote("User-Guide") + self.built(1)
                )

    def test_names_a_document_after_category_and_title_hyphenated(self):
        self.document("docs", category="Example Engine", title="User Manual")
        result = self.docx()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            result.stderr, self.wrote("Example-Engine-User-Manual") + self.built(1)
        )


class TestCharacterStyles(Case):
    """--character-styles, which renders bold and italic in the template's styles."""

    def setUp(self):
        super().setUp()
        self.document("docs", title="Guide")

    def test_hands_pandoc_the_filter_where_the_template_holds_both_styles(self):
        self.write(
            "repo/Template.dotx",
            styles(
                ("paragraph", "Normal", "Normal"),
                ("character", "Strong", "Strong"),
                ("character", "Emphasis", "Emphasis"),
            ),
        )
        self.assertEqual(self.docx("--character-styles").returncode, 0)
        [call] = self.calls("pandoc")
        # The raw markup filter last, so it checks what the writer is handed.
        self.assertEqual(
            [a for a in call if a.startswith("--filter")],
            [f"--filter={PLAIN_CODE}", f"--filter={FILTER}", f"--filter={RAW}"],
        )

    def test_takes_each_style_by_name_whatever_its_id(self):
        # As a template Word saved in another language holds them.
        self.write(
            "repo/Template.dotx",
            styles(
                ("character", "Fett", "Strong"),
                ("character", "Hervorhebung", "Emphasis"),
            ),
        )
        self.assertEqual(self.docx("--character-styles").returncode, 0)
        [call] = self.calls("pandoc")
        self.assertIn(f"--filter={FILTER}", call)

    def test_hands_pandoc_only_the_code_and_raw_markup_filters_unasked(self):
        self.assertEqual(self.docx().returncode, 0)
        [call] = self.calls("pandoc")
        self.assertEqual(
            [a for a in call if a.startswith("--filter")],
            [f"--filter={PLAIN_CODE}", f"--filter={RAW}"],
        )

    def test_refuses_a_template_lacking_either_style_before_rendering(self):
        emphasis = ("character", "Emphasis", "Emphasis")
        strong = ("character", "Strong", "Strong")
        for case, (missing, held) in {
            "Strong absent": ("Strong", [emphasis]),
            "Strong a paragraph style": (
                "Strong",
                [emphasis, ("paragraph", "Strong", "Strong")],
            ),
            "Strong under another name": (
                "Strong",
                [emphasis, ("character", "Strong", "Bold")],
            ),
            "Strong unnamed": ("Strong", [emphasis, ("character", "Strong", None)]),
            "Emphasis absent": ("Emphasis", [strong]),
        }.items():
            with self.subTest(case):
                self.write("repo/Template.dotx", styles(*held))
                result = self.docx("--character-styles")
                message = (
                    f"docx-render: Template.dotx: no character style named {missing}, "
                    "for --character-styles\n"
                )
                self.assertEqual((result.returncode, result.stderr), (1, message))
                self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_a_template_it_cannot_read(self):
        for case, content in {
            "not a zip": b"",
            "no styles": zipped({"word/document.xml": "<w:document/>"}),
            "malformed styles": zipped({"word/styles.xml": "<w:styles"}),
        }.items():
            with self.subTest(case):
                self.write("repo/Template.dotx", content)
                result = self.docx("--character-styles")
                self.assertEqual(result.returncode, 1)
                self.assertTrue(
                    result.stderr.startswith("docx-render: Template.dotx: "),
                    result.stderr,
                )
                self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_to_run_without_the_filter_beside_it(self):
        tools = self.copy_script("docx-finish", "docx-code")
        result = self.docx("--character-styles")
        message = f"docx-render: {tools}/docx-styles: no such executable\n"
        self.assertEqual((result.returncode, result.stderr), (1, message))
        self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_to_run_without_the_style_check_beside_it(self):
        tools = self.copy_script("docx-finish", "docx-code", "docx-styles")
        result = self.docx("--character-styles")
        message = f"docx-render: {tools}/docx-style-check: no such executable\n"
        self.assertEqual((result.returncode, result.stderr), (1, message))
        self.assertEqual(self.calls("pandoc"), [])

    def test_runs_the_finisher_and_filter_beside_it_through_a_link(self):
        link = self.root / "elsewhere" / "docx-render"
        link.parent.mkdir()
        link.symlink_to(SCRIPT)
        self.script = link
        self.write(
            "repo/Template.dotx",
            styles(
                ("character", "Strong", "Strong"),
                ("character", "Emphasis", "Emphasis"),
            ),
        )
        result = self.docx("--character-styles")
        self.assertEqual(
            (result.returncode, result.stderr), (0, self.wrote("Guide") + self.built(1))
        )
        [call] = self.calls("pandoc")
        self.assertIn(f"--filter={FILTER}", call)
        self.assertIn(f"--filter={PLAIN_CODE}", call)
        self.assertIn(f"--filter={RAW}", call)
        self.assertEqual(len(self.calls("finish")), 1)


class TestCalls(Case):
    """What pandoc and the finisher are handed."""

    def test_hands_pandoc_the_document_and_its_metadata(self):
        src = self.document(
            "docs",
            category="Example Engine",
            title="User Manual",
            subtitle="How to run it",
            lang="en-GB",
        )
        self.assertEqual(self.docx().returncode, 0)
        [call] = self.calls("pandoc")
        defaults = call[4]
        self.assertTrue(defaults.startswith("--defaults="), call)
        self.assertTrue(defaults.endswith("/defaults.yaml"), call)
        rendered = call[-2]
        self.assertTrue(rendered.endswith("/Example-Engine-User-Manual.docx"), call)
        self.assertEqual(
            call[:4] + call[5:-2] + call[-1:],
            [
                "--fail-if-warnings",
                "--from=gfm",
                "--reference-doc=Template.dotx",
                "--resource-path=.:docs",
                f"--filter={PLAIN_CODE}",
                f"--filter={RAW}",
                "--toc",
                "--toc-depth=2",
                "-o",
                src,
            ],
        )
        self.assertEqual(
            self.defaults(),
            "metadata:\n"
            '  category: "Example Engine"\n'
            '  title: "User Manual"\n'
            '  subject: "How to run it"\n'
            '  lang: "en-GB"\n'
            '  toc-title: "Contents"\n'
            '  Version: "1.2"\n',
        )

    def test_leaves_category_and_subject_out_of_the_metadata_when_absent(self):
        self.document("docs", title="Guide", lang="fr")
        self.assertEqual(self.docx().returncode, 0)
        self.assertEqual(
            self.defaults(),
            'metadata:\n  title: "Guide"\n  lang: "fr"\n'
            '  toc-title: "Contents"\n  Version: "1.2"\n',
        )

    def test_keeps_a_quote_and_a_backslash_in_the_metadata(self):
        """Neither ends its value early nor is read as an escape."""
        source = self.document("docs", title="Guide", name='A-"B"-\\-C')
        self.write(
            f"repo/{pathlib.PurePath(source).with_suffix('.yml')}",
            "title: 'A \"B\" \\ C'\nsubtitle: 'say \"hi\"'\nlang: en\n",
        )
        self.assertEqual(self.docx(version='1.10"\\').returncode, 0)
        self.assertEqual(
            self.defaults(),
            'metadata:\n  title: "A \\"B\\" \\\\ C"\n'
            '  subject: "say \\"hi\\""\n  lang: "en"\n'
            '  toc-title: "Contents"\n  Version: "1.10\\"\\\\"\n',
        )

    def test_removes_its_build_directory(self):
        self.document("docs")
        self.assertEqual(self.docx().returncode, 0)
        [call] = self.calls("pandoc")
        defaults = pathlib.Path(call[4].removeprefix("--defaults="))
        self.assertFalse(defaults.parent.exists())

    def finish_call(self, name="Guide"):
        """The finisher's arguments but the input, which lies in the build directory."""
        [call] = self.calls("finish")
        self.assertTrue(call[0].startswith("--input="), call)
        self.assertTrue(call[0].endswith(f"/{name}.docx"), call)
        return call[1:]

    def test_hands_the_finisher_every_field(self):
        self.document(
            "docs",
            category="Example Engine",
            title="User Manual",
            subtitle="How to run it",
        )
        result = self.docx()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            self.finish_call("Example-Engine-User-Manual"),
            [
                "--template=Template.dotx",
                "--category=Example Engine",
                "--title=User Manual",
                "--subtitle=How to run it",
                "--version=1.2",
                "--date=2026-09-04",
            ],
        )

    def test_hands_the_finisher_an_unstamped_draft_and_the_absent_fields(self):
        """An empty version and date, which the environment cannot fill."""
        self.document("docs", title="Guide")
        result = self.docx(version="", date="", VERSION="9.9", DATE="2026-01-01")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.finish_call(),
            [
                "--template=Template.dotx",
                "--category=",
                "--title=Guide",
                "--subtitle=",
                "--version=",
                "--date=",
            ],
        )
        self.assertTrue(self.defaults().endswith('  Version: ""\n'))

    def test_hands_the_finisher_a_value_starting_with_a_hyphen_as_a_value(self):
        self.document("docs", title="Guide", subtitle="-beta")
        self.assertEqual(self.docx(version="-1").returncode, 0)
        call = self.finish_call()
        self.assertIn("--subtitle=-beta", call)
        self.assertIn("--version=-1", call)

    def test_takes_each_field_as_the_text_written_whatever_yaml_reads_it_as(self):
        """In the name check, the metadata and the finisher's cover alike."""
        for case, (value, name) in {
            "float": ("1.10", "1.10"),
            "hexadecimal": ("0x10", "0x10"),
            "boolean": ("True", "True"),
            "quoted null": ("'null'", "null"),
        }.items():
            with self.subTest(case):
                shutil.rmtree(self.repo / "docs", ignore_errors=True)
                shutil.rmtree(self.record)
                self.record.mkdir()
                self.document(
                    "docs",
                    category=value,
                    title=value,
                    subtitle=value,
                    name=f"{name}-{name}",
                )
                result = self.docx()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    self.defaults(),
                    f'metadata:\n  category: "{name}"\n  title: "{name}"\n'
                    f'  subject: "{name}"\n  lang: "en"\n'
                    '  toc-title: "Contents"\n  Version: "1.2"\n',
                )
                self.assertEqual(
                    self.finish_call(f"{name}-{name}")[1:4],
                    [f"--category={name}", f"--title={name}", f"--subtitle={name}"],
                )

    def test_hands_the_finisher_the_author_and_pandoc_none(self):
        """The finisher alone sets the Author property."""
        self.document("docs", title="Guide")
        result = self.docx("--author", "-Nicolas Williams", "--header-title")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.finish_call()[-2:], ["--author=-Nicolas Williams", "--header-title"]
        )
        self.assertNotIn("Nicolas", self.defaults())
        self.assertNotIn("author", self.defaults())

    def test_hands_the_finisher_its_flags_as_given(self):
        self.document("docs", title="Guide")
        flags = [
            "--header-title",
            "--list-styles",
            "--number-headings",
            "--new-page-chapters",
        ]
        self.assertEqual(self.docx(*flags).returncode, 0)
        self.assertEqual(self.finish_call()[-4:], flags)

    def test_fails_with_pandoc(self):
        self.document("docs")
        self.stub_pandoc(status=3)
        result = self.docx()
        self.assertEqual(result.returncode, 3)
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.calls("finish"), [])

    def test_fails_with_the_finisher(self):
        self.document("docs", title="Guide")
        self.document("docs", title="Handbook")
        self.stub_finish(status=4)
        result = self.docx()
        self.assertEqual(result.returncode, 4)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(self.calls("pandoc")), 1)
        self.assertFalse((self.repo / "dist").exists())
