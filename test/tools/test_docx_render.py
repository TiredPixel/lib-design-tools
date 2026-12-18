"""tools/docx-render: what it builds, hands pandoc and the finisher, and refuses.

Each case runs the real script, from a repository holding only what the script reads,
with stand-ins first on PATH for pandoc, which records how it was called and, writing,
the SOURCE_DATE_EPOCH it was given, reads each document as a fixed AST, leaves a read of
stdin, the sidecar's text the document shows, to the real pandoc, and writes a fixed
DOCX, and for python3, which the finisher and the checker start through env: given
either, it records how it was called in its place, and it runs the real python3 for
anything else, as for the script itself. bin/build-docx, and the real pandoc, finisher
and checker on a document, are left to test/bin/test_build_docx.py.
"""

import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess

import temp_tree
import tools_loader
from child import WAIT_S
from docx_fixture import LFS, zipped

SCRIPT = tools_loader.TOOLS / "docx-render"
FINISHER = tools_loader.TOOLS / "docx-finish"
CHECKER = tools_loader.TOOLS / "ooxml-check"
PYTHON3 = shutil.which("python3")
if PYTHON3 is None:
    raise RuntimeError("no python3 on PATH for the stand-in to run")
PANDOC_REAL = shutil.which("pandoc")
if PANDOC_REAL is None:
    raise RuntimeError("no pandoc on PATH for the stand-in to run")
# An argparse usage error, ending with what was wrong.
USAGE = re.compile(r"\AUsage: docx-render .*\n(.*\n)*docx-render: error: (.+)\n\Z")

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

STAND_IN = """\
#!/usr/bin/env bash
set -Eeuo pipefail
shopt -s inherit_errexit failglob

"""

# The arguments a stand-in was called with, NUL-separated so that an empty one
# survives; the writing pandoc's also keeps the AST and the defaults file it was given,
# which the script deletes on exit.
RECORD = """\
n=0
while [ -e "{record}/{tool}.$n" ]; do
    n=$((n + 1))
done
printf '%s\\0' "$@" > "{record}/{tool}.$n"
"""

PANDOC = """\
if [ "${{!#}}" = - ]; then
    exec {pandoc} "$@"
fi
for arg; do
    if [ "$arg" = --to=json ]; then
{read}        cat -- "{ast}"
        exit 0
    fi
done
{write}cat > "{record}/pandoc.$n.json"
pwd -P > "{record}/pandoc.$n.cwd"
printf '%s' "${{SOURCE_DATE_EPOCH-}}" > "{record}/pandoc.$n.epoch"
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

# Only where python3 is handed the finisher or the checker, its path dropped from what
# is recorded; anything else, such as the script itself, runs the real python3
# unchanged.
PYTHON = """\
case $(readlink -f -- "${{1-}}" || true) in
    {finisher})
        tool=finish status={finish}
        ;;
    {checker})
        tool=check status={check}
        ;;
    *)
        exec {python3} "$@"
        ;;
esac
shift
"""

PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
WORD = {"t": "Str", "c": "word"}
# A number in digit groups, as pandoc reads 260 000.
GROUPS = {
    "t": "Para",
    "c": [{"t": "Str", "c": "260"}, {"t": "Space"}, {"t": "Str", "c": "000"}],
}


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
        self.read()
        self.stub_pandoc()
        self.stub_tools()

    def executable(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def render(self, parts):
        """Have the stand-in pandoc write a DOCX of `parts`."""
        self.write("rendered.docx", zipped(parts))

    def read(self, *blocks):
        """Have the stand-in pandoc read each document as `blocks`."""
        document = {"pandoc-api-version": [1, 23, 1], "meta": {}, "blocks": blocks}
        self.write("ast.json", json.dumps(document))

    def stub_pandoc(self, status=0):
        """Record each call; reading, give the AST, and writing, exit `status`."""
        self.executable(
            self.stubs / "pandoc",
            STAND_IN
            + PANDOC.format(
                read=RECORD.format(record=self.record, tool="read"),
                write=RECORD.format(record=self.record, tool="pandoc"),
                pandoc=shlex.quote(PANDOC_REAL),
                ast=self.root / "ast.json",
                record=self.record,
                rendered=self.root / "rendered.docx",
                status=status,
            ),
        )

    def stub_tools(self, finish=0, check=0):
        """Record each call of the finisher and the checker, each exiting its status."""
        self.executable(
            self.stubs / "python3",
            STAND_IN
            + PYTHON.format(
                finisher=shlex.quote(str(FINISHER)),
                checker=shlex.quote(str(CHECKER)),
                python3=shlex.quote(PYTHON3),
                finish=finish,
                check=check,
            )
            + RECORD.format(record=self.record, tool="$tool")
            + 'exit "$status"\n',
        )

    def document(
        self,
        docs,
        title="Guide",
        category=None,
        subtitle=None,
        lang="en",
        name=None,
        **more,
    ):
        """A document whose sidecar carries each field not None, `more` last.

        It is named after its category and title by default, as the script demands.
        """
        if name is None:
            name = " ".join(filter(None, [category, title])).replace(" ", "-")
        fields = {"category": category, "title": title, "subtitle": subtitle}
        fields |= {"lang": lang, **more}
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

    def docx(
        self,
        *args,
        templates=("Template.dotx",),
        roots=("docs",),
        version="1.2",
        date="2026-09-04",
        **env,
    ):
        """Run the script on `templates` and `roots`, whose stdout must stay empty.

        Everything it says is on stderr.
        """
        options = ["--out", "dist"]
        for template in templates:
            options += ["--template", template]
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

    def handed(self, call=0):
        """The blocks of the AST the writing pandoc was handed."""
        text = (self.record / f"pandoc.{call}.json").read_text(encoding="utf-8")
        return json.loads(text)["blocks"]

    def folder(self, call=0):
        """The folder the writing pandoc ran in, from the repository."""
        cwd = (self.record / f"pandoc.{call}.cwd").read_text(encoding="utf-8")
        return os.path.relpath(cwd.removesuffix("\n"), self.repo.resolve())

    def defaults(self, call=0):
        """The metadata of the defaults file pandoc was handed."""
        text = (self.record / f"pandoc.{call}.defaults").read_text(encoding="utf-8")
        [metadata] = json.loads(text).values()
        return metadata

    def assert_usage(self, result):
        """Assert `result` an argparse usage error, returning what was wrong."""
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertRegex(result.stderr, USAGE)
        self.assertEqual(self.calls("pandoc"), [])
        return USAGE.match(result.stderr)[2]

    def finish_call(self, name="Guide"):
        """The finisher's arguments but the input, which lies in the build directory."""
        [call] = self.calls("finish")
        self.assertTrue(call[0].startswith("--input="), call)
        self.assertTrue(call[0].endswith(f"/{name}.docx"), call)
        return call[1:]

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
        given = [x for pair in self.required.items() for x in pair]
        self.assert_usage(self.run_script(*given[:-2]))

    def test_refuses_a_date_not_in_yyyy_mm_dd(self):
        """Which fromisoformat would take."""
        result = self.docx(date="20260904")
        self.assertEqual(
            self.assert_usage(result),
            "argument --date: '20260904' is not a YYYY-MM-DD date",
        )

    def test_refuses_an_empty_out(self):
        """Which would otherwise be the working directory."""
        given = [x for pair in self.required.items() for x in pair]
        self.assert_usage(self.run_script(*given[:2], "--out", "", *given[4:]))

    def test_takes_one_author_and_refuses_a_second(self):
        """Even after an empty one, as with each option given at most once."""
        self.assertEqual(self.docx("--author", "A").returncode, 0)
        for repeat in (["A", "B"], ["", "B"]):
            with self.subTest(repeat):
                shutil.rmtree(self.record)
                self.record.mkdir()
                self.assert_usage(
                    self.docx("--author", repeat[0], "--author", repeat[1])
                )

    def test_refuses_a_root_that_is_no_directory(self):
        result = self.docx(roots=("docs", "gone"))
        self.assertEqual(
            (result.returncode, result.stderr),
            (1, "docx-render: gone: no such directory\n"),
        )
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
        self.assertEqual([read[-1] for read in self.calls("read")], [src, src])
        [call] = self.calls("pandoc")
        self.assertIn("--resource-path=.", call)
        self.assertEqual(self.folder(), "engine/docs")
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
            + "docx-render: name collision: engine/docs/Guide.md builds Guide.docx "
            "and docs/Guide.md builds Guide.docx\n",
        )
        self.assertEqual(len(self.calls("pandoc")), 1)


