"""Tests for tools/references-check."""

from __future__ import annotations

import pathlib
import re
import tempfile
import unittest

import command_line
import temp_tree
import tools_loader

references_check = tools_loader.load("references-check")

SRI = 'integrity="sha384-abc" crossorigin="anonymous"'
REFUSED = "which --no-external refuses"


class ReferencesTestCase(temp_tree.TempTreeTestCase):
    def setUp(self) -> None:
        super().setUp()
        for name in ("site/a.css", "site/img/x.png", "top.js", "site/dir/index.html"):
            self.write(name, "")
        (self.root / "site/empty").mkdir()

    def run_main(self, *arguments: str) -> tuple[int, str]:
        return command_line.run_main(references_check.main, *arguments)

    def run_usage_error(self, *arguments: str) -> str:
        return command_line.usage_error(
            self, references_check.main, "references-check", *arguments
        )

    def check(self, path: pathlib.Path, *options: str) -> list[tuple[int, str]]:
        arguments = references_check.parse_arguments(
            ["--root", str(self.root), *options, str(path)]
        )
        if path.suffix == ".css":
            return references_check.check_css(path, arguments)
        return references_check.check_html(path, arguments)

    def html_problems(self, markup: str, *options: str) -> list[tuple[int, str]]:
        return self.check(self.write("site/page.html", markup), *options)

    def css_problems(self, css: str, *options: str) -> list[tuple[int, str]]:
        return self.check(self.write("site/sheet.css", css), *options)


class ClassifyTest(unittest.TestCase):
    def test_kinds(self) -> None:
        cases = {
            "  ": ("ignore", ""),
            "#top": ("ignore", ""),
            "?q=1": ("ignore", ""),
            "TEL:123": ("ignore", ""),
            "https://cdn/x.js": ("external", ""),
            "//cdn/x.js": ("external", ""),
            "/\\cdn/x.js": ("external", ""),
            "a%20b.css?v=2#frag": ("local", "a b.css"),
            "img\\x.png": ("local", "img/x.png"),
            "a%5Cb.png": ("local", "a\\b.png"),
        }
        for reference, expected in cases.items():
            with self.subTest(reference=reference):
                self.assertEqual(references_check.classify(reference), expected)


class RefreshUrlTest(unittest.TestCase):
    def test_refresh_url(self) -> None:
        cases = {
            "5": "",
            "soon; url=a.html": "",
            "0;\n URL = 'a b.html' x": "a b.html",
            '0 "a.html"': "a.html",
            ".5,a.html": "a.html",
            "0; uploads/a.html": "uploads/a.html",
        }
        for content, expected in cases.items():
            with self.subTest(content=content):
                self.assertEqual(references_check.refresh_url(content), expected)


class SrcsetUrlsTest(unittest.TestCase):
    def test_srcset_urls(self) -> None:
        cases = {
            " , ,": [],
            "a.png 1x, b.png 2x": ["a.png", "b.png"],
            "a.png,b.png 2x": ["a.png,b.png"],
            "a.png,, b.png": ["a.png", "b.png"],
            "a.png calc(1, 2) 1x, b.png": ["a.png", "b.png"],
        }
        for srcset, expected in cases.items():
            with self.subTest(srcset=srcset):
                self.assertEqual(list(references_check.srcset_urls(srcset)), expected)


