"""The runners in bin/, run as another repository runs them.

They run from the root of a fabricated repository whose lib/design-tools links to this
one, whose bin/ links to the runners through it, and whose bin/settings sources the
design layer, as a repository taking this one has them.
"""

import os
import pathlib
import socket
import subprocess
import textwrap
import time
import unittest.mock
import urllib.request

import consumer
from child import WAIT_S

LINKED_RUNNERS = ("format", "lint", "test", "preview")

UNFORMATTED_SVG = '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>\n'
FORMATTED_SVG = '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0" /></svg>\n'
# Laid out as an office application might write a part, which no formatter would
# leave alone: CRLF, a doubled space, single quotes and no final newline.
OOXML_PART = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
    "<w:document xmlns:w=\"u\"  w:a='1'><w:body/></w:document>"
)
MALFORMED_XML = "<a><b></a>\n"
# Every lint and format run takes the workflows, so each tree holds one.
WORKFLOW = (
    "---\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo a\n"
    '"on": push\n'
)
WORKFLOW_LINES = (
    "lint: checking 1 sorted YAML file(s)",
    "lint: checking 1 YAML file(s) with yamllint",
    "lint: checking 1 workflow(s)",
    "format: formatting 1 sorted YAML file(s)",
)

PASSING_TEST = (
    "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_a(self):\n"
    "        pass\n"
)
SKIPPING_TEST = (
    "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_a(self):\n"
    "        self.skipTest('missing')\n"
)


# What runner/format-host sets alongside its binds, which bin/format refuses to run
# without; the fabricated repositories here are the tree itself, so need no bind.
MOUNTED = {"FORMAT_MOUNTS": "1"}


