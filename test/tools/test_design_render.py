"""tools/design_render.py, with a fake Chromium except in ``RealChromiumTest``."""

import json
import os
import pathlib
import signal
import subprocess
import tempfile
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request

import design_render
import temp_tree
from fake_chromium import CLEAN_DOM, FakeChromiumTestCase, errors_dom

# How long a fake Chromium may take to start its writer or exit. Only a stuck fake
# reaches it, so it is generous rather than a measure of speed.
READY_TIMEOUT_S = 60

# For a fake Chromium: start a child in its process group that keeps writing into the
# profile, as Chromium's renderer and crashpad processes do, and once it is writing,
# record its pid beside the fake, renamed into place so it is never seen half written.
SPAWN_PROFILE_WRITER = """
profile = next(
    a for a in sys.argv[1:] if a.startswith("--user-data-dir=")
).split("=", 1)[1]
writer = (
    "import itertools, pathlib, sys, time\\n"
    "directory = pathlib.Path(sys.argv[1]) / 'Default'\\n"
    "directory.mkdir()\\n"
    "for n in itertools.count():\\n"
    "    (directory / str(n)).write_text('x', encoding='utf-8')\\n"
    "    time.sleep(0.001)\\n"
)
import subprocess
child = subprocess.Popen(
    [sys.executable, "-c", writer, profile],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
while not (pathlib.Path(profile) / "Default").is_dir():
    if child.poll() is not None:
        sys.exit(f"profile writer exited {child.returncode} before writing")
    time.sleep(0.01)
record = pathlib.Path(sys.argv[0]).with_name(f"{os.getpid()}.writer")
record.with_suffix(".tmp").write_text(str(child.pid), encoding="utf-8")
os.replace(record.with_suffix(".tmp"), record)
"""


class LoopbackTestCase(FakeChromiumTestCase):
    def setUp(self) -> None:
        super().setUp()
        # urlopen, here or in a fake Chromium, which inherits this environment, would
        # send a loopback request through the unreachable proxy http_proxy names.
        self.enterContext(unittest.mock.patch.dict(os.environ, {"no_proxy": "*"}))


class InjectCaptureTest(unittest.TestCase):
    def test_goes_first_inside_head(self) -> None:
        page = '<!DOCTYPE html><html><head lang="en"><title>t</title></head></html>'
        result = design_render.inject_capture(page)
        self.assertEqual(
            result,
            '<!DOCTYPE html><html><head lang="en">'
            + design_render.CAPTURE_SCRIPT
            + "<title>t</title></head></html>",
        )

    def test_head_tag_spanning_lines(self) -> None:
        page = '<html>\n<head\n  data-x="1">\n<meta charset="utf-8">'
        result = design_render.inject_capture(page)
        self.assertTrue(
            result.startswith(
                '<html>\n<head\n  data-x="1">' + design_render.CAPTURE_SCRIPT
            )
        )

    def test_ignores_header_and_commented_head(self) -> None:
        page = "<html><!-- <head> --><body><header>h</header></body></html>"
        result = design_render.inject_capture(page)
        self.assertEqual(
            result,
            "<html>" + design_render.CAPTURE_SCRIPT + page.removeprefix("<html>"),
        )

    def test_without_html_goes_after_the_first_doctype(self) -> None:
        page = "<!DOCTYPE html><!doctype x>\n<p>hello</p>"
        result = design_render.inject_capture(page)
        self.assertEqual(
            result,
            "<!DOCTYPE html>"
            + design_render.CAPTURE_SCRIPT
            + "<!doctype x>\n<p>hello</p>",
        )

    def test_bare_fragment_gets_it_first(self) -> None:
        result = design_render.inject_capture("<p>hello</p>")
        self.assertEqual(result, design_render.CAPTURE_SCRIPT + "<p>hello</p>")