class HtmlTest(ReferencesTestCase):
    def test_references_are_read_by_element_and_attribute(self) -> None:
        markup = (
            '<link rel="stylesheet" href="a.css"><a href="img/x.png#frag">x</a>\n'
            '<script src="../top.js?v=1"></script><img src="/site/img/x.png">\n'
            '<a href="#top">t</a><a href="mailto:a@b">m</a><a href="">e</a>\n'
            '<img src="gone-1.png" data-src="no.png"><div data-href="no.html"></div>\n'
            '<img srcset="gone-2.png 1x, img/x.png 2x">\n'
            '<link rel="preload" imagesrcset="img/x.png 1x, gone-3.png 2x">\n'
            '<input type="Image" src="gone-4.png"><input type="text" src="no.png">\n'
            '<meta http-equiv="Refresh" content="0; url=gone-5.html">\n'
            '<meta name="description" content="no.html">\n'
            '<svg><use xlink:href="gone-6.svg#a"></use></svg>\n'
        )
        self.assertEqual(
            self.html_problems(markup),
            [
                (4, "gone-1.png does not exist"),
                (5, "gone-2.png does not exist"),
                (6, "gone-3.png does not exist"),
                (7, "gone-4.png does not exist"),
                (8, "gone-5.html does not exist"),
                (10, "gone-6.svg does not exist"),
            ],
        )

    def test_a_problem_is_reported_at_its_attributes_first_line(self) -> None:
        markup = (
            '<p>x</p>\n<img\n  alt="see src=below"\n  src="gone.png"\n  src="b.png">'
        )
        self.assertEqual(self.html_problems(markup), [(4, "gone.png does not exist")])

    def test_a_directory_needs_an_index_page(self) -> None:
        self.write("site/htm/index.htm", "")
        self.assertEqual(
            self.html_problems(
                '<a href="dir/">d</a><a href="htm/">h</a>\n<a href="empty/">e</a>'
            ),
            [(2, "empty/ is a directory with no index.html or index.htm")],
        )

    def test_outside_root(self) -> None:
        self.assertEqual(
            self.html_problems(
                '<a href="../../outside.html">o</a>\n<a href="/../outside.html">o</a>'
            ),
            [
                (1, "../../outside.html resolves outside --root"),
                (2, "/../outside.html resolves outside --root"),
            ],
        )

    def test_dot_dot_is_taken_against_the_url_not_a_symlink_target(self) -> None:
        self.write("site/assets/docs/page.html", '<img src="../image.svg">\n')
        (self.root / "site/docs").symlink_to("assets/docs")
        page = self.root / "site/docs/page.html"
        self.write("site/image.svg", "")
        self.assertEqual(self.check(page), [])
        (self.root / "site/image.svg").unlink()
        self.write("site/assets/image.svg", "")
        self.assertEqual(self.check(page), [(1, "../image.svg does not exist")])

    def test_a_file_linked_into_the_root_resolves_beside_the_link(self) -> None:
        outside = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        (outside / "page.html").write_text('<a href="a.css">a</a>', encoding="utf-8")
        page = self.root / "site/page.html"
        page.symlink_to(outside / "page.html")
        self.assertEqual(self.check(page), [])

    def test_a_symlink_out_of_the_root_resolves_outside_it(self) -> None:
        outside = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        (outside / "x.png").write_bytes(b"")
        (self.root / "site/out.png").symlink_to(outside / "x.png")
        self.assertEqual(
            self.html_problems('<img src="out.png">'),
            [(1, "out.png resolves outside --root")],
        )

    def test_a_trailing_slash_on_a_file_fails(self) -> None:
        markup = (
            '<link rel="stylesheet" href="a.css/">\n'
            '<a href="a.css/.">b</a>\n'
            '<a href="img/x.png/..">c</a>\n'
            '<a href="dir/">d</a><a href="dir/.">e</a>\n'
        )
        self.assertEqual(
            self.html_problems(markup),
            [
                (1, "a.css/ ends in a slash, but is a file"),
                (2, "a.css/. ends in a slash, but is a file"),
                (3, "img/x.png/.. is a directory with no index.html or index.htm"),
            ],
        )

    def test_an_encoded_nul_does_not_resolve(self) -> None:
        self.assertEqual(
            self.html_problems(
                '<img src="a%00b.png">\n<img src="gone.png">\n'
                '<a href="../../x%00">a</a>\n'
            ),
            [
                (1, "a%00b.png does not exist"),
                (2, "gone.png does not exist"),
                (3, "../../x%00 resolves outside --root"),
            ],
        )

    def test_base_element(self) -> None:
        problems = self.html_problems('<head><base href="/site/"></head>')
        self.assertEqual(len(problems), 1)
        self.assertIn("<base>", problems[0][1])

    def test_style_element_and_attribute(self) -> None:
        markup = (
            "<style>\n"
            "  /* url(commented.png) */\n"
            "  @import 'a.css';\n"
            '  .x { background: url("gone.png"); }\n'
            "</style>\n"
            '<div style="background: url(img/x.png)"></div>\n'
            "<div\n  style=\"background: url('missing.png')\"></div>\n"
            "<style></style>\n"
        )
        self.assertEqual(
            self.html_problems(markup),
            [(4, "gone.png does not exist"), (8, "missing.png does not exist")],
        )

    def test_style_element_text_in_several_chunks(self) -> None:
        # CPython delivers <style> text whole, so the chunks are fed by hand.
        page = self.write("site/page.html", "")
        parser = references_check._HtmlReferences(
            page,
            references_check.parse_arguments(["--root", str(self.root), str(page)]),
        )
        parser.feed("<style>")
        parser.handle_data("\n  .x { background: url(gone.p")
        parser.handle_data("ng) }\n")
        parser.feed("</style>")
        parser.close()
        self.assertEqual(parser.problems, [(2, "gone.png does not exist")])

    def test_require_integrity_checks_external_stylesheets_and_scripts(self) -> None:
        markup = (
            f'<link rel="stylesheet" href="https://cdn/a.css" {SRI}>\n'
            '<link rel="Preload STYLESHEET" href="https://cdn/b.css">\n'
            '<script src="https://cdn/c.js" integrity="" crossorigin></script>\n'
            '<link rel="preload" as="Style" href="https://cdn/d.css" integrity="x">\n'
            '<link rel="modulepreload" href="https://cdn/e.js">\n'
            '<link rel="preload" as="script" href="https://cdn/f.js">\n'
            '<link rel="modulepreload" as="image" href="https://cdn/g.png">\n'
            '<link rel="preload" as="font" href="https://cdn/h.woff2">\n'
            '<link rel="stylesheet" href="a.css" imagesrcset="https://cdn/x.png">\n'
            '<script src="/top.js"></script>\n'
        )
        self.assertEqual(self.html_problems(markup), [])
        lacks = "lacks integrity and crossorigin"
        self.assertEqual(
            self.html_problems(markup, "--require-integrity"),
            [
                (2, f"external stylesheet https://cdn/b.css {lacks}"),
                (3, "external script https://cdn/c.js lacks integrity"),
                (4, "external stylesheet https://cdn/d.css lacks crossorigin"),
                (5, f"external script https://cdn/e.js {lacks}"),
                (6, f"external script https://cdn/f.js {lacks}"),
            ],
        )

    def test_require_integrity_fails_every_external_svg_script(self) -> None:
        markup = (
            f'<svg><script href="https://cdn/a.js" {SRI}></script>\n'
            '<script\n  xlink:href="//cdn/b.js"></script>\n'
            '<script href="/top.js"></script></svg>\n'
        )
        uncovered = "which no integrity covers"
        self.assertEqual(
            self.html_problems(markup, "--require-integrity"),
            [
                (1, f"external script https://cdn/a.js loads by href, {uncovered}"),
                (3, f"external script //cdn/b.js loads by xlink:href, {uncovered}"),
            ],
        )

    def test_no_external_refuses_every_load(self) -> None:
        markup = (
            '<img src="https://cdn/a.png" srcset="img/x.png 1x, //cdn/b.png 2x">\n'
            '<link href="https://cdn/c.css">\n'
            '<link rel="alternate stylesheet" href="https://cdn/d.css">\n'
            '<link rel="Canonical alternate" href="https://example.com/">\n'
            '<a href="https://example.com/">a</a><area href="https://example.com/">\n'
            '<meta http-equiv="refresh" content="0; url=https://example.com/">\n'
            "<p style=\"background: image-set('https://cdn/e.png' 1x)\"></p>\n"
        )
        self.assertEqual(
            self.html_problems(markup, "--no-external"),
            [
                (1, f"external https://cdn/a.png, {REFUSED}"),
                (1, f"external //cdn/b.png, {REFUSED}"),
                (2, f"external https://cdn/c.css, {REFUSED}"),
                (3, f"external https://cdn/d.css, {REFUSED}"),
                (7, f"external https://cdn/e.png, {REFUSED}"),
            ],
        )
        # A load refused outright is not reported again for lacking integrity.
        self.assertEqual(
            self.html_problems(markup, "--no-external", "--require-integrity"),
            self.html_problems(markup, "--no-external"),
        )