class TestPlacing(Case):
    """--out, which gains a document only once it is finished."""

    def setUp(self):
        super().setUp()
        self.document("docs", title="Guide")
        self.previous = self.write("repo/dist/Guide.docx", b"previous")

    def test_renders_finishes_and_checks_outside_the_out(self):
        self.assertEqual(self.docx().returncode, 0)
        [pandoc] = self.calls("pandoc")
        rendered = pathlib.Path(pandoc[pandoc.index("-o") + 1])
        self.assertEqual(rendered.name, "Guide.docx")
        self.assertTrue(rendered.is_absolute())
        self.assertEqual(self.calls("finish")[0][0], f"--input={rendered}")
        self.assertEqual(self.calls("check"), [["--no-fields", str(rendered)]])
        self.assertEqual(
            (self.repo / "dist" / "Guide.docx").read_bytes(),
            (self.root / "rendered.docx").read_bytes(),
        )
        self.assertEqual(self.out(), ["Guide.docx"])

    def test_leaves_the_previous_document_where_a_step_fails(self):
        for step in ("pandoc", "finish", "check", "media"):
            with self.subTest(step):
                self.stub_pandoc(status=3 if step == "pandoc" else 0)
                self.stub_tools(
                    finish=4 if step == "finish" else 0,
                    check=1 if step == "check" else 0,
                )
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

    def test_refuses_each_git_lfs_pointer_pandoc_embedded(self):
        """Wherever pandoc found it, as only the rendered DOCX shows."""
        self.render(
            {
                "word/document.xml": "<w:document/>",
                "word/media/rId20.png": PNG,
                "word/media/rId21.png": LFS,
                "word/media/rId22.png": LFS,
                "word/a.png": LFS,
            }
        )
        result = self.docx()
        message = "".join(
            f"docx-render: docs/Guide.md: word/media/{entry}.png is a git-lfs pointer, "
            "not the image; run git lfs pull in the repository that owns it\n"
            for entry in ("rId21", "rId22")
        )
        self.assertEqual((result.returncode, result.stderr), (1, message))
        self.assertEqual(self.calls("finish"), [])
        self.assertFalse((self.repo / "dist").exists())

    def test_shows_a_pointer_named_with_control_characters_escaped(self):
        self.render(
            {
                "word/document.xml": "<w:document/>",
                "word/media/\x1b]52;c;eA==\x07\x9b\u202e.png": LFS,
            }
        )
        result = self.docx()
        message = (
            "docx-render: docs/Guide.md: "
            "word/media/\\x1b]52;c;eA==\\x07\\x9b\\u202e.png is a git-lfs pointer, "
            "not the image; run git lfs pull in the repository that owns it\n"
        )
        self.assertEqual((result.returncode, result.stderr), (1, message))

    def test_accepts_a_real_file(self):
        cases = {
            "png": PNG,
            "empty": b"",
            "shorter than a pointer": b"version https://git-lfs",
        }
        for case, content in cases.items():
            with self.subTest(case):
                shutil.rmtree(self.repo / "dist", ignore_errors=True)
                self.render(
                    {"word/document.xml": "<w:document/>", "word/media/a.png": content}
                )
                result = self.docx()
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stderr, self.wrote("Guide") + self.built(1))


