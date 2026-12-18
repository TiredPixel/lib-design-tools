"""The runners in bin/, run in a repository taking this one."""

import http.client
import json
import os
import pathlib
import socket
import subprocess
import time
import urllib.request

import consumer
import font_sums
from child import WAIT_S
from ttf_fixture import cmap_table, font, format_12

UNFORMATTED_SVG = '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>\n'
FORMATTED_SVG = '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0" /></svg>\n'
# Laid out as an office application might write a part, which no formatter would leave
# alone: CRLF, a doubled space, single quotes and no final newline.
OOXML_PART = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
    b"<w:document xmlns:w=\"u\"  w:a='1'><w:body/></w:document>"
)

# A template source building the smallest template, from CORE, its one part.
TEMPLATE_SOURCE = "design-system: design\ntokens: tokens.css\nsource: src/word\n"
CORE = (
    '<cp:coreProperties xmlns:cp="urn:cp" xmlns:dcterms="http://purl.org/dc/terms/">'
    "<dcterms:modified>{date}T00:00:00Z</dcterms:modified></cp:coreProperties>"
)
# A part holding a field that names a property no package part sets.
FIELD_PART = (
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/'
    'main"><w:body><w:fldSimple w:instr="DOCPROPERTY Company"/></w:body></w:document>'
)

PASSING_TEST = """
import unittest


class A(unittest.TestCase):
    def test_a(self):
        pass
"""


def face(codes):
    """A TrueType face mapping CODES alone."""
    cmap = cmap_table((3, 10, format_12(*((ord(c), ord(c), 1) for c in codes))))
    return font({b"cmap": cmap})