class CssTest(ReferencesTestCase):
    def test_urls_and_imports(self) -> None:
        css = (
            '@charset "UTF-8";\n'
            '@import "a.css";\n'
            "@import url(gone-1.css);\n"
            "@IMPORT 'gone-2.css' screen;\n"
            "/* url(x.png)\n   url(y.png) */\n"
            ".a { background: URL( 'img/x.png' ) }\n"
            ".b { background: url(data:image/png;b64,A), url(missing.svg#icon) }\n"
            ".c { background: url() }\n"
        )
        self.assertEqual(
            self.css_problems(css),
            [
                (3, "gone-1.css does not exist"),
                (4, "gone-2.css does not exist"),
                (8, "missing.svg does not exist"),
            ],
        )

    def test_no_external_refuses_urls_and_imports(self) -> None:
        css = (
            ".c { background: url(https://cdn/x.png) }\n"
            '@import "//cdn/y.css";\n'
            '.e { background: image-set("https://cdn/z.png" 1x) }\n'
        )
        self.assertEqual(
            self.css_problems(css, "--no-external"),
            [
                (1, f"external https://cdn/x.png, {REFUSED}"),
                (2, f"external //cdn/y.css, {REFUSED}"),
                (3, f"external https://cdn/z.png, {REFUSED}"),
            ],
        )

    def test_a_namespace_url_is_no_reference(self) -> None:
        css = (
            "@namespace svg url(http://www.w3.org/2000/svg);\n"
            "@namespace y url(gone-1.png); .a { background: url(https://cdn/y.png) }\n"
            "@n\\61mespace z url( 'gone-2.png' ) { .b { mask: url(gone-3.png) } }\n"
            "@namespace url(gone-4.png)"
        )
        self.assertEqual(
            self.css_problems(css, "--no-external"),
            [
                (2, f"external https://cdn/y.png, {REFUSED}"),
                (3, "gone-3.png does not exist"),
            ],
        )

    def test_image_set_strings(self) -> None:
        css = (
            ".a { background: image-set('gone-1.png' 1x, \"img/x.png\" 2x) }\n"
            ".b { background: -webkit-image-set('gone-2.png' 1x) }\n"
            ".c { background: IMAGE-SET(\n"
            "  'img/x.png' type(\"image/avif\"),\n"
            "  'gone-3.png' type('image/png')) }\n"
            ".d { content: 'gone.png'; x: my-image-set('gone.png') }\n"
            ".e { background: image-set('img/x.png?a)' 1x, 'gone-4.png' 2x) }\n"
        )
        self.assertEqual(
            self.css_problems(css),
            [
                (1, "gone-1.png does not exist"),
                (2, "gone-2.png does not exist"),
                (5, "gone-3.png does not exist"),
                (7, "gone-4.png does not exist"),
            ],
        )

    def test_strings_hold_no_references_or_comments(self) -> None:
        css = (
            '.a::before { content: "url(gone-1.png)"; }\n'
            ".b::before { content: '/*'; }\n"
            ".c { background: url(gone-2.png) }\n"
            ".e::after { content: 'it\\'s url(gone-3.png)'; }\n"
        )
        self.assertEqual(self.css_problems(css), [(3, "gone-2.png does not exist")])

    def test_escapes_are_read(self) -> None:
        css = (
            '.a { background: url("img/\\78.png") }\n'
            '.b { background: url("gone\\2d 1.png") }\n'
            ".c { background: url('img/\\\nx.png') }\n"
            ".d { background: url(gone\\ 2.png) }\n"
            '.e { background: url("gone\\0.png") }\n'
        )
        self.assertEqual(
            self.css_problems(css),
            [
                (2, "gone-1.png does not exist"),
                (5, "gone 2.png does not exist"),
                (6, "gone�.png does not exist"),
            ],
        )

    def test_an_unquoted_url_is_read_whole(self) -> None:
        self.assertEqual(
            self.css_problems(".a { background: url(gone/*x*/.png) }"),
            [(1, "gone/*x*/.png does not exist")],
        )

    def test_an_escape_outside_a_string_is_part_of_an_ident(self) -> None:
        css = (
            'a\\"b { background: url(gone-1.png) }\n'
            ".a { background: \\75rl(gone-2.png) }\n"
            "a\\/* { background: url(gone-3.png) }\n"
            ".b::after { content: '*/' }\n"
            ".a\\\nurl(gone-4.png)\n"
        )
        self.assertEqual(
            self.css_problems(css),
            [
                (1, "gone-1.png does not exist"),
                (2, "gone-2.png does not exist"),
                (3, "gone-3.png does not exist"),
                (6, "gone-4.png does not exist"),
            ],
        )

    def test_a_name_within_a_longer_token_is_not_a_reference(self) -> None:
        for css in (
            ".a\\ url(gone.png)",
            "my-url(gone.png)",
            "éurl(gone.png)",
            "1url(gone.png)",
            "#url(gone.png)",
            "@url(gone.png)",
            "url (gone.png)",
            '@import nonsense "gone.png";',
            '.a { background: url("gone.png" junk) }',
        ):
            with self.subTest(css=css):
                self.assertEqual(self.css_problems(css), [])
        # Not an ident code point, so it ends no ident.
        self.assertEqual(
            self.css_problems("²url(gone.png)"), [(1, "gone.png does not exist")]
        )

    def test_an_invalid_unquoted_url_is_dropped_whole(self) -> None:
        css = (
            ".a { background: url(gone a.png) }\n"
            ".b { background: url(gone'b.png) }\n"
            ".c { background: url(gone\\\nc.png) }\n"
            ".e { background: url(gone-1.png) }\n"
        )
        self.assertEqual(self.css_problems(css), [(5, "gone-1.png does not exist")])

    def test_a_string_a_newline_ends_unclosed_is_dropped(self) -> None:
        css = ".a { content: 'never closed\n.b { background: url(gone-9.png) }\n"
        self.assertEqual(self.css_problems(css), [(2, "gone-9.png does not exist")])

    def test_end_of_input(self) -> None:
        for css in (
            ".a { background: url(gone.png  ",
            '.a { background: url("gone.png',
            '.a { background: url("gone.png\\',
            '@import "gone.png',
            '.a { background: image-set("gone.png',
        ):
            with self.subTest(css=css):
                self.assertEqual(
                    self.css_problems(css), [(1, "gone.png does not exist")]
                )
        self.assertEqual(
            self.css_problems('.a { background: url("img/x.png\\\\'),
            [(1, "img/x.png/ ends in a slash, but is a file")],
        )
        self.assertEqual(
            self.css_problems(".a { background: url(gone.png\\"),
            [(1, "gone.png� does not exist")],
        )
        self.assertEqual(self.css_problems("a\\"), [])


