"""bin/build-docx, run as another repository runs it, and the render end to end.

It runs from the root of a fabricated repository whose lib/design-tools links to this
one, whose bin/build-docx links to the runner through it, and whose bin/settings names
docx_args, as a repository taking this one has them.
"""

import io
import os
import re
import subprocess
import tarfile
import xml.etree.ElementTree as ET
import zipfile

import consumer
import docx_fixture
from child import WAIT_S

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
DC = "{http://purl.org/dc/elements/1.1/}"
DCTERMS = "{http://purl.org/dc/terms/}"

VERSION = ("--version", "1.2", "--date", "2026-09-04")
USAGE = (
    b"Usage: build-docx --version VERSION --date DATE [NAME] > TAR\n"
    b"       build-docx --extract DIR < TAR\n"
)

# The character styles --character-styles needs, which pandoc's reference document
# lacks.
CHARACTER_STYLES = (
    '<w:style w:type="character" w:styleId="Strong"><w:name w:val="Strong"/>'
    "<w:rPr><w:b/></w:rPr></w:style>"
    '<w:style w:type="character" w:styleId="Emphasis"><w:name w:val="Emphasis"/>'
    "<w:rPr><w:i/></w:rPr></w:style>"
)

# A style's base or next style named by its display name rather than its id, as in
# the FootnoteBlockText of the reference document older pandoc releases carry, such
# as Debian 13's 3.1.11.1 (packages.debian.org, read 2026-12-02).
LINK = re.compile(r'(<w:(?:basedOn|next) w:val=")([^"]+)(")')
STYLE = re.compile(r'w:styleId="([^"]+)"[^>]*>\s*<w:name w:val="([^"]+)"')


def by_id(styles):
    """Return `styles` with each style its base or next style by id, as Word writes.

    tools/ooxml-check refuses a style linked to another by display name, which the
    reference document of older pandoc releases holds, so a template copying its
    styles is repaired as Word would save it; with a pandoc whose reference document
    links each by id, there is nothing to repair.
    """
    ids = {name: style_id for style_id, name in STYLE.findall(styles)}
    known = set(ids.values())

    # Any other value, such as a built-in style's id the document leaves out, is
    # left for tools/ooxml-check to judge.
    def repair(match):
        value = match[2]
        return (
            match[1]
            + (ids.get(value, value) if value not in known else value)
            + match[3]
        )

    return LINK.sub(repair, styles)


DOCUMENT = """\
# Introduction

A paragraph, **bold** and *italic*, ***both***, **`code`** and
[**linked**](https://example.com).

## Scope

![A diagram](Example-Guide/diagram.png)

# Usage

Another paragraph.

```python
def answer():
    return 42  # the answer
```

- bullet
  - nested bullet

1. first
   1. nested number
2. second

Between the lists.

1. again

Numbers in bullets.

- bullet with numbers
  1. number in a bullet
  2. second number in a bullet

Bullets in numbers.

1. number with bullets
   - bullet in a number
"""


class Repository(consumer.ConsumerTestCase):
    RUNNERS = ("build-docx",)

    def setUp(self):
        super().setUp()
        self.settings(
            "docx_args() {\n"
            "    printf '%s\\0' --template Template.dotx --root docs\n"
            "}\n"
        )

    def build(self, *args, **env):
        return subprocess.run(
            ["bin/build-docx", *args],
            cwd=self.root,
            env={**os.environ, **env},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            timeout=WAIT_S,
        )


