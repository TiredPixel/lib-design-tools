"""tools/render-check, with a fake Chromium except in ``RealChromiumTest``."""

import re
import tempfile

import command_line
import temp_tree
import tools_loader
from fake_chromium import CLEAN_DOM, FakeChromiumTestCase, errors_dom

render_check = tools_loader.load("render-check")


class RenderCheckTest(FakeChromiumTestCase):
    def run_main(self, *arguments: str) -> tuple[int, str]:
        return command_line.run_main(render_check.main, *arguments)

    def run_usage_error(self, *arguments: str) -> str:
        return command_line.usage_error(
            self, render_check.main, "render-check", *arguments
        )

    def test_clean_pages(self) -> None:
        self.write("a.html", "<p>a</p>")
        self.write("b/c.html", "<p>c</p>")
        chromium = self.printing_chromium(CLEAN_DOM)
        status, output = self.run_main(
            "--root",
            str(self.root),
            "--error-marker",
            ".load-error",
            "--chromium",
            chromium,
            str(self.root / "a.html"),
            str(self.root / "b/c.html"),
        )
        self.assertEqual(status, 0)
        self.assertEqual(output, "render-check: checked 2 page(s): 0 problem(s)\n")

    def test_captured_errors_fail(self) -> None:
        page = self.write("a.html", "<p>a</p>")
        entries = [
            {"kind": "resource", "tag": "link", "url": "http://h/x.css"},
            {"kind": "unhandledrejection", "message": "nope"},
        ]
        chromium = self.printing_chromium(errors_dom(entries))
        status, output = self.run_main(
            "--root", str(self.root), "--chromium", chromium, str(page)
        )
        self.assertEqual(status, 1)
        self.assertEqual(
            output,
            f"render-check: {page}: failed to load <link> http://h/x.css\n"
            f"render-check: {page}: unhandledrejection: nope\n"
            "render-check: checked 1 page(s): 2 problem(s)\n",
        )

    def test_error_marker_fails(self) -> None:
        page = self.write("a.html", "<p>a</p>")
        dom = errors_dom([], '\n<div class="chip load-error">x</div>')
        chromium = self.printing_chromium(dom)
        status, output = self.run_main(
            "--root",
            str(self.root),
            "--error-marker",
            ".load-error",
            "--chromium",
            chromium,
            str(page),
        )
        self.assertEqual(status, 1)
        self.assertIn(
            f"render-check: {page}: rendered <div> matching .load-error "
            "(rendered DOM line 2)\n",
            output,
        )

    def test_missing_icon_fails(self) -> None:
        page = self.write("a.html", "<p>a</p>")
        self.write("here.ico", "")
        dom = errors_dom(
            [], '<link rel="icon" href="here.ico"><link rel="icon" href="gone.ico">'
        )
        chromium = self.printing_chromium(dom)
        status, output = self.run_main(
            "--root", str(self.root), "--chromium", chromium, str(page)
        )
        self.assertEqual(status, 1)
        self.assertRegex(
            output,
            "^"
            + re.escape(f"render-check: {page}: failed to load icon http://127.0.0.1:")
            + r"\d+"
            + re.escape(
                "/gone.ico (HTTP 404)\nrender-check: checked 1 page(s): 1 problem(s)\n"
            )
            + "$",
        )

    def test_marker_ignored_without_option(self) -> None:
        page = self.write("a.html", "<p>a</p>")
        chromium = self.printing_chromium(errors_dom([], '<i class="load-error">'))
        status, _ = self.run_main(
            "--root", str(self.root), "--chromium", chromium, str(page)
        )
        self.assertEqual(status, 0)

    def test_missing_capture_fails_page(self) -> None:
        page = self.write("a.html", "<p>a</p>")
        chromium = self.printing_chromium("<html><body></body></html>")
        status, output = self.run_main(
            "--root", str(self.root), "--chromium", chromium, str(page)
        )
        self.assertEqual(status, 1)
        self.assertIn("capture script did not run", output)

    def test_timeout_fails_the_page_and_checks_the_rest(self) -> None:
        hangs = self.write("hangs.html", "<p>h</p>")
        clean = self.write("clean.html", "<p>c</p>")
        chromium = self.fake_chromium(
            'if sys.argv[-1].endswith("/hangs.html"):\n'
            "    time.sleep(60)\n"
            f"sys.stdout.write({CLEAN_DOM!r})\n"
        )
        status, output = self.run_main(
            "--root",
            str(self.root),
            "--chromium",
            chromium,
            "--timeout-s",
            "0.5",
            "--budget-ms",
            "100",
            str(hangs),
            str(clean),
        )
        self.assertEqual(status, 1)
        self.assertRegex(
            output,
            "^"
            + re.escape(
                f"render-check: {hangs}: {chromium} did not finish http://127.0.0.1:"
            )
            + r"\d+"
            + re.escape(
                "/hangs.html within 0.5s\n"
                "render-check: checked 2 page(s): 1 problem(s)\n"
            )
            + "$",
        )

    def test_usage_errors(self) -> None:
        page = self.write("a.html", "<p>a</p>")
        outside = self.enterContext(tempfile.NamedTemporaryFile(suffix=".html"))
        chromium = self.printing_chromium(CLEAN_DOM)
        root = str(self.root)
        valid = ("--root", root, "--chromium", chromium, str(page))
        cases = [
            ("unsupported selector", ["--error-marker", "div"]),
            ("is not a directory", ["--root", str(page)]),
            ("is not a file", [str(self.root / "missing.html")]),
            ("is not inside --root", [outside.name]),
        ]
        for message, arguments in cases:
            with self.subTest(arguments=arguments):
                self.assertIn(message, self.run_usage_error(*valid, *arguments))

    def test_help_opens_with_usage(self) -> None:
        output = command_line.help_text(self, render_check.main)
        self.assertTrue(output.startswith("Usage: render-check "))

    def test_runs_as_a_command(self) -> None:
        page = self.write("a.html", "<p>a</p>")
        chromium = self.printing_chromium(CLEAN_DOM)
        result = command_line.run_command(
            "render-check", "--root", str(self.root), "--chromium", chromium, str(page)
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stderr, "render-check: checked 1 page(s): 0 problem(s)\n"
        )


class RealChromiumTest(temp_tree.TempTreeTestCase):
    def test_error_marker(self) -> None:
        page = self.write("m.html", '<html><body><p class="load-error">x</p>')
        status, output = command_line.run_main(
            render_check.main,
            *("--root", str(self.root), "--error-marker", ".load-error", str(page)),
        )
        self.assertEqual(status, 1)
        self.assertIn("matching .load-error", output)