class Repository(consumer.ConsumerTestCase):
    def assertPasses(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def assertFails(self, result, message):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(message, result.stdout + result.stderr)


class LintTest(Repository):
    def test_an_empty_repository_passes(self):
        self.assertPasses(self.run_bin("lint"))

    def test_runs_no_set_unless_named(self):
        self.write("README.md", "* a\n")
        self.write("a.svg", UNFORMATTED_SVG)
        self.write("a.xml", '<a xmlns:x="u"><y:b/></a>\n')
        self.write("a.html", '<link rel="stylesheet" href="gone.css" />\n')
        self.write("src/A.prompt.md", "é\n")
        result = self.run_bin("lint")
        self.assertPasses(result)
        self.assertNotRegex(result.stderr, r"checking [1-9]|rendering|glyphs")

    def test_runs_each_set_named(self):
        self.named("md", "toml")
        self.write("README.md", "* a\n")
        self.write("a.toml", "a = 1\n")
        self.write("a.svg", UNFORMATTED_SVG)
        result = self.run_bin("lint")
        self.assertFails(result, "README.md")
        self.assertIn("lint: checking 1 Markdown file(s)", result.stderr)
        self.assertIn("lint: checking 1 TOML file(s)", result.stderr)
        self.assertIn("lint: failed: mdformat\n", result.stderr)
        self.assertNotIn("SVG", result.stderr)


class FormatTest(Repository):
    def test_writes_the_tree_less_skip_paths(self):
        self.named("md", text="skip_paths+=(src/legacy)\n")
        for name in ("docs/a.md", "src/b.md", "src/legacy/c.md", "d.md"):
            self.write(name, "* a\n")
        self.assertPasses(self.run_bin("format"))
        self.assertEqual(
            {
                name: (self.root / name).read_text()
                for name in ("docs/a.md", "src/b.md", "src/legacy/c.md", "d.md")
            },
            {
                "docs/a.md": "- a\n",
                "src/b.md": "- a\n",
                "src/legacy/c.md": "* a\n",
                "d.md": "- a\n",
            },
        )

    def test_keeps_footnotes_and_alerts_as_pandoc_reads_them(self):
        self.named("md")
        document = "A claim.[^1]\n\n> [!NOTE]\n> Read this.\n\n[^1]: A note.\n"
        self.write("docs/A.md", document)
        self.assertPasses(self.run_bin("format"))
        self.assertEqual((self.root / "docs/A.md").read_text(), document)
        self.assertPasses(self.run_bin("lint"))
        # As tools/docx-render reads it.
        result = self.run_command("pandoc", "--from=gfm", "--to=json", "docs/A.md")
        self.assertPasses(result)
        claim, alert = json.loads(result.stdout)["blocks"]
        self.assertEqual(claim["c"][-1]["t"], "Note")
        self.assertEqual((alert["t"], alert["c"][0][1]), ("Div", ["note"]))


class DesignPassTest(Repository):
    def test_svg(self):
        self.named("svg")
        self.write("a.svg", UNFORMATTED_SVG)
        self.assertFails(self.run_bin("lint"), "a.svg")
        self.assertPasses(self.run_bin("format"))
        self.assertEqual((self.root / "a.svg").read_text(), FORMATTED_SVG)
        self.assertPasses(self.run_bin("lint"))

    def test_palette(self):
        self.settings(consumer.READ_BY_RUNNERS + "palette=src/palette/palette.yml\n")
        self.write("src/palette/palette.yml", '---\na: "#000000"\n')
        self.assertPasses(self.run_bin("format"))
        self.assertIn(
            "--palette-a: #000000;",
            (self.root / "src/palette/palette.css").read_text(),
        )
        self.assertTrue((self.root / "src/palette/palette.json").exists())
        self.assertPasses(self.run_bin("lint"))
        self.write("src/palette/palette.yml", '---\na: "#FFFFFF"\n')
        self.assertFails(
            self.run_bin("lint"),
            "palette-generate: src/palette/palette.json or src/palette/palette.css is "
            "stale against src/palette/palette.yml",
        )

    def test_a_moved_palette(self):
        self.settings(consumer.READ_BY_RUNNERS + "palette=design/colours.yml\n")
        self.write("design/colours.yml", '---\na: "#000000"\n')
        self.assertPasses(self.run_bin("format"))
        self.assertIn(
            "--colours-a: #000000;", (self.root / "design/colours.css").read_text()
        )
        self.assertPasses(self.run_bin("lint"))

    def test_no_palette_unless_named(self):
        self.write("src/palette/palette.yml", '---\na: "#000000"\n')
        self.assertPasses(self.run_bin("format"))
        self.assertFalse((self.root / "src/palette/palette.css").exists())
        self.assertNotIn("palette-generate", self.run_bin("lint").stderr)

    def test_a_named_palette_that_is_missing_fails(self):
        self.settings(consumer.READ_BY_RUNNERS + "palette=design/colours.yml\n")
        for runner in ("lint", "format"):
            with self.subTest(runner):
                result = self.run_bin(runner)
                self.assertFails(result, "'design/colours.yml'")
                self.assertRegex(result.stderr, r"failed: (.* )?palette-generate\b")

    def test_xml_is_checked_and_never_rewritten(self):
        self.named("xml")
        self.write("a.xml", OOXML_PART)
        self.assertPasses(self.run_bin("lint"))
        self.assertPasses(self.run_bin("format"))
        self.assertEqual((self.root / "a.xml").read_bytes(), OOXML_PART)
        self.write("a.xml", '<a xmlns:x="u"><y:b/></a>\n')
        self.assertFails(self.run_bin("lint"), "a.xml:1:15: unbound prefix")

    def test_references(self):
        self.named("references")
        self.write("a.html", '<link rel="stylesheet" href="gone.css" />\n')
        self.assertFails(self.run_bin("lint"), "gone.css")
        self.write("gone.css", "a {\n}\n")
        self.assertPasses(self.run_bin("lint"))

    def test_external_references_are_refused_by_default(self):
        self.named("references")
        # In a stylesheet, which render-check does not load.
        self.write("a.css", '@import url("https://example.com/a.css");\n')
        self.assertFails(self.run_bin("lint"), "which --no-external refuses")
        self.named(
            "references", text=consumer.READ_BY_RUNNERS + "references_check_args=()\n"
        )
        self.assertPasses(self.run_bin("lint"))

    def test_a_site_root(self):
        self.named("references")
        self.write("site/a.html", '<link rel="stylesheet" href="/a.css" />\n')
        self.write("site/a.css", "a {\n}\n")
        self.assertFails(self.run_bin("lint"), "/a.css")
        self.named("references", text=consumer.READ_BY_RUNNERS + "site_root=site\n")
        self.assertPasses(self.run_bin("lint"))

    def test_render(self):
        self.named("render")
        self.write("a.html", "<!doctype html>\n<script>missing();</script>\n")
        self.assertFails(self.run_bin("lint"), "a.html")
        self.write("a.html", "<!doctype html>\n<p>a</p>\n")
        self.assertPasses(self.run_bin("lint"))

    def test_render_check_args(self):
        self.named("render", text="render_check_args=(--bogus)\n")
        self.write("a.html", "<!doctype html>\n<p>a</p>\n")
        self.assertFails(
            self.run_bin("lint"), "render-check: error: unrecognized arguments: --bogus"
        )

    def test_each_template_source_is_checked(self):
        self.make["DOTX_SOURCES"] = "src/*.dotx.yml"
        self.write("src/House.dotx.yml", "design-system: design\ncheck-fonts: f\n")
        self.write("src/word__document.xml", "<a/>\n")
        self.write("docs/A.md", "a\n")
        self.write("docs/A/cs.md", "a\n")
        self.write("docs/A/cs.yml", "title: a\n")
        self.write("alpha/x/docs/B.md", "b\n")
        self.write("alpha/x/docs/B/sub/C.md", "c\n")
        result = self.run_bin("lint", DOCX_ROOTS="docs alpha/*/docs gone")
        self.assertFails(result, "ooxml-check: dist/House.dotx: No such file")
        self.assertIn("ooxml-check: design/f: No such file", result.stderr)
        self.assertIn("lint: checking the glyphs of 6 file(s) for House", result.stderr)
        self.assertIn(
            "glyph-check: error: --fonts design/f holds no .ttf", result.stderr
        )
        self.assertNotIn("lint: comparing", result.stderr)

    def test_template_sources_go_unchecked_unless_named(self):
        self.write("src/House.dotx.yml", "design-system: design\n")
        result = self.run_bin("lint")
        self.assertPasses(result)
        self.assertNotIn("House", result.stderr)

    def test_a_template_source_word_matching_nothing_fails(self):
        self.make["DOTX_SOURCES"] = "src/*.dotx.yml"
        self.assertFails(self.run_bin("lint"), "no match: src/*.dotx.yml")

    def test_a_template_source_turning_glyphs_off(self):
        self.make["DOTX_SOURCES"] = "src/*.dotx.yml"
        self.write("src/House.dotx.yml", "design-system: design\nglyphs: false\n")
        result = self.run_bin("lint", DOTX_OUT="out")
        self.assertFails(result, "ooxml-check: out/House.dotx: No such file")
        self.assertIn("ooxml-check: design/src/fonts: No such file", result.stderr)
        self.assertNotIn("checking the glyphs", result.stderr)

    def test_a_template_source_turning_fields_off(self):
        self.make["DOTX_SOURCES"] = "src/*.dotx.yml"
        self.write("src/House.dotx.yml", TEMPLATE_SOURCE)
        self.write("design/tokens.css", ":root {\n}\n")
        self.write("src/word/docProps__core.xml", CORE.format(date="2026-01-02"))
        self.write("src/word/word__document.xml", FIELD_PART)
        self.assertPasses(
            self.run_command(
                "bash",
                "-c",
                "lib/design-tools/bin/build-dotx | "
                "lib/design-tools/bin/build-dotx --extract dist",
            )
        )
        message = "DOCPROPERTY Company: the package sets no such property"
        self.assertFails(self.run_bin("lint"), message)
        self.write("src/House.dotx.yml", TEMPLATE_SOURCE + "fields: false\n")
        self.assertNotIn(message, self.run_bin("lint").stderr)

    def test_a_built_template_is_what_its_source_builds(self):
        self.make["DOTX_SOURCES"] = "src/*.dotx.yml"
        self.write("src/House.dotx.yml", TEMPLATE_SOURCE)
        self.write("design/tokens.css", ":root {\n}\n")
        self.write("src/word/docProps__core.xml", CORE.format(date="2026-01-02"))
        # As make dotx builds it.
        self.assertPasses(
            self.run_command(
                "bash",
                "-c",
                "lib/design-tools/bin/build-dotx | "
                "lib/design-tools/bin/build-dotx --extract dist",
            )
        )
        result = self.run_bin("lint")
        self.assertIn(
            "lint: comparing dist/House.dotx with a build of src/House.dotx.yml\n",
            result.stderr,
        )
        self.assertNotRegex(result.stderr, r"lint: failed: (.* )?dotx\b")
        self.write("src/word/docProps__core.xml", CORE.format(date="2026-01-03"))
        result = self.run_bin("lint")
        self.assertFails(
            result,
            "lint: dist/House.dotx differs from a build of src/House.dotx.yml; "
            "run make dotx\n",
        )
        self.assertRegex(result.stderr, r"lint: failed: (.* )?dotx\b")
        # A source that no longer builds fails the comparison with the build's error.
        self.write("src/House.dotx.yml", TEMPLATE_SOURCE + "bogus: a\n")
        result = self.run_bin("lint")
        self.assertFails(result, "src/House.dotx.yml: bogus: no such key\n")
        self.assertRegex(result.stderr, r"lint: failed: (.* )?dotx\b")
        # A name that is no template source fails rather than drops its template.
        self.settings("compared_sources() { printf '%s\\0' src/Huose.dotx.yml; }\n")
        result = self.run_bin("lint")
        self.assertFails(
            result,
            "lint: compared_sources gives src/Huose.dotx.yml, which DOTX_SOURCES "
            "does not match\n",
        )
        self.assertRegex(result.stderr, r"lint: failed: (.* )?dotx\b")
        self.settings("compared_sources() { :; }\n")
        result = self.run_bin("lint")
        self.assertIn("lint: checking dist/House.dotx\n", result.stderr)
        self.assertNotIn("lint: comparing", result.stderr)
        self.assertNotRegex(result.stderr, r"lint: failed: (.* )?dotx\b")

    def test_a_built_template_no_source_builds_fails(self):
        self.write("dist/Old.dotx", b"")
        self.write("dist/sub/Older.dotx", b"")
        result = self.run_bin("lint")
        self.assertFails(
            result,
            "lint: no template source builds dist/Old.dotx; remove it\n",
        )
        self.assertNotIn("Older", result.stderr)
        self.assertRegex(result.stderr, r"lint: failed: (.* )?dotx-stale\b")
        self.make["DOTX_SOURCES"] = "src/*.dotx.yml"
        self.write("src/Old.dotx.yml", "design-system: design\n")
        result = self.run_bin("lint")
        self.assertNotIn("no template source builds", result.stderr)
        self.assertNotRegex(result.stderr, r"lint: failed: (.* )?dotx-stale\b")

    def test_page_glyphs(self):
        self.named("glyph", text="summed_fonts() { :; }\n")
        self.make["FONTS_DIR"] = "src/fonts"
        self.write("src/A.prompt.md", "é\n")
        self.write("src/fonts/A.ttf", face("é"))
        result = self.run_bin("lint")
        self.assertFails(
            result,
            "glyph-check: U+00C9 LATIN CAPITAL LETTER E WITH ACUTE: lacking in A.ttf",
        )
        self.assertIn(
            "lint: checking the glyphs of 1 file(s) against src/fonts", result.stderr
        )
        self.write("src/fonts/A.ttf", face("éÉ"))
        self.assertPasses(self.run_bin("lint"))

    def test_page_glyphs_against_each_template_source_fonts(self):
        self.named("glyph")
        self.make["DOTX_SOURCES"] = "src/*.dotx.yml"
        for name, source in (
            ("House", "check-fonts: f"),
            ("Letter", "fonts: f"),
            ("Memo", ""),
        ):
            self.write(
                f"src/{name}.dotx.yml",
                f"design-system: design\n{source}\nglyphs: false\n",
            )
        self.write("src/A.prompt.md", "é\n")
        result = self.run_bin("lint")
        for folder in ("design/f", "design/src/fonts"):
            with self.subTest(folder):
                self.assertEqual(
                    result.stderr.count(
                        f"lint: checking the glyphs of 1 file(s) against {folder}\n"
                    ),
                    1,
                )
                self.assertIn(
                    f"glyph-check: error: --fonts {folder} holds no .ttf",
                    result.stderr,
                )

    def test_page_glyphs_against_fonts_dir_before_template_sources(self):
        self.named("glyph", text="summed_fonts() { :; }\n")
        self.make |= {"DOTX_SOURCES": "src/*.dotx.yml", "FONTS_DIR": "src/fonts"}
        self.write("src/House.dotx.yml", "design-system: design\nglyphs: false\n")
        self.write("src/A.prompt.md", "é\n")
        self.write("src/fonts/A.ttf", face("éÉ"))
        result = self.run_bin("lint")
        self.assertIn(
            "lint: checking the glyphs of 1 file(s) against src/fonts\n", result.stderr
        )
        self.assertNotIn("against design", result.stderr)

    def test_page_glyphs_with_no_fonts_fail(self):
        self.named("glyph")
        self.write("src/A.prompt.md", "é\n")
        self.write("src/fonts/A.ttf", face("éÉ"))
        result = self.run_bin("lint")
        self.assertFails(
            result,
            "lint: no fonts folder to check the glyphs of 1 file(s) against; set "
            "FONTS_DIR\n",
        )
        self.assertRegex(result.stderr, r"lint: failed: (.* )?glyph-check\b")

    def fonts(self, folder):
        """FOLDER, holding a font listed in its SHA256SUMS."""
        content = b"\x00\x01\x00\x00regular"
        self.write(f"{folder}/A-Regular.ttf", content)
        self.write(f"{folder}/SHA256SUMS", font_sums.sums({"A-Regular.ttf": content}))

    def test_fonts_against_their_sums(self):
        self.make["FONTS_DIR"] = "src/fonts"
        self.fonts("src/fonts")
        result = self.run_bin("lint")
        self.assertPasses(result)
        self.assertIn("lint: checking src/fonts against its SHA256SUMS", result.stderr)
        self.write("src/fonts/A-Bold.ttf", b"\x00\x01\x00\x00bold")
        self.assertFails(
            self.run_bin("lint"),
            "fonts-check: src/fonts: A-Bold.ttf: not in SHA256SUMS",
        )

    def test_fonts_go_unchecked_unless_named(self):
        self.fonts("src/fonts")
        self.write("src/fonts/A-Regular.ttf", b"\x00\x01\x00\x00edited")
        result = self.run_bin("lint")
        self.assertPasses(result)
        self.assertNotIn("SHA256SUMS", result.stderr)

    def test_named_fonts_missing_or_with_no_sums_fail(self):
        self.make["FONTS_DIR"] = "src/fonts"
        self.assertFails(
            self.run_bin("lint"), "fonts-check: src/fonts: no such directory\n"
        )
        self.write("src/fonts/A-Regular.ttf", b"\x00\x01\x00\x00regular")
        self.assertFails(
            self.run_bin("lint"), "fonts-check: src/fonts: no SHA256SUMS\n"
        )

    def test_moved_fonts_against_their_sums(self):
        self.make["FONTS_DIR"] = "assets/fonts"
        self.fonts("assets/fonts")
        self.write("assets/fonts/A-Regular.ttf", b"\x00\x01\x00\x00edited")
        self.assertFails(
            self.run_bin("lint"), "fonts-check: assets/fonts: A-Regular.ttf: FAILED"
        )

    def test_fonts_left_unchecked(self):
        self.settings("summed_fonts() { :; }\n")
        self.make["FONTS_DIR"] = "src/fonts"
        self.fonts("src/fonts")
        self.write("src/fonts/A-Regular.ttf", b"\x00\x01\x00\x00edited")
        self.assertPasses(self.run_bin("lint"))

    def test_a_pass_of_the_repository_own(self):
        self.settings(
            """
            lint_extra() {
                design_lint
                check ooxml-check "$tools/ooxml-check" --pandoc vendor/House.dotx
            }
            """
        )
        self.assertFails(self.run_bin("lint"), "ooxml-check: vendor/House.dotx")


class GateTest(Repository):
    def test_named_tests_skip_the_lint_and_reach_the_tools_and_helpers(self):
        self.write(
            "test/test_a.py",
            """
            import unittest

            import design_render
            import helper


            class A(unittest.TestCase):
                def test_a(self):
                    self.assertTrue(design_render and helper.OK)
            """,
        )
        self.named("references", text=consumer.READ_BY_RUNNERS + "test_dir=test\n")
        self.write("test/helper.py", "OK = True\n")
        self.write("a.html", '<link rel="stylesheet" href="gone.css" />\n')
        result = self.run_bin("test", "test/test_a.py")
        self.assertPasses(result)
        self.assertIn("1 passed", result.stdout)

    def test_the_whole_gate_tests_only_once_the_lint_passes(self):
        self.write(
            "test/test_a.py", PASSING_TEST.replace("pass", 'open("ran", "x").close()')
        )
        self.named("references", text=consumer.READ_BY_RUNNERS + "test_dir=test\n")
        self.write("a.html", '<link rel="stylesheet" href="gone.css" />\n')
        self.assertFails(self.run_bin("test"), "gone.css")
        self.assertFalse((self.root / "ran").exists())
        self.write("a.html", "<p>a</p>\n")
        self.assertPasses(self.run_bin("test"))
        self.assertTrue((self.root / "ran").exists())

    def test_bin_settings_may_define_test_lint_again(self):
        self.named("references", text="test_lint() { :; }\n")
        self.write("a.html", '<link rel="stylesheet" href="gone.css" />\n')
        self.assertPasses(self.run_bin("test"))

    def test_a_document_failing_to_render_fails_the_gate(self):
        self.settings("docx_templates() { printf '%s\\0' T.dotx; }\n")
        self.make["DOCX_ROOTS"] = "docs"
        self.write("docs/A.md", "# A\n")
        self.write("docs/A.yml", "---\nlang: en\n")
        self.assertFails(self.run_bin("test"), "docx-render: docs/A.yml: no title")

    def test_a_failing_test_fails_the_gate(self):
        self.settings(consumer.READ_BY_RUNNERS + "test_dir=test\n")
        self.write("test/test_a.py", PASSING_TEST.replace("pass", 'self.fail("x")'))
        self.assertFails(self.run_bin("test", "test/test_a.py"), "1 failed")

    def test_a_warning_fails_unless_pytest_args_allows_it(self):
        self.write(
            "test/test_a.py",
            PASSING_TEST.replace(
                "import unittest", "import unittest\nimport warnings"
            ).replace("pass", 'warnings.warn("w", UserWarning)'),
        )
        self.settings(consumer.READ_BY_RUNNERS + "test_dir=test\n")
        self.assertFails(self.run_bin("test", "test/test_a.py"), "1 failed")
        self.settings("test_dir=test\npytest_args+=(-W 'ignore::UserWarning')\n")
        self.assertPasses(self.run_bin("test", "test/test_a.py"))

    def test_a_test_dir(self):
        self.settings(consumer.READ_BY_RUNNERS + "test_dir=tests\n")
        self.write("tests/test_a.py", PASSING_TEST)
        result = self.run_bin("test")
        self.assertPasses(result)
        self.assertIn("1 passed", result.stdout)

    def test_no_tests_unless_test_dir_names_them(self):
        self.write("test/test_a.py", PASSING_TEST.replace("pass", 'self.fail("x")'))
        result = self.run_bin("test")
        self.assertPasses(result)
        self.assertNotIn("pytest", result.stderr)

    def test_a_test_dir_that_is_missing_fails(self):
        self.settings(consumer.READ_BY_RUNNERS + "test_dir=tests\n")
        self.write("test/test_a.py", PASSING_TEST)
        for args in ((), ("tests/test_a.py",)):
            with self.subTest(args):
                self.assertFails(
                    self.run_bin("test", *args),
                    "test: test_dir is tests, which is not a folder",
                )

    def test_naming_tests_without_a_test_dir_fails(self):
        self.write("test/test_a.py", PASSING_TEST)
        self.assertFails(
            self.run_bin("test", "test/test_a.py"),
            "test: test_dir is empty, so there are no tests to name",
        )

    def test_documents_are_rendered_where_docx_roots_names_them(self):
        self.make["DOCX_ROOTS"] = "docs"
        self.write("docs/A.md", "# A\n")
        self.write("docs/A.yml", "---\ntitle: A\nlang: en\n")
        result = self.run_bin("test")
        self.assertFails(
            result, "docx-render: docs/A.yml: no template to render against"
        )
        self.assertIn("test: rendering the documents as drafts", result.stderr)
        self.assertRegex(result.stderr, r"test: failed: (.* )?build-docx\b")

    def test_a_root_that_is_missing_or_holds_no_document_fails(self):
        self.make["DOCX_ROOTS"] = "docs"
        self.assertFails(self.run_bin("test"), "docx-render: docs: no such directory\n")
        self.write("docs/README.txt", "a\n")
        self.assertFails(
            self.run_bin("test"), "docx-render: no documents under: docs\n"
        )

    def test_documents_are_left_alone_unless_named(self):
        self.write("docs/A.md", "# A\n")
        self.write("docs/A.yml", "---\ntemplate: House\ntitle: A\n")
        result = self.run_bin("test")
        self.assertPasses(result)
        self.assertNotIn("rendering", result.stderr)


class PreviewTest(Repository):
    def test_refuses_an_argument(self):
        result = self.run_bin("preview", "a")
        self.assertEqual((result.returncode, result.stderr), (2, "Usage: preview\n"))

    def test_serves_the_site_root_on_every_address_from_src(self):
        self.settings("site_root=site\n")
        self.write("site/src/index.html", "<p>page</p>")
        server = subprocess.Popen(
            ["lib/design-tools/bin/preview"],
            cwd=self.root,
            env={**os.environ, "DC_PREVIEW_ALLOWED_HOSTS": "a.test preview.test"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(server.wait, timeout=WAIT_S)
        self.addCleanup(server.terminate)
        # Only a refused connection is retried, as bin/preview not yet listening, so a
        # slow start waits while a wrong answer fails at once.
        deadline = time.monotonic() + WAIT_S
        while True:
            if server.poll() is not None:
                self.fail(f"bin/preview exited {server.returncode}")
            try:
                socket.create_connection(("127.0.0.1", 8080), timeout=10).close()
                break
            except ConnectionRefusedError:
                if time.monotonic() > deadline:
                    self.fail(f"bin/preview did not listen within {WAIT_S}s")
                time.sleep(0.1)
        with urllib.request.urlopen("http://127.0.0.1:8080/", timeout=10) as response:
            self.assertEqual(response.url, "http://127.0.0.1:8080/src/")
            self.assertIn(b"page", response.read())
        # Names reserved under .test and .invalid; none is looked up, since the request
        # goes to the address.
        for host, status in (("preview.test:8080", 200), ("rebound.invalid:8080", 421)):
            with self.subTest(host=host):
                connection = http.client.HTTPConnection("127.0.0.1", 8080, timeout=10)
                self.addCleanup(connection.close)
                connection.request("GET", "/src/", headers={"Host": host})
                response = connection.getresponse()
                response.read()
                self.assertEqual(response.status, status)
        # The test container has no network but loopback, so the wildcard bind is read
        # from the kernel's socket table: 0.0.0.0:8080, listening.
        table = pathlib.Path("/proc/net/tcp").read_text().splitlines()[1:]
        listening = {(line.split()[1], line.split()[3]) for line in table}
        self.assertIn(("00000000:1F90", "0A"), listening)