class RunnerTest(Repository):
    def test_refuses_a_malformed_command_line(self):
        for args in (
            [*VERSION, "Guide", "Other"],
            [*VERSION, "--help"],
            [*VERSION, "--bogus"],
            [*VERSION, "--version", "1.3"],
            [*VERSION, "--date"],
            VERSION[:2],
            VERSION[2:],
            [],
        ):
            with self.subTest(args):
                result = self.build(*args)
                self.assertEqual(
                    (result.returncode, result.stdout, result.stderr),
                    (2, b"", USAGE),
                )

    def test_takes_no_missing_option_from_the_environment(self):
        # Each alone, since one given as well would be refused as a repeat.
        for missing, variable in (
            (VERSION[2:], "docx_version"),
            (VERSION[:2], "docx_date"),
        ):
            with self.subTest(variable):
                result = self.build(*missing, **{variable: "1"})
                self.assertEqual(
                    (result.returncode, result.stdout, result.stderr),
                    (2, b"", USAGE),
                )

    def test_takes_no_name_from_the_environment(self):
        self.write("Template.dotx", b"")
        (self.root / "docs").mkdir()
        result = self.build(*VERSION, docx_name="Missing")
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (1, b"", b"docx-render: no documents under: docs\n"),
        )

    def test_refuses_a_repository_naming_no_docx_args(self):
        self.settings("")
        result = self.build(*VERSION)
        self.assertEqual((result.returncode, result.stdout), (1, b""))
        self.assertIn(
            b"build-docx: docx_args failed (127)",
            result.stderr.splitlines()[-1],
        )

    def test_hands_the_name_on_and_writes_nothing_where_the_render_fails(self):
        self.write("Template.dotx", b"")
        (self.root / "docs").mkdir()
        result = self.build(*VERSION, "Missing")
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (1, b"", b"docx-render: no Missing.md in any docs root: docs\n"),
        )