class Repository(consumer.ConsumerTestCase):
    RUNNERS = LINKED_RUNNERS

    def setUp(self):
        super().setUp()
        self.write(".github/workflows/a.yml", WORKFLOW)

    def write(self, name, text):
        if isinstance(text, str):
            text = textwrap.dedent(text).lstrip()
        return super().write(name, text)

    def run_bin(self, runner, *args, env=None):
        # Without the caller's PYTEST_ADDOPTS, so a nested pytest reads only the
        # options the runner gives it.
        inherited = {k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"}
        return subprocess.run(
            [f"bin/{runner}", *args],
            cwd=self.root,
            env={**inherited, **MOUNTED, **(env or {})},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=WAIT_S,
        )

    def assertPasses(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def assertFails(self, result, message):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(message, result.stdout + result.stderr)

    def runner_lines(self, result):
        """The runners' own lines, each pass announcing itself on stderr.

        Those of the workflow passes every run makes are left out.
        """
        return [
            line
            for line in result.stderr.splitlines()
            if line.startswith(("format: ", "lint: ", "test: "))
            and line not in WORKFLOW_LINES
        ]


class DesignPassTest(Repository):
    """The passes the design layer adds."""

    def test_svg(self):
        self.settings("svg_files() { printf '%s\\0' a.svg; }\n")
        self.write("a.svg", UNFORMATTED_SVG)
        self.assertFails(self.run_bin("lint"), "lint: failed: prettier-svg")
        result = self.run_bin("format")
        self.assertPasses(result)
        self.assertEqual(
            self.runner_lines(result), ["format: formatting 1 SVG file(s)"]
        )
        self.assertEqual((self.root / "a.svg").read_text(), FORMATTED_SVG)
        result = self.run_bin("lint")
        self.assertPasses(result)
        self.assertEqual(self.runner_lines(result), ["lint: checking 1 SVG file(s)"])

    def test_svg_that_does_not_parse_fails_the_lint(self):
        self.settings("svg_files() { printf '%s\\0' a.svg; }\n")
        self.write("a.svg", "<svg><path\n")
        self.assertFails(self.run_bin("lint"), "a.svg: SyntaxError")

    def test_palette(self):
        self.settings(
            "palette_args() {\n"
            "    printf '%s\\0' p.yml --prefix x --json p.json --css p.css\n"
            "}\n"
        )
        self.write("p.yml", 'a: "#000000"\n')
        result = self.run_bin("format")
        self.assertPasses(result)
        self.assertEqual(
            self.runner_lines(result), ["format: running palette-generate"]
        )
        self.assertIn("--x-a: #000000;", (self.root / "p.css").read_text())
        result = self.run_bin("lint")
        self.assertPasses(result)
        checking = "lint: running palette-generate --check"
        self.assertEqual(self.runner_lines(result), [checking])
        self.write("p.yml", 'a: "#FFFFFF"\n')
        result = self.run_bin("lint")
        self.assertFails(
            result, "palette-generate: p.json or p.css is stale against p.yml"
        )
        self.assertEqual(
            self.runner_lines(result), [checking, "lint: failed: palette-generate"]
        )

    def test_palette_lint_passes_palette_generate_s_own_failure(self):
        # Neither is staleness, so lint adds no word of its own to the tool's.
        for args, message in (
            (
                "gone.yml --prefix x --json p.json --css p.css",
                "palette-generate: gone.yml: no such file",
            ),
            ("p.yml --bogus", "Usage: palette-generate"),
        ):
            with self.subTest(args=args):
                self.settings(f"palette_args() {{ printf '%s\\0' {args}; }}\n")
                result = self.run_bin("lint")
                self.assertFails(result, message)
                self.assertNotIn("stale", result.stderr)

    def test_references(self):
        self.settings(
            "references_args() {\n    printf '%s\\0' --no-external --root . a.html\n}\n"
        )
        self.write("a.html", '<link rel="stylesheet" href="gone.css">\n')
        self.assertFails(self.run_bin("lint"), "gone.css")
        self.write("gone.css", "a {}\n")
        self.assertPasses(self.run_bin("lint"))

    def test_render(self):
        self.settings("render_args() { printf '%s\\0' --root . a.html; }\n")
        self.write("a.html", "<!doctype html>\n<script>missing();</script>\n")
        self.assertFails(self.run_bin("lint"), "a.html")
        self.write("a.html", "<!doctype html>\n<p>a</p>\n")
        result = self.run_bin("lint")
        self.assertPasses(result)
        self.assertEqual(self.runner_lines(result), ["lint: running render-check"])

    def test_ooxml(self):
        self.settings("ooxml_args() { printf '%s\\0' gone.dotx; }\n")
        result = self.run_bin("lint")
        self.assertFails(result, "lint: failed: ooxml-check")
        self.assertEqual(
            self.runner_lines(result),
            ["lint: running ooxml-check", "lint: failed: ooxml-check"],
        )

    def test_lint_only_xml_is_checked_and_never_rewritten(self):
        self.settings("xml_lint_files() { printf '%s\\0' a.xml; }\n")
        for text, message in (
            (OOXML_PART, None),
            (MALFORMED_XML, "a.xml:1:8: mismatched tag"),
            ('<a xmlns:x="u"><y:b/></a>\n', "a.xml:1:15: unbound prefix"),
        ):
            with self.subTest(message=message):
                self.write("a.xml", text.encode())
                result = self.run_bin("lint")
                if message is None:
                    self.assertPasses(result)
                else:
                    self.assertFails(result, message)
                self.assertEqual(
                    self.runner_lines(result)[0],
                    "lint: checking 1 lint-only XML file(s)",
                )
                result = self.run_bin("format")
                self.assertPasses(result)
                self.assertEqual(self.runner_lines(result), [])
                # As bytes, since reading text would fold the CRLF.
                self.assertEqual((self.root / "a.xml").read_bytes(), text.encode())

    def test_lint_only_xml_reports_every_failing_file(self):
        self.settings("xml_lint_files() { printf '%s\\0' a.xml b.xml c.xml; }\n")
        self.write("a.xml", MALFORMED_XML)
        self.write("b.xml", OOXML_PART.encode())
        self.write("c.xml", "<a>\n")
        result = self.run_bin("lint")
        self.assertFails(result, "a.xml:1:8: mismatched tag")
        self.assertIn("c.xml:2:0: no element found", result.stdout + result.stderr)
        self.assertNotIn("b.xml", result.stdout + result.stderr)


class GateTest(Repository):
    def test_named_tests_skip_the_lint_and_reach_the_tools(self):
        self.settings(
            "pytest_args() { printf '%s\\0' --no-skips; }\n"
            "references_args() { printf '%s\\0' --root . gone.html; }\n"
        )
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
        self.write("test/helper.py", "OK = True\n")
        self.write("pytest.ini", "[pytest]\npythonpath = test\n")
        result = self.run_bin("test", "test/test_a.py")
        self.assertPasses(result)
        self.assertEqual(self.runner_lines(result), ["test: running pytest"])
        self.assertIn("1 passed", result.stdout)

    def test_the_whole_gate_lints_first(self):
        self.write("a.html", "<p>a</p>\n")
        self.settings(
            "pytest_args() { printf '%s\\0' --no-skips; }\n"
            "references_args() { printf '%s\\0' --root . a.html; }\n"
        )
        self.write("test/test_a.py", PASSING_TEST)
        # Confined, since pytest given no path would also collect lib/design-tools.
        self.write("pytest.ini", "[pytest]\ntestpaths = test\n")
        result = self.run_bin("test")
        self.assertPasses(result)
        self.assertEqual(
            self.runner_lines(result),
            ["lint: running references-check", "test: running pytest"],
        )

    def test_a_failing_lint_ends_the_gate(self):
        self.settings(
            "pytest_args() { :; }\n"
            "references_args() { printf '%s\\0' --root . gone.html; }\n"
        )
        self.write("test/test_a.py", PASSING_TEST)
        result = self.run_bin("test")
        self.assertFails(result, "lint: failed: references-check")
        self.assertNotIn("test: running pytest", result.stderr)

    def test_a_failing_test_fails_the_gate(self):
        self.settings("pytest_args() { :; }\n")
        self.write("test/test_a.py", PASSING_TEST.replace("pass", "self.fail('x')"))
        result = self.run_bin("test", "test/test_a.py")
        self.assertFails(result, "test: failed: python")

    def test_the_repository_s_own_pytest_configuration_applies(self):
        self.settings("pytest_args() { :; }\n")
        self.write("pytest.ini", "[pytest]\npython_files = check_*.py\n")
        self.write("test/check_a.py", PASSING_TEST)
        self.write("test/test_ignored.py", "raise SystemExit('collected')\n")
        result = self.run_bin("test")
        self.assertPasses(result)
        self.assertIn("1 passed", result.stdout)

    def test_a_skip_fails_only_with_no_skips(self):
        self.write("test/test_a.py", SKIPPING_TEST)
        self.settings("pytest_args() { :; }\n")
        self.assertPasses(self.run_bin("test", "test/test_a.py"))
        self.settings("pytest_args() { printf '%s\\0' --no-skips; }\n")
        self.assertFails(
            self.run_bin("test", "test/test_a.py"), "skipped, which --no-skips fails"
        )

    def test_naming_tests_without_pytest_args_fails(self):
        self.settings("")
        self.write("test/test_a.py", PASSING_TEST)
        self.assertFails(
            self.run_bin("test", "test/test_a.py"),
            "test: bin/settings: pytest_args is not set, so there are no tests to name",
        )


class PreviewTest(Repository):
    def test_refuses_an_argument(self):
        self.settings("")
        result = self.run_bin("preview", "a")
        self.assertEqual((result.returncode, result.stderr), (2, "Usage: preview\n"))

    def test_refuses_without_a_start(self):
        self.settings("")
        self.assertFails(
            self.run_bin("preview"), "preview: bin/settings: preview_start is not set"
        )
        self.settings("# shellcheck disable=SC2034\npreview_start=\n")
        self.assertFails(self.run_bin("preview"), "preview_start is not set")

    def test_refuses_a_start_written_as_a_function(self):
        self.settings("preview_start() { printf '%s\\0' /pages/; }\n")
        self.assertFails(
            self.run_bin("preview"),
            "preview: bin/settings: preview_start must be a variable, not a function",
        )

    def test_serves_every_address_and_redirects_to_the_start(self):
        # urlopen sends a request through the proxy http_proxy names unless no_proxy
        # matches its host, as a string, and no proxy can reach this loopback server.
        self.enterContext(unittest.mock.patch.dict(os.environ, {"no_proxy": "*"}))
        self.settings("# shellcheck disable=SC2034\npreview_start=/pages/\n")
        self.write("pages/index.html", "<p>page</p>")
        server = subprocess.Popen(
            ["bin/preview"],
            cwd=self.root,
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
            self.assertEqual(response.url, "http://127.0.0.1:8080/pages/")
            self.assertIn(b"page", response.read())
        # The test container has no network but loopback, so the wildcard bind is read
        # from the kernel's socket table: 0.0.0.0:8080, listening.
        table = pathlib.Path("/proc/net/tcp").read_text().splitlines()[1:]
        listening = {(line.split()[1], line.split()[3]) for line in table}
        self.assertIn(("00000000:1F90", "0A"), listening)