class TestLinks(Case):
    """Links to other Markdown documents, which become their text."""

    def setUp(self):
        super().setUp()
        self.document("docs", title="Guide")
        self.write("repo/a b.md", "# Other\n")

    def links(self, *targets):
        """Have the stand-in pandoc read a paragraph linking each of `targets`."""
        self.read(
            {
                "t": "Para",
                "c": [
                    {"t": "Link", "c": [["", [], []], [WORD], [target, ""]]}
                    for target in targets
                ],
            }
        )

    def test_writes_a_link_to_a_document_that_exists_as_text(self):
        self.links("../a%20b.md#part", "/x/Other.md")
        result = self.docx()
        notes = "".join(
            f"docx-render: docs/Guide.md: a link to {target}, another document, "
            "written as text\n"
            for target in ("../a%20b.md#part", "/x/Other.md")
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, notes + self.wrote("Guide") + self.built(1))

    def test_refuses_a_link_to_a_document_that_does_not_exist(self):
        """Its path taken from its own folder, not the repository's."""
        self.links("../a%20b.md", "a%20b.md", "../Other.md#part")
        result = self.docx()
        message = "".join(
            f"docx-render: docs/Guide.md: a link to {target}, which does not exist\n"
            for target in ("a%20b.md", "../Other.md#part")
        )
        self.assertEqual((result.returncode, result.stderr), (1, message))
        self.assertEqual(self.calls("pandoc"), [])