def archive(members):
    """A tar holding `members`, each name mapped to its bytes, as the render writes."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(f"./{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


class ExtractTest(Repository):
    """--extract, run on the host, putting a rendered set in place of the last."""

    UNPACKED = b"build-docx: unpacked into dist\n"
    REFUSED = (
        b"build-docx: no complete set of documents on stdin; dist is left as it was\n"
    )

    def setUp(self):
        super().setUp()
        self.write("dist/Guide.docx", b"old guide")
        self.write("dist/Renamed.docx", b"old renamed")

    def extract(self, data, *args):
        return subprocess.run(
            ["bin/build-docx", *(args or ("--extract", "dist"))],
            cwd=self.root,
            input=data,
            capture_output=True,
            check=False,
            timeout=60,
        )

    def tree(self, top):
        """Each path under `top`, relative to it, mapped to a file's bytes or None."""
        return {
            str(path.relative_to(top)): (
                path.read_bytes() if path.is_file() and not path.is_symlink() else None
            )
            for path in top.rglob("*")
        }

    def assert_unpacked(self, result):
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr), (0, b"", self.UNPACKED)
        )

    def test_replaces_the_top_level_documents_with_the_new_set(self):
        result = self.extract(
            archive(
                {"Guide.docx": b"new guide", "New.docx": b"new", ".NET.docx": b"dot"}
            )
        )
        self.assert_unpacked(result)
        self.assertEqual(
            self.tree(self.root / "dist"),
            {"Guide.docx": b"new guide", "New.docx": b"new", ".NET.docx": b"dot"},
        )

    def test_replaces_the_top_level_templates_too(self):
        self.write("dist/Old.dotx", b"old template")
        result = self.extract(
            archive({"Guide.docx": b"new guide", "House.dotx": b"new template"})
        )
        self.assert_unpacked(result)
        self.assertEqual(
            self.tree(self.root / "dist"),
            {"Guide.docx": b"new guide", "House.dotx": b"new template"},
        )

    def test_leaves_every_other_file(self):
        self.write("dist/notes.txt", b"notes")
        self.write("dist/old/Guide.docx", b"kept")
        result = self.extract(archive({"Guide.docx": b"new guide"}))
        self.assert_unpacked(result)
        self.assertEqual(
            self.tree(self.root / "dist"),
            {
                "Guide.docx": b"new guide",
                "notes.txt": b"notes",
                "old": None,
                "old/Guide.docx": b"kept",
            },
        )

    def test_makes_a_missing_directory(self):
        result = self.extract(
            archive({"Guide.docx": b"new guide"}), "--extract", "out/docs"
        )
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (0, b"", b"build-docx: unpacked into out/docs\n"),
        )
        self.assertEqual(
            self.tree(self.root / "out"),
            {"docs": None, "docs/Guide.docx": b"new guide"},
        )

    def test_follows_a_directory_that_is_a_link(self):
        (self.root / "dist").rename(self.root / "real")
        (self.root / "dist").symlink_to("real")
        result = self.extract(archive({"Guide.docx": b"new guide"}))
        self.assert_unpacked(result)
        self.assertEqual(os.readlink(self.root / "dist"), "real")
        self.assertEqual(self.tree(self.root / "real"), {"Guide.docx": b"new guide"})

    def test_removes_what_a_killed_run_left_staged(self):
        self.write("dist/.build-docx.new/set/Stale.docx", b"stale")
        result = self.extract(archive({"Guide.docx": b"new guide"}))
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (
                0,
                b"",
                b"build-docx: removing dist/.build-docx.new\n" + self.UNPACKED,
            ),
        )
        self.assertEqual(self.tree(self.root / "dist"), {"Guide.docx": b"new guide"})

    def test_refuses_a_document_that_meets_a_directory_of_its_name(self):
        (self.root / "dist" / "New.docx").mkdir()
        result = self.extract(archive({"Guide.docx": b"new guide", "New.docx": b"new"}))
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (
                1,
                b"",
                b"build-docx: dist/New.docx is a directory; dist is left as it was\n",
            ),
        )
        self.assertEqual(
            self.tree(self.root / "dist"),
            {
                "Guide.docx": b"old guide",
                "Renamed.docx": b"old renamed",
                "New.docx": None,
            },
        )

    def test_replaces_a_link_of_a_document_s_name(self):
        (self.root / "real").mkdir()
        (self.root / "dist" / "New.docx").symlink_to("../real")
        result = self.extract(archive({"New.docx": b"new"}))
        self.assert_unpacked(result)
        self.assertEqual(self.tree(self.root / "dist"), {"New.docx": b"new"})
        self.assertEqual(self.tree(self.root / "real"), {})

    def test_takes_a_directory_opening_with_a_dash(self):
        result = self.extract(
            archive({"Guide.docx": b"new guide"}), "--extract", "-out"
        )
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (0, b"", b"build-docx: unpacked into ./-out\n"),
        )
        self.assertEqual(self.tree(self.root / "-out"), {"Guide.docx": b"new guide"})

    def test_leaves_the_last_set_where_no_complete_set_comes(self):
        full = archive({"Guide.docx": b"x" * 4096, "Other.docx": b"y" * 512})
        damaged = bytearray(full)
        damaged[512 + 4096] ^= 0xFF
        cases = {
            "nothing": b"",
            "no tar": b"not a tar\n",
            # Past the first member's 512-byte header and partway into its data,
            # which tar itself refuses.
            "cut inside a member": full[:1536],
            # Just after the first member's data, which tar passes, having met no
            # half member, but which has no end-of-archive marker.
            "cut after a member": full[: 512 + 4096],
            # The second member's header spoilt, which tar skips past to fail
            # once the first member is unpacked and the archive has ended.
            "a damaged header": damaged,
            "a subdirectory": archive({"sub/Guide.docx": b"new"}),
            "not a document": archive({"Guide.docx": b"new", "notes.txt": b"new"}),
            "no document": archive({}),
        }
        for case, data in cases.items():
            with self.subTest(case):
                result = self.extract(data)
                self.assertEqual(
                    (result.returncode, result.stdout), (1, b""), result.stderr
                )
                self.assertTrue(result.stderr.endswith(self.REFUSED), result.stderr)
                self.assertEqual(
                    self.tree(self.root / "dist"),
                    {"Guide.docx": b"old guide", "Renamed.docx": b"old renamed"},
                )

    def test_refuses_a_malformed_command_line(self):
        for args in (
            ["--extract"],
            ["--extract", ""],
            ["--extract", "dist", "dist"],
            ["--extract", "dist", *VERSION],
            [*VERSION, "--extract", "dist"],
        ):
            with self.subTest(args):
                result = self.extract(archive({"Guide.docx": b"new"}), *args)
                self.assertEqual(
                    (result.returncode, result.stdout, result.stderr),
                    (2, b"", USAGE),
                )
                self.assertEqual(
                    self.tree(self.root / "dist"),
                    {"Guide.docx": b"old guide", "Renamed.docx": b"old renamed"},
                )