class ParseRenderErrorsTest(unittest.TestCase):
    def test_escaped_entries(self) -> None:
        entries = [{"kind": "console.error", "message": 'a "quoted" <b>'}]
        self.assertEqual(
            design_render.parse_render_errors(errors_dom(entries)), entries
        )

    def test_missing_attribute(self) -> None:
        for dom in ("<html><body></body></html>", ""):
            with (
                self.subTest(dom=dom),
                self.assertRaisesRegex(design_render.RenderError, "did not run"),
            ):
                design_render.parse_render_errors(dom)

    def test_invalid_json(self) -> None:
        with self.assertRaisesRegex(design_render.RenderError, "not valid JSON"):
            design_render.parse_render_errors('<html data-render-errors="[">')

    def test_not_a_list(self) -> None:
        with self.assertRaisesRegex(design_render.RenderError, "not a JSON array"):
            design_render.parse_render_errors('<html data-render-errors="{}">')

    def test_only_first_html_element_counts(self) -> None:
        dom = '<html data-render-errors="[]"><html data-render-errors="[1]">'
        self.assertEqual(design_render.parse_render_errors(dom), [])


class DescribeErrorTest(unittest.TestCase):
    def test_each_kind(self) -> None:
        cases = {
            "failed to load <img> u": {"kind": "resource", "tag": "img", "url": "u"},
            "failed to load u (HTTP 404, started by css)": {
                "kind": "response",
                "initiator": "css",
                "status": 404,
                "url": "u",
            },
            "not checked: m": {"kind": "unsupported", "message": "m"},
            "uncaught error: m (at a.js:3)": {
                "kind": "error",
                "message": "m",
                "source": "a.js",
                "line": 3,
            },
            "uncaught error: m": {
                "kind": "error",
                "message": "m",
                "source": "",
                "line": 0,
            },
            "unhandledrejection: m": {"kind": "unhandledrejection", "message": "m"},
            "console.error: m": {"kind": "console.error", "message": "m"},
        }
        for expected, entry in cases.items():
            with self.subTest(expected=expected):
                self.assertEqual(design_render.describe_error(entry), expected)

    def test_unknown_kind(self) -> None:
        self.assertEqual(
            design_render.describe_error({"kind": "x"}),
            'unrecognised entry: {"kind": "x"}',
        )

    def test_not_a_dict(self) -> None:
        self.assertEqual(
            design_render.describe_error("text"), 'unrecognised entry: "text"'
        )


class ParseClassSelectorTest(unittest.TestCase):
    def test_simple_class(self) -> None:
        self.assertEqual(design_render.parse_class_selector(".-x_1"), "-x_1")

    def test_rejects_anything_richer(self) -> None:
        with self.assertRaisesRegex(ValueError, "unsupported selector"):
            design_render.parse_class_selector("div.a")


class FindMarkedTest(unittest.TestCase):
    def test_matches_whole_class_tokens_only(self) -> None:
        dom = (
            "<html>\n"
            '<div class="card load-error">a</div>\n'
            '<p class="load-error-free">b</p>\n'
            '<span class="x">c</span><img class="load-error"/>\n'
            "<i>d</i><b class>e</b>\n"
        )
        self.assertEqual(
            design_render.find_marked(dom, "load-error"), [("div", 2), ("img", 4)]
        )