class TestSidecar(Case):
    """The sidecar's fields, and the file name they dictate."""

    def test_refuses_one_that_is_not_a_mapping_naming_it(self):
        self.document("docs", title="Guide")
        self.write("repo/docs/Guide.yml", "- title\n- lang\n")
        result = self.docx()
        self.assertEqual(
            (result.returncode, result.stderr),
            (1, "docx-render: docs/Guide.yml: not a YAML mapping\n"),
        )
        self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_a_field_that_is_missing_or_not_text(self):
        for key, value, complaint in [
            ("title", None, "no title"),
            ("lang", "~", "no lang"),
            ("category", "[a]", "category: a list, not text"),
            ("subtitle", "{a: b}", "subtitle: a mapping, not text"),
            ("opening", "page", "opening: page, not one of cover, letterhead, none"),
        ]:
            with self.subTest(key=key):
                fields = {"title": "Guide", "lang": "en", key: value}
                src = self.document("docs", name="Guide", **fields)
                result = self.docx()
                meta = pathlib.PurePath(src).with_suffix(".yml")
                self.assertEqual(
                    (result.returncode, result.stderr),
                    (1, f"docx-render: {meta}: {complaint}\n"),
                )
                self.assertEqual(self.calls("pandoc"), [])

    def test_takes_an_alias_as_the_node_its_anchor_names(self):
        self.document("docs", title="Guide")
        self.write(
            "repo/docs/Guide.yml",
            "title: &x Guide\nsubtitle: *x\nlang: en\n",
        )
        result = self.docx()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.defaults(),
            {
                "title": "Guide",
                "subject": "Guide",
                "lang": "en",
                "Version": "1.2",
            },
        )
        [call] = self.calls("finish")
        self.assertIn("--subtitle=Guide", call)

    def test_refuses_a_key_it_does_not_know(self):
        src = self.document("docs", title="Guide", subtilte="Notes")
        result = self.docx()
        meta = pathlib.PurePath(src).with_suffix(".yml")
        self.assertEqual(
            (result.returncode, result.stderr),
            (1, f"docx-render: {meta}: subtilte: no such key\n"),
        )
        self.assertEqual(self.calls("pandoc"), [])

    def test_shows_a_key_with_control_characters_escaped(self):
        src = self.document("docs", title="Guide")
        meta = pathlib.PurePath(src).with_suffix(".yml")
        self.write(f"repo/{meta}", 'title: Guide\nlang: en\n"\\e]52;c;eA==\\a": x\n')
        result = self.docx()
        self.assertEqual(
            (result.returncode, result.stderr),
            (1, f"docx-render: {meta}: \\x1b]52;c;eA==\\x07: no such key\n"),
        )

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

    def test_names_a_document_with_no_category_after_its_title(self):
        self.document("docs", title="User Guide")
        result = self.docx()
        self.assertEqual(
            (result.returncode, result.stderr),
            (0, self.wrote("User-Guide") + self.built(1)),
        )

    def test_names_a_document_after_category_and_title_hyphenated(self):
        self.document("docs", category="Example Engine", title="User Manual")
        result = self.docx()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            result.stderr, self.wrote("Example-Engine-User-Manual") + self.built(1)
        )

    def test_names_a_document_less_each_backslash_escaping_a_mark(self):
        """Whatever smart, one before anything else staying."""
        name = r"Pages-1--2-'A'-...-a\-b-\x"
        for smart in ("true", "false"):
            with self.subTest(smart=smart):
                self.document(
                    "docs",
                    title=r"Pages 1\--2 \'A\' \... a\-b \x",
                    name=name,
                    smart=smart,
                )
                result = self.docx()
                self.assertEqual(
                    (result.returncode, result.stderr),
                    (0, self.wrote(name) + self.built(1)),
                )

    def test_refuses_a_name_keeping_a_backslash_escaping_a_mark(self):
        src = self.document("docs", title=r"Pages 1\--2", name=r"Pages-1\--2")
        result = self.docx()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr,
            f"docx-render: name mismatch: {src} declares 'Pages 1\\--2', so it must "
            "be named Pages-1--2.md\n",
        )

    def test_finds_a_translation_s_source_named_less_escaping_backslashes(self):
        self.document("docs", title=r"Pages 1\--2", name="Pages-1--2")
        self.document("docs", title="Stránky", lang="cs-CZ", name="Pages-1--2/cs-CZ")
        result = self.docx()
        self.assertEqual(
            (result.returncode, result.stderr),
            (
                0,
                self.wrote("Pages-1--2")
                + self.wrote("Pages-1--2.cs-CZ")
                + self.built(2),
            ),
        )

    def test_renders_a_translation_in_its_source_folder_after_each_source(self):
        self.document("docs", title="Guide")
        self.document("docs", title="Průvodce", lang="cs-CZ", name="Guide/cs-CZ")
        self.document("docs", title="Handbook")
        result = self.docx()
        self.assertEqual(
            (result.returncode, result.stderr),
            (
                0,
                self.wrote("Guide")
                + self.wrote("Guide.cs-CZ")
                + self.wrote("Handbook")
                + self.built(3),
            ),
        )
        self.assertEqual(
            self.out(), ["Guide.cs-CZ.docx", "Guide.docx", "Handbook.docx"]
        )

    def test_runs_pandoc_in_a_translation_s_own_folder(self):
        """From which alone its images are found, as GitHub finds them."""
        self.document("docs", title="Guide")
        self.document("docs", title="Průvodce", lang="cs-CZ", name="Guide/cs-CZ")
        result = self.docx("Guide/cs-CZ")
        self.assertEqual(
            (result.returncode, result.stderr), (0, self.wrote("Guide.cs-CZ"))
        )
        self.assertEqual(self.folder(), "docs/Guide")

    def test_runs_pandoc_in_a_folder_whose_name_holds_a_colon(self):
        """As pandoc would split a resource path naming it."""
        self.document("docs", title="'Setup: Basics'", name="Setup:-Basics")
        self.document("docs", title="Nastavení", lang="cs", name="Setup:-Basics/cs")
        result = self.docx("Setup:-Basics/cs")
        self.assertEqual(
            (result.returncode, result.stderr), (0, self.wrote("Setup:-Basics.cs"))
        )
        self.assertEqual(self.folder(), "docs/Setup:-Basics")

    def test_refuses_a_name_other_than_a_document_s_or_a_translation_s(self):
        for name in (
            "Guide/cs/sk",
            "./Guide",
            "../Guide",
            "Guide/..",
            "Guide//cs",
            "/Guide",
        ):
            with self.subTest(name):
                self.assertEqual(
                    self.assert_usage(self.docx(name)),
                    f"argument NAME: {name}: not a document's name, as Guide, or a "
                    "translation's, as Guide/cs-CZ",
                )

    def test_refuses_a_translation_into_its_source_s_language(self):
        """Whatever its case."""
        for source_lang in ("cs", "CS"):
            with self.subTest(source_lang=source_lang):
                shutil.rmtree(self.repo / "docs", ignore_errors=True)
                self.document("docs", title="Guide", lang=source_lang)
                src = self.document(
                    "docs", title="Průvodce", lang="cs", name="Guide/cs"
                )
                result = self.docx()
                self.assertEqual(
                    (result.returncode, result.stderr),
                    (
                        1,
                        self.wrote("Guide")
                        + (
                            f"docx-render: {src}: a translation into cs, the "
                            "language of docs/Guide.md\n"
                        ),
                    ),
                )

    def test_refuses_a_translation_in_a_folder_that_is_no_document_s(self):
        self.document("docs", title="Guide")
        self.document("docs", title="Průvodce", lang="cs", name="Other/cs")
        result = self.docx()
        self.assertEqual(
            (result.returncode, result.stderr),
            (
                1,
                (
                    "docx-render: docs/Other/cs.md: a translation in docs/Other/, "
                    "which is no document's folder\n"
                ),
            ),
        )
        self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_a_translation_selected_alone_with_no_source(self):
        self.document("docs", title="Průvodce", lang="cs", name="Other/cs")
        result = self.docx("Other/cs")
        self.assertEqual(
            (result.returncode, result.stderr),
            (
                1,
                (
                    "docx-render: docs/Other/cs.md: a translation in docs/Other/, "
                    "which is no document's folder\n"
                ),
            ),
        )

    def test_refuses_a_translation_not_named_after_its_lang(self):
        self.document("docs", title="Guide")
        self.document("docs", title="Průvodce", lang="cs-CZ", name="Guide/cs")
        result = self.docx("Guide/cs")
        self.assertEqual(
            (result.returncode, result.stderr),
            (
                1,
                (
                    "docx-render: name mismatch: docs/Guide/cs.md declares lang "
                    "cs-CZ, so it must be named Guide/cs-CZ.md\n"
                ),
            ),
        )

    def test_refuses_a_base_and_a_translation_rendering_to_one_name(self):
        self.document("docs", title="Guide")
        self.document("docs", title="Průvodce", lang="cs-CZ", name="Guide/cs-CZ")
        self.document("docs", title="Guide.cs-CZ")
        result = self.docx()
        self.assertEqual(
            (result.returncode, result.stderr),
            (
                1,
                self.wrote("Guide.cs-CZ")
                + self.wrote("Guide")
                + (
                    "docx-render: name collision: docs/Guide/cs-CZ.md builds "
                    "Guide.cs-CZ.docx and docs/Guide.cs-CZ.md builds "
                    "Guide.cs-CZ.docx\n"
                ),
            ),
        )

    def test_names_a_translation_only_after_a_well_formed_language_tag(self):
        """By RFC 5646's grammar, whatever its case, and in ASCII alone."""
        for lang, formed in {
            "en": True,
            "eng": True,
            "zh-min-nan": True,
            "sr-Latn-RS": True,
            "es-419": True,
            "DE-ch-1996": True,
            "en-a-bb-x-y": True,
            "x-private": True,
            "i-klingon": True,
            "en-GB-oed": True,
            "sgn-BE-FR": True,
            "Abcdefgh": True,
            "Abcdefghi": False,
            "10": False,
            "e": False,
            "en-": False,
            "\u212aa": False,
        }.items():
            with self.subTest(lang):
                shutil.rmtree(self.repo / "docs", ignore_errors=True)
                self.document("docs", title="Guide", lang="fr")
                self.document("docs", title="Guide", lang=lang, name=f"Guide/{lang}")
                result = self.docx(f"Guide/{lang}")
                self.assertEqual(
                    (result.returncode, result.stderr),
                    (
                        (0, self.wrote(f"Guide.{lang}"))
                        if formed
                        else (
                            1,
                            (
                                f"docx-render: docs/Guide/{lang}.yml: lang: {lang}, "
                                "not a well-formed language tag, which a "
                                "translation is named after\n"
                            ),
                        )
                    ),
                )