class EndToEndTest(Repository):
    """A document rendered by the real pandoc and finisher against a template."""

    def setUp(self):
        super().setUp()
        self.settings(
            "docx_args() {\n"
            "    printf '%s\\0' --template Template.dotx --root docs \\\n"
            "        --character-styles --number-headings --new-page-chapters \\\n"
            "        --header-title --list-styles\n"
            "}\n"
        )
        reference = subprocess.run(
            ["pandoc", "--print-default-data-file", "reference.docx"],
            capture_output=True,
            check=True,
            timeout=WAIT_S,
        ).stdout
        with zipfile.ZipFile(io.BytesIO(reference)) as z:
            styles = z.read("word/styles.xml").decode()
        self.styles = by_id(styles).replace(
            "</w:styles>", CHARACTER_STYLES + "</w:styles>"
        )
        docx_fixture.write(
            self.root / "Template.dotx", docx_fixture.template(self.styles)
        )
        self.write("docs/Example-Guide.md", DOCUMENT)
        self.write(
            "docs/Example-Guide.yml",
            "category: Example\ntitle: Guide\nsubtitle: A worked example\n"
            "lang: en-GB\n",
        )
        self.write("docs/Example-Guide/diagram.png", docx_fixture.png())

    def render(self, *args, name="Example-Guide", ext="docx"):
        """The one document a run with `args` renders, as <name>.<ext>."""
        file = f"{name}.{ext}"
        result = self.build(*args)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        with tarfile.open(fileobj=io.BytesIO(result.stdout)) as tar:
            self.assertEqual(tar.getnames(), [f"./{file}"])
            docx = tar.extractfile(f"./{file}").read()
        return self.write(file, docx)

    def cover(self, path):
        """The style and text of each paragraph before the table of contents."""
        with zipfile.ZipFile(path) as z:
            body = ET.fromstring(z.read("word/document.xml")).find(f"{W}body")
        toc = [child.tag for child in body].index(f"{W}sdt")
        return [(self.style(p), self.text(p)) for p in list(body)[:toc]]

    def test_renders_a_document_word_opens_with_the_template_s_cover(self):
        path = self.render(*VERSION)
        with zipfile.ZipFile(path) as z:
            parts = {
                name: ET.fromstring(z.read(name))
                for name in z.namelist()
                if name.endswith((".xml", ".rels"))
            }
            logo = z.read("word/media/cover-1.png")
            rels = {
                rel.get("Id"): rel.get("Target")
                for rel in parts["word/_rels/document.xml.rels"]
            }
            diagram = z.read(f"word/{rels[self.blips(parts)[1]]}")
        self.assertEqual(logo, docx_fixture.LOGO)
        self.assertEqual(diagram, docx_fixture.png())

        body = parts["word/document.xml"].find(f"{W}body")
        paragraphs = [(self.style(p), self.text(p)) for p in body.iter(f"{W}p")]
        toc = [child.tag for child in body].index(f"{W}sdt")
        # The cover, in its own section, in place of pandoc's title block.
        self.assertEqual(self.blips(parts)[0], "rIdCover1")
        self.assertEqual(rels["rIdCover1"], "media/cover-1.png")
        self.assertEqual(
            self.cover(path),
            [
                (None, ""),
                ("Label", "Example"),
                ("Title", "Guide"),
                ("Subtitle", "A worked example"),
                (None, ""),
                ("Meta", "Version 1.2 · 4 Sep 2026"),
                (None, ""),
            ],
        )
        self.assertIsNotNone(list(body)[toc - 1].find(f"{W}pPr/{W}sectPr"))
        # Bold and italic in the template's character styles, not set directly.
        runs = {
            self.text(r): r.find(f"{W}rPr")
            for r in body.iter(f"{W}r")
            if self.text(r) in {"bold", "italic"}
        }
        for word, style in (("bold", "Strong"), ("italic", "Emphasis")):
            with self.subTest(word):
                rpr = runs[word]
                self.assertEqual(rpr.find(f"{W}rStyle").get(f"{W}val"), style)
                self.assertIsNone(rpr.find(f"{W}b"))
                self.assertIsNone(rpr.find(f"{W}i"))
        # Bold or italic beside another character style stays direct, adding to it,
        # and italic beside bold adds to the Strong style.
        for word, style, direct in (
            ("both", "Strong", ("i",)),
            ("code", "VerbatimChar", ("b",)),
            ("linked", "Hyperlink", ("b",)),
        ):
            with self.subTest(word):
                [run] = [r for r in body.iter(f"{W}r") if self.text(r) == word]
                rpr = run.find(f"{W}rPr")
                self.assertEqual(rpr.find(f"{W}rStyle").get(f"{W}val"), style)
                self.assertEqual(
                    {tag for tag in ("b", "i") if rpr.find(f"{W}{tag}") is not None},
                    set(direct),
                )
        # Each chapter on a new page, the plain chapter style left to nothing.
        self.assertIn(("Heading1NewPage", "Introduction"), paragraphs)
        self.assertIn(("Heading1NewPage", "Usage"), paragraphs)
        self.assertIn(("Heading2", "Scope"), paragraphs)
        self.assertNotIn("Heading1", [style for style, _ in paragraphs])
        # The headings numbered through the template's list.
        styles = parts["word/styles.xml"]
        for style_id, level in (("Heading1NewPage", "0"), ("Heading2", "1")):
            with self.subTest(style_id):
                numbering = styles.find(
                    f"{W}style[@{W}styleId='{style_id}']/{W}pPr/{W}numPr"
                )
                self.assertEqual(
                    (
                        numbering.find(f"{W}ilvl").get(f"{W}val"),
                        numbering.find(f"{W}numId").get(f"{W}val"),
                    ),
                    (level, "7"),
                )
        # The title in the running header.
        self.assertIn("Guide", self.text(parts["word/header1.xml"]))

    def test_renders_code_and_lists_as_the_template_sets_them(self):
        path = self.render(*VERSION)
        with zipfile.ZipFile(path) as z:
            body = ET.fromstring(z.read("word/document.xml")).find(f"{W}body")
            numbering = ET.fromstring(z.read("word/numbering.xml"))
            styles = ET.fromstring(z.read("word/styles.xml"))
        run_styles = [
            (self.style(p), style.get(f"{W}val"))
            for p in body.iter(f"{W}p")
            for style in p.iterfind(f"{W}r/{W}rPr/{W}rStyle")
        ]
        # The code block plain, highlighted by no token style and in no inline code
        # style, while inline code keeps it.
        code = [p for p in body.iter(f"{W}p") if self.style(p) == "SourceCode"]
        self.assertEqual(
            [self.text(p) for p in code], ["def answer():    return 42  # the answer"]
        )
        self.assertEqual([s for s in run_styles if s[0] == "SourceCode"], [])
        self.assertFalse([s for _, s in run_styles if s.endswith("Tok")], run_styles)
        self.assertIn("VerbatimChar", [s for _, s in run_styles])
        # Nor do the token styles pandoc writes all the same stay to crowd the styles.
        style_ids = [style.get(f"{W}styleId") for style in styles.iter(f"{W}style")]
        self.assertIn("VerbatimChar", style_ids)
        self.assertFalse([s for s in style_ids if s.endswith("Tok")], style_ids)
        # Each list in the template's list styles, bullets on its bullet list and each
        # numbered list on a list of its own, restarting, one nested in another joining
        # it.
        items = {
            self.text(p): (
                self.style(p),
                p.find(f"{W}pPr/{W}numPr/{W}ilvl").get(f"{W}val"),
                p.find(f"{W}pPr/{W}numPr/{W}numId").get(f"{W}val"),
            )
            for p in body.iter(f"{W}p")
            if p.find(f"{W}pPr/{W}numPr") is not None
        }
        first = items["first"][2]
        again = items["again"][2]
        in_bullet = items["number in a bullet"][2]
        with_bullets = items["number with bullets"][2]
        self.assertEqual(len({first, again, in_bullet, with_bullets}), 4)
        self.assertEqual(
            items,
            {
                "bullet": ("ListBullet", "0", "2"),
                "nested bullet": ("ListBullet2", "1", "2"),
                "first": ("ListNumber", "0", first),
                "nested number": ("ListNumber", "1", first),
                "second": ("ListNumber", "0", first),
                "again": ("ListNumber", "0", again),
                "bullet with numbers": ("ListBullet", "0", "2"),
                # A numbered list nested in a bullet counts on a list of its own, as
                # "1.", indented as the bullet list's second level.
                "number in a bullet": ("ListNumber", "0", in_bullet),
                "second number in a bullet": ("ListNumber", "0", in_bullet),
                "number with bullets": ("ListNumber", "0", with_bullets),
                "bullet in a number": ("ListBullet2", "1", "2"),
            },
        )
        self.assertEqual(
            {
                self.text(p): p.find(f"{W}pPr/{W}ind").attrib
                for p in body.iter(f"{W}p")
                if p.find(f"{W}pPr/{W}ind") is not None
            },
            {
                "number in a bullet": {f"{W}left": "720", f"{W}hanging": "240"},
                "second number in a bullet": {
                    f"{W}left": "720",
                    f"{W}hanging": "240",
                },
            },
        )
        for num_id in (first, again, in_bullet, with_bullets):
            with self.subTest(num_id):
                num = numbering.find(f"{W}num[@{W}numId='{num_id}']")
                self.assertEqual(num.find(f"{W}abstractNumId").get(f"{W}val"), "2")
                self.assertEqual(
                    [
                        (
                            override.get(f"{W}ilvl"),
                            override.find(f"{W}startOverride").get(f"{W}val"),
                        )
                        for override in num.iterfind(f"{W}lvlOverride")
                    ],
                    [("0", "1")],
                )

    def test_renders_a_document_opening_with_the_letterhead_without_contents(self):
        """Its chapters running on, though --new-page-chapters is given."""
        self.write(
            "docs/Example-Guide.yml",
            "category: Example\ntitle: Guide\nlang: en-GB\nopening: letterhead\n"
            "contents: false\n",
        )
        path = self.render(*VERSION)
        with zipfile.ZipFile(path) as z:
            body = ET.fromstring(z.read("word/document.xml")).find(f"{W}body")
            logo = z.read("word/media/letterhead-1.png")
        self.assertEqual(logo, docx_fixture.LOGO)
        self.assertEqual(
            [(self.style(p), self.text(p)) for p in body.iter(f"{W}p")][:3],
            [(None, ""), ("Title", "Guide"), ("Heading1", "Introduction")],
        )

    def test_renders_a_template(self):
        self.write(
            "docs/Example-Guide.yml",
            "category: Example\ntitle: Guide\nlang: en-GB\nkind: template\n",
        )
        path = self.render(*VERSION, ext="dotx")
        with zipfile.ZipFile(path) as z:
            types = ET.fromstring(z.read("[Content_Types].xml"))
        [main] = [e for e in types if e.get("PartName") == "/word/document.xml"]
        self.assertEqual(
            main.get("ContentType"),
            "application/vnd.openxmlformats-officedocument.wordprocessingml"
            ".template.main+xml",
        )

    def test_keeps_the_sidecar_s_title_literal(self):
        """Markdown's emphasis marks, which pandoc would read in a metadata file."""
        name = "Example-*Draft*-_Guide_"
        self.write(f"docs/{name}.md", DOCUMENT.replace("Example-Guide/", f"{name}/"))
        self.write(
            f"docs/{name}.yml",
            "category: Example\ntitle: '*Draft* _Guide_'\nlang: en\n",
        )
        (self.root / "docs" / "Example-Guide").rename(self.root / "docs" / name)
        (self.root / "docs" / "Example-Guide.md").unlink()
        (self.root / "docs" / "Example-Guide.yml").unlink()
        path = self.render(*VERSION, name=name)
        with zipfile.ZipFile(path) as z:
            core = ET.fromstring(z.read("docProps/core.xml"))
            header = ET.fromstring(z.read("word/header1.xml"))
        self.assertEqual(core.find(f"{DC}title").text, "*Draft* _Guide_")
        self.assertIn(("Title", "*Draft* _Guide_"), self.cover(path))
        self.assertIn("*Draft* _Guide_", self.text(header))

    def test_tags_the_finisher_s_own_words_as_english(self):
        """In a French document, whose every run pandoc makes French by default."""
        self.write(
            "docs/Example-Guide.yml", "category: Example\ntitle: Guide\nlang: fr\n"
        )
        path = self.render(*VERSION)
        with zipfile.ZipFile(path) as z:
            body = ET.fromstring(z.read("word/document.xml")).find(f"{W}body")
            custom = z.read("docProps/custom.xml").decode()
        own = {
            self.style(p): [
                (self.text(r), r.find(f"{W}rPr/{W}lang").get(f"{W}val"))
                for r in p.iter(f"{W}r")
            ]
            for p in body.iter(f"{W}p")
            if self.style(p) in {"Meta", "TOCHeading"}
        }
        self.assertEqual(
            own,
            {
                "Meta": [("Version 1.2 · 4 Sep 2026", "en-GB")],
                "TOCHeading": [("Contents", "en-GB")],
            },
        )
        self.assertNotIn("toc-title", custom)

    def test_renders_the_same_bytes_from_the_same_version_and_date(self):
        first = self.render(*VERSION).read_bytes()
        second = self.render(*VERSION).read_bytes()
        self.assertEqual(first, second)
        # Dated by --date, or as the template's entries pandoc copies, rather than by
        # the clock, which two renders may share.
        with zipfile.ZipFile(io.BytesIO(first)) as z:
            dates = {entry.date_time for entry in z.infolist()}
            core = ET.fromstring(z.read("docProps/core.xml"))
        self.assertLessEqual(dates, {(2026, 9, 4, 0, 0, 0), (1980, 1, 1, 0, 0, 0)})
        self.assertEqual(
            [core.find(f"{DCTERMS}{name}").text for name in ("created", "modified")],
            ["2026-09-04T00:00:00Z"] * 2,
        )

    def test_refuses_a_document_ooxml_check_fails(self):
        """A template style based on one the template lacks, which pandoc keeps."""
        stray = (
            '<w:style w:type="paragraph" w:styleId="Stray"><w:name w:val="Stray"/>'
            '<w:basedOn w:val="Missing"/></w:style>'
        )
        styles = self.styles.replace("</w:styles>", stray + "</w:styles>")
        docx_fixture.write(self.root / "Template.dotx", docx_fixture.template(styles))
        result = self.build(*VERSION)
        self.assertEqual((result.returncode, result.stdout), (1, b""))
        self.assertRegex(
            result.stderr.decode(),
            r"\Aooxml-check: \S+/Example-Guide\.docx: word/styles\.xml: Stray: "
            r"basedOn: Missing is no paragraph style\n"
            r"ooxml-check: checked 1 template\(s\): 1 problem\(s\)\n\Z",
        )

    def test_renders_an_unstamped_draft(self):
        path = self.render("--version", "", "--date", "")
        self.assertIn(("Meta", ""), self.cover(path))

    def test_refuses_a_git_lfs_pointer_embedded_from_elsewhere(self):
        """An image outside <root>/<name>/, which only the rendered DOCX shows."""
        self.write("shared/shot.png", docx_fixture.LFS)
        self.write("docs/Example-Guide.md", DOCUMENT + "\n![A shot](shared/shot.png)\n")
        result = self.build(*VERSION)
        self.assertEqual((result.returncode, result.stdout), (1, b""))
        # Named as pandoc names the media it embeds, which is pandoc's to choose.
        self.assertRegex(
            result.stderr.decode(),
            r"\Adocx-render: docs/Example-Guide\.md: word/media/[^/ ]+\.png is a "
            r"git-lfs pointer, not the image; run git lfs pull in the repository "
            r"that owns it\n\Z",
        )

    def test_refuses_raw_html(self):
        """An HTML block run on to its text, which the DOCX writer drops whole."""
        self.write(
            "docs/Example-Guide.md",
            DOCUMENT + '\n<div lang="de">\nNicht getrennt.\n</div>\n',
        )
        result = self.build(*VERSION)
        message = (
            "docx-render: docs/Example-Guide.md: raw html, which the DOCX writer "
            'drops: "<div lang=\\"de\\">\\nNicht getrennt.\\n</div>\\n"\n'
        )
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr.decode()),
            (1, b"", message),
        )

    def test_refuses_a_link_to_a_missing_heading_or_file(self):
        self.write(
            "docs/Example-Guide.md",
            DOCUMENT + "\nSee [usage](#usage), [scope](#scopes) and [more](More.md).\n",
        )
        result = self.build(*VERSION)
        prefix = "docx-render: docs/Example-Guide.md: a link to "
        message = (
            f"{prefix}#scopes, which does not exist\n"
            f"{prefix}More.md, which does not exist\n"
        )
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr.decode()),
            (1, b"", message),
        )

    def test_renders_a_passage_tagged_with_its_language_in_it(self):
        self.write(
            "docs/Example-Guide.md",
            DOCUMENT + '\nBy <span lang="cs">Dvořák</span>.\n',
        )
        path = self.render(*VERSION)
        with zipfile.ZipFile(path) as z:
            body = ET.fromstring(z.read("word/document.xml")).find(f"{W}body")
        [run] = [r for r in body.iter(f"{W}r") if self.text(r) == "Dvořák"]
        self.assertEqual(run.find(f"{W}rPr/{W}lang").get(f"{W}val"), "cs")

    def test_renders_html_comments_as_nothing(self):
        self.write(
            "docs/Example-Guide.md",
            "<!-- mdformat-ignore -->\n\n" + DOCUMENT + "\nEnd <!-- a note --> here.\n",
        )
        path = self.render(*VERSION)
        with zipfile.ZipFile(path) as z:
            text = self.text(ET.fromstring(z.read("word/document.xml")))
        self.assertIn("End  here.", text)
        self.assertNotIn("mdformat-ignore", text)
        self.assertNotIn("a note", text)

    def style(self, paragraph):
        style = paragraph.find(f"{W}pPr/{W}pStyle")
        return None if style is None else style.get(f"{W}val")

    def text(self, element):
        return "".join(t.text or "" for t in element.iter(f"{W}t"))

    def blips(self, parts):
        """The relationship id of each image the body draws, in order."""
        return [
            blip.get(f"{R}embed")
            for blip in parts["word/document.xml"].iter(f"{A}blip")
        ]