class ServeTest(LoopbackTestCase):
    def fetch(self, url: str) -> tuple[bytes, str]:
        with urllib.request.urlopen(url, timeout=10) as response:
            return response.read(), response.headers["Content-Type"]

    def assert_not_found(self, url: str, method: str = "GET") -> None:
        request = urllib.request.Request(url, method=method)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=10)
        caught.exception.close()
        self.assertEqual(caught.exception.code, 404)

    def test_injects_into_html_only(self) -> None:
        self.write("pages/a b.html", "<html><head></head><body>é</body></html>")
        self.write("style.css", "a { color: red }")
        with design_render.serve(self.root) as base_url:
            self.assertRegex(base_url, r"^http://127\.0\.0\.1:\d+/$")
            page = self.root / "pages/a b.html"
            url = design_render.page_url(base_url, self.root, page)
            self.assertTrue(url.endswith("/pages/a%20b.html"))
            body, content_type = self.fetch(url)
            self.assertEqual(
                body.decode("utf-8"),
                "<html><head>"
                + design_render.CAPTURE_SCRIPT
                + "</head><body>é</body></html>",
            )
            self.assertEqual(content_type, "text/html; charset=utf-8")
            css, _ = self.fetch(base_url + "style.css")
            self.assertEqual(css, b"a { color: red }")
            self.assert_not_found(base_url + "missing.html")

    def test_head_of_a_file_that_is_not_html_has_no_body(self) -> None:
        self.write("style.css", "a { color: red }")
        with design_render.serve(self.root) as base_url:
            request = urllib.request.Request(base_url + "style.css", method="HEAD")
            with urllib.request.urlopen(request, timeout=10) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers["Content-Length"], "16")
                self.assertEqual(response.read(), b"")

    def test_bytes_that_are_not_utf8_pass_through(self) -> None:
        self.write("latin.htm", b"<head></head><p>\xe9</p>")
        with design_render.serve(self.root) as base_url:
            body, _ = self.fetch(base_url + "latin.htm")
        expected = "<head>" + design_render.CAPTURE_SCRIPT + "</head><p>"
        self.assertEqual(body, expected.encode("utf-8") + b"\xe9</p>")

    def test_refuses_dot_segments_and_symlinks_leaving_the_tree(self) -> None:
        self.write(".env", "secret")
        self.write(".git/config", "secret")
        self.write("a.css", "a {}")
        outside = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        (outside / "x.css").write_text("secret", encoding="utf-8")
        (self.root / "public").symlink_to(".env")
        (self.root / "out.css").symlink_to(outside / "x.css")
        (self.root / "alias.css").symlink_to("a.css")
        (self.root / "secret").mkdir()
        (self.root / "secret/index.html").symlink_to("../.env")
        (self.root / "pages").mkdir()
        (self.root / "pages/index.html").symlink_to("../a.css")
        with design_render.serve(self.root) as base_url:
            for path in ("%2Egit/config", "public", "out.css", "secret/"):
                for method in ("GET", "HEAD"):
                    with self.subTest(path=path, method=method):
                        self.assert_not_found(base_url + path, method)
            self.assertEqual(self.fetch(base_url + "alias.css")[0], b"a {}")
            self.assertEqual(self.fetch(base_url + "pages/")[0], b"a {}")


class ServedPathTest(temp_tree.TempTreeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.site = self.root / "site"
        self.write("site/src/index.html", "<p>i</p>")
        (self.site / "pages").mkdir()

    def link(self, path: pathlib.Path, target: str) -> pathlib.Path:
        path.symlink_to(target)
        return path

    def test_symlinked_page_keeps_its_own_path(self) -> None:
        page = self.link(self.site / "pages/index.html", "../src/index.html")
        self.assertEqual(
            design_render.page_url("http://h/", self.site, page),
            "http://h/pages/index.html",
        )

    def test_root_named_through_symlink(self) -> None:
        root = self.link(self.root / "alias", "site")
        for page in (root / "src/index.html", self.site / "src/index.html"):
            with self.subTest(page=page):
                self.assertEqual(
                    design_render.served_path(root, page), "src/index.html"
                )

    def test_page_named_through_symlinked_ancestor(self) -> None:
        alias = self.link(self.root / "alias", "site")
        self.assertEqual(
            design_render.served_path(self.site, alias / "src/index.html"),
            "src/index.html",
        )

    def test_relative_paths(self) -> None:
        page = self.link(self.site / "pages/index.html", "../src/index.html")
        self.assertEqual(
            design_render.served_path(
                pathlib.Path(os.path.relpath(self.site)),
                pathlib.Path(os.path.relpath(page)),
            ),
            "pages/index.html",
        )

    def test_outside_root_refused(self) -> None:
        self.write("outside.html", "<p>o</p>")
        cases = {
            "dot-dot": self.site / "pages/../../outside.html",
            "link to inside": self.link(self.root / "link.html", "site/src/index.html"),
        }
        for name, page in cases.items():
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(ValueError, "not inside the served root"),
            ):
                design_render.served_path(self.site, page)