class TestTemplates(Case):
    """Each --template, and the sidecar's template, which picks one by name."""

    def test_renders_each_document_against_the_template_it_names(self):
        self.document("docs", title="Guide", template="House")
        self.document("docs", title="Letter", template="Template")
        result = self.docx(templates=("Template.dotx", "lib/house/dist/House.dotx"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            [call[3] for call in self.calls("pandoc")],
            [
                f"--reference-doc={self.repo.resolve()}/lib/house/dist/House.dotx",
                f"--reference-doc={self.repo.resolve()}/Template.dotx",
            ],
        )
        self.assertEqual(
            [call[1] for call in self.calls("finish")],
            ["--template=lib/house/dist/House.dotx", "--template=Template.dotx"],
        )

    def test_refuses_a_document_naming_none_where_several_are_given(self):
        self.document("docs", title="Guide")
        result = self.docx(templates=("Template.dotx", "House.dotx"))
        self.assertEqual(
            (result.returncode, result.stderr),
            (
                1,
                (
                    "docx-render: docs/Guide.yml: no template, which must be one of "
                    "House, Template\n"
                ),
            ),
        )
        self.assertEqual(self.calls("read"), [])

    def test_refuses_a_document_naming_one_not_given(self):
        self.document("docs", title="Guide", template="Letter")
        result = self.docx()
        self.assertEqual(
            (result.returncode, result.stderr),
            (1, "docx-render: docs/Guide.yml: template: Letter, not one of Template\n"),
        )
        self.assertEqual(self.calls("read"), [])

    def test_refuses_a_document_where_none_is_given(self):
        self.document("docs", title="Guide")
        result = self.docx(templates=())
        self.assertEqual(
            (result.returncode, result.stderr),
            (1, "docx-render: docs/Guide.yml: no template to render against\n"),
        )

    def test_refuses_two_of_one_name(self):
        self.document("docs", title="Guide", template="House")
        result = self.docx(templates=("House.dotx", "lib/house/dist/House.dotx"))
        self.assertEqual(
            (result.returncode, result.stderr),
            (
                1,
                (
                    "docx-render: two templates named House: House.dotx "
                    "lib/house/dist/House.dotx\n"
                ),
            ),
        )
        self.assertEqual(self.calls("read"), [])

    def test_refuses_an_empty_one(self):
        self.assert_usage(self.docx(templates=("",)))


class TestDefaults(Case):
    """The options a document's sidecar key of the same name overrides."""

    def test_takes_each_option_where_its_key_is_absent_or_null(self):
        self.document("docs", title="Guide", opening="~")
        result = self.docx(
            "--author",
            "A",
            "--opening",
            "letterhead",
            "--no-contents",
            "--list-styles",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.finish_call()[7:],
            ["--opening=letterhead", "--no-contents", "--author=A", "--list-styles"],
        )

    def test_takes_the_version_label_from_its_option(self):
        self.document("docs", title="Guide")
        result = self.docx("--version-label", "Verze")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.finish_call()[-1], "--version-label=Verze")

    def test_takes_the_version_label_from_its_key_over_its_option(self):
        self.document("docs", title="Guide", **{"version-label": "Version"})
        result = self.docx("--version-label", "Verze")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.finish_call()[-1], "--version-label=Version")

    def test_takes_the_date_format_from_its_option(self):
        self.document("docs", title="Guide")
        result = self.docx("--date-format", "d MMM y")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.finish_call()[-1], "--date-format=d MMM y")

    def test_takes_the_date_format_from_its_key_over_its_option(self):
        self.document("docs", title="Guide", **{"date-format": "d. M. y"})
        result = self.docx("--date-format", "d MMM y")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.finish_call()[-1], "--date-format=d. M. y")

    def test_leaves_the_label_and_date_format_to_the_finisher_where_not_given(self):
        self.document("docs", title="Guide")
        self.assertEqual(self.docx().returncode, 0)
        self.assertEqual(
            [
                a
                for a in self.finish_call()
                if a.startswith(("--version-label", "--date-format"))
            ],
            [],
        )

    def test_takes_each_key_over_its_option(self):
        self.document(
            "docs",
            title="Guide",
            author="B",
            opening="none",
            contents="true",
            **{"number-headings": "false", "list-styles": "true"},
        )
        result = self.docx(
            "--author",
            "A",
            "--opening",
            "letterhead",
            "--no-contents",
            "--number-headings",
            "--header-title",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.finish_call()[7:],
            ["--opening=none", "--author=B", "--header-title", "--list-styles"],
        )

    def test_takes_character_styles_from_the_sidecar(self):
        self.read({"t": "Para", "c": [{"t": "Strong", "c": [WORD]}]})
        self.write(
            "repo/Template.dotx",
            styles(
                ("character", "Strong", "Strong"),
                ("character", "Emphasis", "Emphasis"),
            ),
        )
        self.document("docs", title="Guide", **{"character-styles": "true"})
        self.assertEqual(self.docx().returncode, 0)
        attr = ["", [], [["custom-style", "Strong"]]]
        self.assertEqual(
            self.handed(), [{"t": "Para", "c": [{"t": "Span", "c": [attr, [WORD]]}]}]
        )

    def test_reads_no_template_for_character_styles_the_sidecar_turns_off(self):
        """The template here is empty, which the style check could not read."""
        self.read({"t": "Para", "c": [{"t": "Strong", "c": [WORD]}]})
        self.document("docs", title="Guide", **{"character-styles": "false"})
        self.assertEqual(self.docx("--character-styles").returncode, 0)
        self.assertEqual(
            self.handed(), [{"t": "Para", "c": [{"t": "Strong", "c": [WORD]}]}]
        )

    def test_refuses_a_switch_neither_true_nor_false(self):
        for key in ("contents", "number-headings"):
            with self.subTest(key):
                self.document("docs", title="Guide", **{key: "yes"})
                result = self.docx()
                self.assertEqual(
                    (result.returncode, result.stderr),
                    (
                        1,
                        (
                            f"docx-render: docs/Guide.yml: {key}: yes, not one of "
                            "true, false\n"
                        ),
                    ),
                )
                self.assertEqual(self.calls("read"), [])

    def test_refuses_an_opening_option_it_does_not_know(self):
        self.document("docs", title="Guide")
        self.assert_usage(self.docx("--opening", "page"))