class MainTest(ReferencesTestCase):
    def test_clean(self) -> None:
        page = self.write("site/p.html", '<a href="a.css">a</a>')
        status, output = self.run_main(
            "--root", str(self.root), str(page), str(self.root / "site/a.css")
        )
        self.assertEqual(status, 0)
        self.assertEqual(output, "references-check: checked 2 file(s): 0 problem(s)\n")

    def test_failures_are_reported_per_line(self) -> None:
        page = self.write("site/p.HTM", '\n<img src="gone.png">')
        sheet = self.write("site/s.css", "a { b: url(gone.svg) }")
        status, output = self.run_main("--root", str(self.root), str(page), str(sheet))
        self.assertEqual(status, 1)
        self.assertEqual(
            output,
            f"references-check: {page}:2: gone.png does not exist\n"
            f"references-check: {sheet}:1: gone.svg does not exist\n"
            "references-check: checked 2 file(s): 2 problem(s)\n",
        )

    def test_runs_as_a_command(self) -> None:
        page = self.write("site/p.html", '<img src="gone.png">')
        result = command_line.run_command(
            "references-check", "--root", str(self.root), str(page)
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr,
            f"references-check: {page}:1: gone.png does not exist\n"
            "references-check: checked 1 file(s): 1 problem(s)\n",
        )

    def test_not_utf8(self) -> None:
        page = self.write("site/p.html", b"<p>\xff</p>")
        status, output = self.run_main("--root", str(self.root), str(page))
        self.assertEqual(status, 1)
        self.assertRegex(
            output,
            rf"\Areferences-check: {re.escape(str(page))}: not valid UTF-8: .+\n"
            r"references-check: checked 1 file\(s\): 1 problem\(s\)\n\Z",
        )

    def test_a_file_outside_the_root_is_refused(self) -> None:
        outside = self.enterContext(tempfile.NamedTemporaryFile(suffix=".html"))
        with self.assertRaises(ValueError):
            references_check.main(["--root", str(self.root), outside.name])

    def test_usage_errors(self) -> None:
        text = self.write("site/notes.txt", "")
        page = self.write("site/p.html", "")
        cases = {
            "is not a directory": ["--root", str(page), str(page)],
            "is not a file": ["--root", str(self.root), str(self.root / "no.html")],
            "neither HTML nor CSS": ["--root", str(self.root), str(text)],
            "required": [str(page)],
            "FILE": ["--root", str(self.root)],
        }
        for message, arguments in cases.items():
            with self.subTest(message=message):
                self.assertIn(message, self.run_usage_error(*arguments))