class DumpDomTest(FakeChromiumTestCase):
    def time_out_once_ready(self) -> None:
        """Start each Chromium's timeout only once it has started its writer or exited.

        Waiting before the real timeout begins means it cannot fire before the fake
        records its writer, however loaded the machine is.
        """
        communicate = subprocess.Popen.communicate

        def after_ready(
            process: subprocess.Popen, *args: object, **kwargs: object
        ) -> tuple:
            record = self.beside_fake(f"{process.pid}.writer")
            deadline = time.monotonic() + READY_TIMEOUT_S
            while not record.is_file() and process.poll() is None:
                if time.monotonic() > deadline:
                    self.fail(
                        f"the fake neither started its writer nor exited within "
                        f"{READY_TIMEOUT_S}s"
                    )
                time.sleep(0.01)
            return communicate(process, *args, **kwargs)

        patcher = unittest.mock.patch.object(
            subprocess.Popen, "communicate", after_ready
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def assert_writer_gone(self) -> None:
        records = list((self.root / "bin").glob("*.writer"))
        self.assertEqual(len(records), 1, "the fake did not record one writer")
        pid = int(records[0].read_text(encoding="utf-8"))
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_passes_flags_and_returns_stdout(self) -> None:
        chromium = self.fake_chromium(
            """
            arguments = sys.argv[1:]
            profile = next(a for a in arguments if a.startswith("--user-data-dir="))
            record = {"arguments": arguments,
                      "profile_exists": os.path.isdir(profile.split("=", 1)[1])}
            pathlib.Path(sys.argv[0]).with_name("record.json").write_text(
                json.dumps(record), encoding="utf-8")
            sys.stdout.write("<html>dom</html>")
            """
        )
        dom = design_render.dump_dom(
            "http://x/p.html", chromium=chromium, budget_ms=1234
        )
        self.assertEqual(dom, "<html>dom</html>")
        record = json.loads(self.beside_fake("record.json").read_text(encoding="utf-8"))
        self.assertTrue(record["profile_exists"])
        arguments = record["arguments"]
        self.assertEqual(
            arguments[:3], ["--headless", "--no-sandbox", "--disable-dev-shm-usage"]
        )
        self.assertEqual(
            arguments[4:],
            ["--virtual-time-budget=1234", "--dump-dom", "http://x/p.html"],
        )
        profile = arguments[3].split("=", 1)[1]
        self.assertFalse(pathlib.Path(profile).exists())

    def test_non_zero_exit(self) -> None:
        chromium = self.fake_chromium("sys.stderr.write('crashed\\n')\nsys.exit(3)\n")
        with self.assertRaisesRegex(design_render.RenderError, "exited 3 .*crashed"):
            design_render.dump_dom("http://x/", chromium=chromium)

    def test_non_zero_exit_without_stderr(self) -> None:
        chromium = self.fake_chromium("sys.exit(4)\n")
        with self.assertRaisesRegex(design_render.RenderError, "no output on stderr"):
            design_render.dump_dom("http://x/", chromium=chromium)

    def test_missing_executable(self) -> None:
        with self.assertRaisesRegex(design_render.RenderError, "cannot run"):
            design_render.dump_dom("http://x/", chromium=str(self.root / "none"))

    def test_timeout_kills_the_whole_group(self) -> None:
        chromium = self.fake_chromium(SPAWN_PROFILE_WRITER + "time.sleep(60)\n")
        self.time_out_once_ready()
        with self.assertRaisesRegex(design_render.RenderError, "within 0.5s"):
            design_render.dump_dom("http://x/", chromium=chromium, timeout_s=0.5)
        self.assert_writer_gone()

    def test_kills_children_left_after_exit(self) -> None:
        chromium = self.fake_chromium(
            SPAWN_PROFILE_WRITER + f"sys.stdout.write({CLEAN_DOM!r})\n"
        )
        dom = design_render.dump_dom("http://x/", chromium=chromium)
        self.assertEqual(dom, CLEAN_DOM)
        self.assert_writer_gone()

    def test_group_surviving_sigkill_fails(self) -> None:
        killpg = os.killpg

        def never_empty(pgid: int, number: int) -> None:
            if number:
                killpg(pgid, number)

        chromium = self.printing_chromium(CLEAN_DOM)
        with (
            unittest.mock.patch.object(design_render, "GROUP_EXIT_TIMEOUT_S", 0),
            unittest.mock.patch.object(
                design_render.os, "killpg", side_effect=never_empty
            ) as patched,
            self.assertRaisesRegex(design_render.RenderError, "survived SIGKILL"),
        ):
            design_render.dump_dom("http://x/", chromium=chromium)
        self.assertEqual(patched.call_args_list[0].args[1], signal.SIGKILL)

    def test_leader_surviving_sigkill_fails(self) -> None:
        # Not an int, so a real killpg would raise TypeError rather than signal.
        pid = object()
        process = unittest.mock.Mock(pid=pid)
        process.wait.side_effect = subprocess.TimeoutExpired("chromium", 0)
        with (
            unittest.mock.patch.object(design_render.os, "killpg") as patched,
            self.assertRaisesRegex(
                design_render.RenderError, "survived SIGKILL"
            ) as raised,
        ):
            design_render._end_group(process, "chromium")
        self.assertIsInstance(raised.exception.__cause__, subprocess.TimeoutExpired)
        patched.assert_called_once_with(pid, signal.SIGKILL)
        timeout = process.wait.call_args.kwargs["timeout"]
        self.assertGreater(timeout, 0)
        self.assertLessEqual(timeout, design_render.GROUP_EXIT_TIMEOUT_S)


class PrintPdfTest(FakeChromiumTestCase):
    def test_returns_the_pdf_without_header_and_footer(self) -> None:
        chromium = self.fake_chromium(
            """
            assert "--no-pdf-header-footer" in sys.argv
            out = next(a for a in sys.argv if a.startswith("--print-to-pdf="))
            pathlib.Path(out.split("=", 1)[1]).write_bytes(b"%PDF-1.4 fake")
            """
        )
        pdf = design_render.print_pdf("http://x/p.html", chromium=chromium)
        self.assertEqual(pdf, b"%PDF-1.4 fake")

    def test_no_pdf_written(self) -> None:
        chromium = self.fake_chromium("pass\n")
        with self.assertRaisesRegex(design_render.RenderError, "printed no PDF"):
            design_render.print_pdf("http://x/", chromium=chromium)


class SheetCountTest(unittest.TestCase):
    def test_counts_page_objects_not_the_page_tree(self) -> None:
        pdf = b"<< /Type /Pages /Kids [] >> << /Type /Page >> << /Type/Page/X >>"
        self.assertEqual(design_render.sheet_count(pdf), 2)


class RenderTest(LoopbackTestCase):
    def test_render_through_server(self) -> None:
        page = self.write("p.html", "<html><head></head><body><b>x</b></body></html>")
        chromium = self.fake_chromium(
            f"""
            page = urllib.request.urlopen(sys.argv[-1]).read().decode()
            assert {design_render.CAPTURE_SCRIPT!r} in page
            sys.stdout.write(page.replace("<html>", '<html data-render-errors="[]">'))
            """
        )
        result = design_render.render(self.root, page, chromium=chromium)
        self.assertEqual(result.errors, [])
        self.assertIn("<b>x</b>", result.dom)
        self.assertTrue(result.url.endswith("/p.html"))


class RealChromiumTest(temp_tree.TempTreeTestCase):
    def render(self, body: str, head: str = "") -> design_render.Render:
        page = self.write(
            "page.html",
            '<!DOCTYPE html>\n<html><head><meta charset="utf-8">'
            f"{head}</head><body>{body}</body></html>\n",
        )
        return design_render.render(self.root, page)

    def kinds(self, result: design_render.Render) -> list[str]:
        return [entry["kind"] for entry in result.errors]

    def test_clean_page_with_script_built_dom(self) -> None:
        self.write("ok.css", "body { color: black }")
        result = self.render(
            "<div id=out></div><script>"
            "document.getElementById('out').innerHTML = '<i class=chip>1</i>';"
            "</script>",
            head='<link rel="stylesheet" href="ok.css">',
        )
        self.assertEqual(result.errors, [])
        self.assertIn('<i class="chip">1</i>', result.dom)

    def test_failed_loads(self) -> None:
        result = self.render(
            '<img src="missing.png">',
            head='<link rel="stylesheet" href="/missing.css">'
            '<script src="missing.js"></script>',
        )
        self.assertEqual(self.kinds(result), ["resource"] * 3)
        self.assertEqual(
            sorted(entry["tag"] for entry in result.errors), ["img", "link", "script"]
        )

    def test_failed_loads_started_from_css(self) -> None:
        cases = {
            "font": "@font-face { font-family: f; src: url(missing.woff2) }"
            " body { font-family: f }",
            "import": "@import url(missing.css);",
        }
        for name, css in cases.items():
            with self.subTest(name=name):
                result = self.render("<p>text</p>", head=f"<style>{css}</style>")
                self.assertEqual(self.kinds(result), ["response"], result.errors)
                entry = result.errors[0]
                self.assertEqual((entry["initiator"], entry["status"]), ("css", 404))
                self.assertRegex(entry["url"], r"^http://127\.0\.0\.1:\d+/missing\.")

    def test_failed_import_in_a_linked_stylesheet(self) -> None:
        self.write("linked.css", "@import url(missing.css);")
        result = self.render(
            "<p>text</p>", head='<link rel="stylesheet" href="linked.css">'
        )
        self.assertEqual(
            sorted(
                (entry["kind"], entry["url"].rsplit("/", 1)[1])
                for entry in result.errors
            ),
            [("resource", "linked.css"), ("response", "missing.css")],
        )

    def test_clean_page_with_loads_started_from_css(self) -> None:
        self.write(
            "dot.svg", '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'
        )
        self.write("imported.css", "p { color: black }")
        result = self.render(
            "<p>text</p>",
            head="<style>@import url(imported.css);"
            " body { background-image: url(dot.svg) }</style>",
        )
        self.assertEqual(result.errors, [])

    def test_failed_fetch_is_left_to_the_script(self) -> None:
        result = self.render(
            "<script>fetch('missing.json').then(function (r) {"
            " document.body.dataset.status = r.status; });</script>"
        )
        self.assertEqual(result.errors, [])
        self.assertIn('data-status="404"', result.dom)

    def test_missing_icons_are_not_reported(self) -> None:
        for head in ("", '<link rel="shortcut icon" href="i.ico">'):
            with self.subTest(head=head):
                self.assertEqual(self.render("<p>x</p>", head=head).errors, [])

    def test_script_errors(self) -> None:
        cases = {
            "error": "throw new Error('boom');",
            "unhandledrejection": "Promise.reject(new Error('boom'));",
            "console.error": "console.error('boom', {a: 1});",
        }
        for kind, script in cases.items():
            with self.subTest(kind=kind):
                result = self.render(f"<script>{script}</script>")
                self.assertEqual(self.kinds(result), [kind])
                self.assertIn("boom", result.errors[0]["message"])

    def test_screenshot_of_an_svg(self) -> None:
        svg = self.write(
            "a.svg",
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 4 2">'
            '<rect width="4" height="2" fill="#123456"/></svg>\n',
        )
        png = design_render.screenshot(svg.as_uri(), 40, 20)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        # IHDR, the first chunk, opens with the width and height.
        self.assertEqual(png[16:24], (40).to_bytes(4) + (20).to_bytes(4))