class TestCharacterStyles(Case):
    """--character-styles, which renders bold and italic in the template's styles."""

    def setUp(self):
        super().setUp()
        self.document("docs", title="Guide")
        self.read({"t": "Para", "c": [{"t": "Strong", "c": [WORD]}]})

    def test_styles_bold_where_the_template_holds_both_styles(self):
        self.write(
            "repo/Template.dotx",
            styles(
                ("paragraph", "Normal", "Normal"),
                ("character", "Strong", "Strong"),
                ("character", "Emphasis", "Emphasis"),
            ),
        )
        self.assertEqual(self.docx("--character-styles").returncode, 0)
        attr = ["", [], [["custom-style", "Strong"]]]
        self.assertEqual(
            self.handed(), [{"t": "Para", "c": [{"t": "Span", "c": [attr, [WORD]]}]}]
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

    def test_leaves_bold_direct_unasked(self):
        self.assertEqual(self.docx().returncode, 0)
        self.assertEqual(
            self.handed(), [{"t": "Para", "c": [{"t": "Strong", "c": [WORD]}]}]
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
            "Emphasis absent": ("Emphasis", [strong]),
        }.items():
            with self.subTest(case):
                self.write("repo/Template.dotx", styles(*held))
                result = self.docx("--character-styles")
                message = (
                    "docx-render: docs/Guide.yml: character-styles: Template.dotx "
                    f"holds no character style named {missing}\n"
                )
                self.assertEqual((result.returncode, result.stderr), (1, message))
                self.assertEqual(self.calls("read"), [])

    def test_runs_the_finisher_beside_it_through_a_link(self):
        link = self.root / "elsewhere" / "docx-render"
        link.parent.mkdir()
        link.symlink_to(SCRIPT)
        self.script = link
        result = self.docx()
        self.assertEqual(
            (result.returncode, result.stderr), (0, self.wrote("Guide") + self.built(1))
        )
        self.assertEqual(len(self.calls("finish")), 1)


class TestTypography(Case):
    """--no-smart and --nbsp-digit-groups, each overridden by its sidecar key."""

    def setUp(self):
        super().setUp()
        self.read(GROUPS)

    def read_from(self):
        """The --from of each read of the document."""
        return [call[1] for call in self.calls("read")]

    def test_reads_smart_gfm_unless_turned_off(self):
        for case, (args, key) in {
            "unasked": ([], None),
            "option": (["--smart"], None),
            "key over the option": (["--no-smart"], "true"),
        }.items():
            with self.subTest(case):
                self.document("docs", title="Guide", smart=key)
                shutil.rmtree(self.record)
                self.record.mkdir()
                result = self.docx(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.read_from(), ["--from=gfm", "--from=gfm+smart"])

    def test_reads_plain_gfm_from_its_option_or_key(self):
        for case, (args, key) in {
            "option": (["--no-smart"], None),
            "key": ([], "false"),
        }.items():
            with self.subTest(case):
                self.document("docs", title="Guide", smart=key)
                shutil.rmtree(self.record)
                self.record.mkdir()
                result = self.docx(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.read_from(), ["--from=gfm"])

    def test_leaves_the_space_between_digit_groups_unasked(self):
        self.document("docs", title="Guide")
        self.assertEqual(self.docx().returncode, 0)
        self.assertEqual(self.handed(), [GROUPS])

    def test_makes_it_a_no_break_space_from_its_option_or_key(self):
        joined = [{"t": "Para", "c": [{"t": "Str", "c": "260\u00a0000"}]}]
        for case, (args, key) in {
            "option": (["--nbsp-digit-groups"], None),
            "key": ([], "true"),
        }.items():
            with self.subTest(case):
                self.document("docs", title="Guide", **{"nbsp-digit-groups": key})
                shutil.rmtree(self.record)
                self.record.mkdir()
                result = self.docx(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.handed(), joined)

    def test_leaves_it_where_its_key_turns_the_option_off(self):
        self.document("docs", title="Guide", **{"nbsp-digit-groups": "false"})
        self.assertEqual(self.docx("--nbsp-digit-groups").returncode, 0)
        self.assertEqual(self.handed(), [GROUPS])

    def test_makes_a_mark_after_a_digit_a_prime_unless_smart_is_off(self):
        for case, (args, expected) in {
            "smart": ([], "5\u203210\u2033"),
            "off": (["--no-smart"], "5\u201910\u201c"),
        }.items():
            with self.subTest(case):
                self.read({"t": "Para", "c": [{"t": "Str", "c": "5\u201910\u201c"}]})
                self.document("docs", title="Guide")
                shutil.rmtree(self.record)
                self.record.mkdir()
                result = self.docx(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    self.handed(), [{"t": "Para", "c": [{"t": "Str", "c": expected}]}]
                )

    def test_converts_the_text_the_document_shows_as_its_body(self):
        """Each line alone, any other Markdown character as written.

        The name is checked against the text as typed.
        """
        name = "2018--2020-Guide..."
        self.document("docs", name=name)
        self.write(
            f"repo/docs/{name}.yml",
            "category: 2018--2020\ntitle: Guide...\nlang: en\nsubtitle: |-\n"
            "  \"Plain\" it's -- 1 000  *x* \\ www.example.com\n  'so'\n"
            "  5'10\" \"6'2\" 1990's \"Mar 2018\" 12\"x10\" 5''x3''\n",
        )
        typed = (
            "\"Plain\" it's -- 1 000  *x* \\ www.example.com\n'so'\n"
            "5'10\" \"6'2\" 1990's \"Mar 2018\" 12\"x10\" 5''x3''"
        )
        smart = (
            "\u201cPlain\u201d it\u2019s \u2013 1 000 *x* \\ www.example.com\n"
            "\u2018so\u2019\n5\u203210\u2033 \u201c6\u20322\u2033 1990\u2019s "
            "\u201cMar 2018\u201d 12\u2033x10\u2033 5\u2033x3\u2033"
        )
        for case, (args, fields) in {
            "neither": (["--no-smart"], ("2018--2020", "Guide...", typed)),
            "smart": (
                [],
                ("2018\u20132020", "Guide\u2026", smart),
            ),
            "nbsp-digit-groups": (
                ["--no-smart", "--nbsp-digit-groups"],
                (
                    "2018--2020",
                    "Guide...",
                    typed.replace("1 000  ", "1\u00a0000 "),
                ),
            ),
            "both": (
                ["--nbsp-digit-groups"],
                (
                    "2018\u20132020",
                    "Guide\u2026",
                    smart.replace("1 000", "1\u00a0000"),
                ),
            ),
        }.items():
            with self.subTest(case):
                shutil.rmtree(self.record)
                self.record.mkdir()
                result = self.docx(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                category, title, subtitle = fields
                self.assertEqual(
                    self.defaults(),
                    {
                        "category": category,
                        "title": title,
                        "subject": subtitle,
                        "lang": "en",
                        "Version": "1.2",
                    },
                )
                self.assertEqual(
                    self.finish_call(name)[1:4],
                    [
                        f"--category={category}",
                        f"--title={title}",
                        f"--subtitle={subtitle}",
                    ],
                )

    def test_takes_a_backslash_escaping_a_mark_as_in_the_body_under_smart(self):
        """One before anything else stays as typed, as without smart."""
        typed = r"\-- -\- \--- \... .\.. \"a\" \'b\' a\-b \.. \* \\-- \x 5\'10\" 5\'\'"
        for case, (switches, expected) in {
            "smart": (
                {"smart": "true"},
                "-- -- -\u2013 ... ... \"a\" 'b' a\\-b \\.. \\* \\-- \\x 5'10\" 5''",
            ),
            "nbsp-digit-groups": (
                {"smart": "false", "nbsp-digit-groups": "true"},
                typed,
            ),
        }.items():
            with self.subTest(case):
                self.document("docs", subtitle=typed, **switches)
                shutil.rmtree(self.record)
                self.record.mkdir()
                result = self.docx()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.defaults()["subject"], expected)


class TestCustomStyle(Case):
    """A span in a character style of its own, which the template must name."""

    def styled(self, *inlines):
        """Have the stand-in pandoc read `inlines` between custom-style span tags."""
        self.read(
            {
                "t": "Para",
                "c": [
                    {
                        "t": "RawInline",
                        "c": ["html", '<span custom-style="Plain Link">'],
                    },
                    *inlines,
                    {"t": "RawInline", "c": ["html", "</span>"]},
                ],
            }
        )

    def setUp(self):
        super().setUp()
        self.document("docs", title="Guide")

    def test_hands_pandoc_a_span_in_a_style_the_template_names(self):
        self.styled(WORD)
        self.write(
            "repo/Template.dotx", styles(("character", "PlainLink", "Plain Link"))
        )
        self.assertEqual(self.docx().returncode, 0)
        attr = ["", [], [["custom-style", "Plain Link"]]]
        self.assertEqual(
            self.handed(), [{"t": "Para", "c": [{"t": "Span", "c": [attr, [WORD]]}]}]
        )

    def test_finds_the_style_whatever_the_case_of_its_name(self):
        self.styled(WORD)
        self.write(
            "repo/Template.dotx", styles(("character", "PlainLink", "plain link"))
        )
        self.assertEqual(self.docx().returncode, 0)

    def test_refuses_a_style_the_template_lacks_before_writing(self):
        self.styled(WORD)
        for held in ([], [("paragraph", "PlainLink", "Plain Link")]):
            with self.subTest(held=held):
                self.write("repo/Template.dotx", styles(*held))
                result = self.docx()
                message = (
                    "docx-render: docs/Guide.md: custom-style: Template.dotx holds no "
                    "character style named Plain Link\n"
                )
                self.assertEqual((result.returncode, result.stderr), (1, message))
                self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_one_around_a_link_or_styled_span_before_writing(self):
        link = {"t": "Link", "c": [["", [], []], [WORD], ["https://example.com/", ""]]}
        span = {"t": "Span", "c": [["", [], [["custom-style", "Mark"]]], [WORD]]}
        for inline, held in ((link, "a link"), (span, "another styled span")):
            with self.subTest(held=held):
                self.styled(inline)
                result = self.docx()
                message = (
                    "docx-render: docs/Guide.md: a span styled Plain Link around "
                    f"{held}, whose own style pandoc gives the text instead\n"
                )
                self.assertEqual((result.returncode, result.stderr), (1, message))
                self.assertEqual(self.calls("pandoc"), [])


class TestParagraphStyle(Case):
    """A div in a paragraph style of its own, which the template must name."""

    def tags(self):
        """The opening and closing custom-style div tags, as pandoc reads them."""
        return (
            {"t": "RawBlock", "c": ["html", '<div custom-style="Block Text">\n']},
            {"t": "RawBlock", "c": ["html", "</div>\n"]},
        )

    def styled(self, *blocks):
        """Have the stand-in pandoc read `blocks` between custom-style div tags."""
        opening, closing = self.tags()
        self.read(opening, *blocks, closing)

    def setUp(self):
        super().setUp()
        self.document("docs", title="Guide")

    def test_hands_pandoc_a_div_in_a_style_the_template_names(self):
        para = {"t": "Para", "c": [WORD]}
        self.styled(para)
        self.write(
            "repo/Template.dotx", styles(("paragraph", "BlockText", "Block Text"))
        )
        self.assertEqual(self.docx().returncode, 0)
        attr = ["", [], [["custom-style", "Block Text"]]]
        self.assertEqual(self.handed(), [{"t": "Div", "c": [attr, [para]]}])

    def test_finds_the_style_whatever_the_case_of_its_name(self):
        self.styled({"t": "Para", "c": [WORD]})
        self.write(
            "repo/Template.dotx", styles(("paragraph", "BlockText", "block text"))
        )
        self.assertEqual(self.docx().returncode, 0)

    def test_refuses_a_style_the_template_lacks_before_writing(self):
        self.styled({"t": "Para", "c": [WORD]})
        for held in ([], [("character", "BlockText", "Block Text")]):
            with self.subTest(held=held):
                self.write("repo/Template.dotx", styles(*held))
                result = self.docx()
                message = (
                    "docx-render: docs/Guide.md: custom-style: Template.dotx holds no "
                    "paragraph style named Block Text\n"
                )
                self.assertEqual((result.returncode, result.stderr), (1, message))
                self.assertEqual(self.calls("pandoc"), [])

    def test_refuses_one_inside_or_holding_another_element_before_writing(self):
        heading = {"t": "Header", "c": [1, ["", [], []], [WORD]]}
        opening, closing = self.tags()
        self.read({"t": "BlockQuote", "c": [opening, heading, closing]})
        result = self.docx()
        prefix = "docx-render: docs/Guide.md: a div styled Block Text"
        rule = "but a styled div may hold only paragraphs, outside any other element"
        message = (
            f"{prefix} inside a block quote, {rule}\n"
            f"{prefix} holding a heading, {rule}\n"
        )
        self.assertEqual((result.returncode, result.stderr), (1, message))
        self.assertEqual(self.calls("pandoc"), [])


class TestRaw(Case):
    """Raw markup, which the DOCX writer would drop without a warning."""

    def test_refuses_each_element_the_writer_drops_before_writing(self):
        self.document("docs", title="Guide")
        self.read(
            {"t": "RawBlock", "c": ["html", "<p>hlavní</p>\n"]},
            {"t": "RawBlock", "c": ["html", "<!-- a note -->\n"]},
            {"t": "Para", "c": [{"t": "RawInline", "c": ["html", "<sup>"]}]},
        )
        result = self.docx()
        prefix = "docx-render: docs/Guide.md: raw html, which the DOCX writer drops: "
        self.assertEqual(
            (result.returncode, result.stderr),
            (1, f'{prefix}"<p>hlavní</p>\\n"\n{prefix}"<sup>"\n'),
        )
        self.assertEqual(self.calls("pandoc"), [])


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
        self.assertEqual(
            self.calls("read"),
            [
                ["--fail-if-warnings", f"--from={reader}", "--to=json", src]
                for reader in ("gfm", "gfm+smart")
            ],
        )
        [call] = self.calls("pandoc")
        defaults = call[5]
        self.assertTrue(defaults.startswith("--defaults="), call)
        self.assertTrue(defaults.endswith("/defaults.yaml"), call)
        rendered = call[-1]
        self.assertTrue(rendered.endswith("/Example-Engine-User-Manual.docx"), call)
        self.assertEqual(
            call[:5] + call[6:-1],
            [
                "--fail-if-warnings",
                "--from=json",
                "--to=docx",
                f"--reference-doc={self.repo.resolve()}/Template.dotx",
                "--resource-path=.",
                "--toc",
                "--toc-depth=2",
                "-o",
            ],
        )
        self.assertEqual(
            self.defaults(),
            {
                "category": "Example Engine",
                "title": "User Manual",
                "subject": "How to run it",
                "lang": "en-GB",
                "Version": "1.2",
            },
        )

    def test_leaves_category_and_subject_out_of_the_metadata_when_absent(self):
        self.document("docs", title="Guide", lang="fr")
        self.assertEqual(self.docx().returncode, 0)
        self.assertEqual(
            self.defaults(),
            {"title": "Guide", "lang": "fr", "Version": "1.2"},
        )

    def test_keeps_a_quote_a_backslash_and_an_emoji_in_the_metadata(self):
        """Neither ends its value early nor is read as an escape.

        The emoji is written as itself, since pandoc's YAML reader refuses JSON's escape
        for a character beyond the BMP.
        """
        source = self.document("docs", title="Guide", name='A-"B"-\\-C')
        self.write(
            f"repo/{pathlib.PurePath(source).with_suffix('.yml')}",
            "title: 'A \"B\" \\ C'\nsubtitle: 'say \"hi\" 🚀'\nlang: en\n",
        )
        self.assertEqual(self.docx("--no-smart", version='1.10"\\').returncode, 0)
        self.assertEqual(
            self.defaults(),
            {
                "title": 'A "B" \\ C',
                "subject": 'say "hi" 🚀',
                "lang": "en",
                "Version": '1.10"\\',
            },
        )
        defaults = self.record / "pandoc.0.defaults"
        self.assertIn("🚀", defaults.read_text(encoding="utf-8"))

    def test_removes_its_build_directory(self):
        self.document("docs")
        self.assertEqual(self.docx().returncode, 0)
        [call] = self.calls("pandoc")
        defaults = pathlib.Path(call[5].removeprefix("--defaults="))
        self.assertFalse(defaults.parent.exists())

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
                "--lang=en",
                "--version=1.2",
                "--date=2026-09-04",
                "--opening=cover",
            ],
        )

    def test_hands_the_finisher_an_unstamped_draft_and_the_absent_fields(self):
        """An empty version and date, which the environment cannot fill.

        pandoc is given no SOURCE_DATE_EPOCH, so dates the draft by the clock.
        """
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
                "--lang=en",
                "--version=",
                "--date=",
                "--opening=cover",
            ],
        )
        self.assertEqual(self.defaults()["Version"], "")
        epoch = self.record / "pandoc.0.epoch"
        self.assertEqual(epoch.read_text(encoding="utf-8"), "")

    def test_hands_the_finisher_a_value_starting_with_a_hyphen_as_a_value(self):
        self.document("docs", title="Guide", subtitle="-beta")
        self.assertEqual(self.docx(version="-rc1").returncode, 0)
        call = self.finish_call()
        self.assertIn("--subtitle=-beta", call)
        self.assertIn("--version=-rc1", call)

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
                    {
                        "category": name,
                        "title": name,
                        "subject": name,
                        "lang": "en",
                        "Version": "1.2",
                    },
                )
                self.assertEqual(
                    self.finish_call(f"{name}-{name}")[1:4],
                    [f"--category={name}", f"--title={name}", f"--subtitle={name}"],
                )

    def test_hands_the_finisher_the_author_and_pandoc_none(self):
        """The finisher alone sets the Author property."""
        self.document("docs", title="Guide")
        result = self.docx("--author", "-Example Author", "--header-title")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.finish_call()[-2:], ["--author=-Example Author", "--header-title"]
        )
        self.assertNotIn("Example", json.dumps(self.defaults()))
        self.assertNotIn("author", self.defaults())

    def test_hands_the_finisher_its_flags(self):
        self.document("docs", title="Guide")
        flags = [
            "--number-headings",
            "--new-page-chapters",
            "--header-title",
            "--list-styles",
        ]
        self.assertEqual(self.docx(*reversed(flags)).returncode, 0)
        self.assertEqual(self.finish_call()[-4:], flags)

    def test_hands_on_the_opening_and_contents_leaving_chapters_to_a_cover(self):
        self.document("docs", opening="letterhead", contents="false")
        result = self.docx("--new-page-chapters", "--number-headings")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.finish_call()[7:],
            ["--opening=letterhead", "--no-contents", "--number-headings"],
        )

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
        self.stub_tools(finish=4)
        result = self.docx()
        self.assertEqual(result.returncode, 4)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(self.calls("pandoc")), 1)
        self.assertFalse((self.repo / "dist").exists())