class UnresolvedTest(ReferencesTestCase):
    def run_exempt(
        self, unresolved: list[str], *files: pathlib.Path
    ) -> tuple[int, str]:
        arguments = ["--root", str(self.root)]
        for path in unresolved:
            arguments.extend(("--unresolved", path))
        return self.run_main(*arguments, *map(str, files))

    def test_a_link_is_exempt_wherever_it_lands(self) -> None:
        page = self.write(
            "site/docs/p.html",
            '<a href="/es/">a</a><a href="/es?x=1#f">b</a><a href="../../es/">c</a>\n'
            '<a href="/caf%C3%A9/">d</a><a href="/a%3Fb%23c?q#f">e</a>\n'
            '<a href="es">f</a>\n',
        )
        status, output = self.run_exempt(["/es", "/café", "/a%3Fb%23c"], page)
        self.assertEqual(status, 1)
        self.assertEqual(
            output,
            f"references-check: {page}:3: es does not exist\n"
            "references-check: checked 1 file(s): 1 problem(s)\n",
        )

    def test_only_a_reference_loading_nothing_is_exempt(self) -> None:
        page = self.write(
            "site/p.html",
            '<link rel="alternate" hreflang="es" href="/es/">\n'
            '<meta http-equiv="refresh" content="0; url=/es%00/">\n'
            '<map><area href="/de/"></map>\n'
            '<img src="/es%00">\n'
            "<style>.a { background: url(/de) }</style>\n",
        )
        sheet = self.write("site/s.css", "a { b: url(/es) }\n")
        exempt = "is exempt by --unresolved but loads into the page"
        status, output = self.run_exempt(["/es", "/es%00", "/de"], page, sheet)
        self.assertEqual(status, 1)
        self.assertEqual(
            output,
            f"references-check: {page}:4: /es%00 {exempt}\n"
            f"references-check: {page}:5: /de {exempt}\n"
            f"references-check: {sheet}:1: /es {exempt}\n"
            "references-check: checked 2 file(s): 3 problem(s)\n",
        )

    def test_usage_errors(self) -> None:
        page = self.write("site/p.html", "")
        cases = {
            "--unresolved es is not /-rooted": ["es"],
            "--unresolved %2Fes is not /-rooted": ["%2Fes"],
            "--unresolved //cdn/es names a host, not a path": ["//cdn/es"],
            "--unresolved /es?x carries a query or fragment": ["/es?x"],
            "--unresolved /%2E%2E/es resolves outside --root": ["/%2E%2E/es"],
            "--unresolved /%65s/ names the same path as /es": ["/es", "/%65s/"],
        }
        for message, unresolved in cases.items():
            arguments = ["--root", str(self.root)]
            for path in unresolved:
                arguments.extend(("--unresolved", path))
            with self.subTest(message=message):
                self.assertIn(
                    f"error: {message}\n", self.run_usage_error(*arguments, str(page))
                )
