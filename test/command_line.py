"""A tool's command line, run through its entry point in process or as a command."""

from __future__ import annotations

import contextlib
import io
import re
import subprocess
import unittest
from collections.abc import Callable

import tools_loader
from child import WAIT_S

Entry = Callable[[list[str]], object]


def run_main(entry: Callable[[list[str]], int], *arguments: str) -> tuple[int, str]:
    """ENTRY's status on ARGUMENTS, and what it wrote to stderr."""
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        status = entry(list(arguments))
    return status, stderr.getvalue()


def usage_error(
    case: unittest.TestCase, entry: Entry, prog: str, *arguments: str
) -> str:
    """What ENTRY wrote to stderr, asserted an argparse usage error from PROG."""
    stderr = io.StringIO()
    with (
        contextlib.redirect_stderr(stderr),
        case.assertRaises(SystemExit) as caught,
    ):
        entry(list(arguments))
    case.assertEqual(caught.exception.code, 2)
    output = stderr.getvalue()
    name = re.escape(prog)
    case.assertRegex(output, rf"\AUsage: {name} .*\n(.*\n)*{name}: error: .+\n\Z")
    return output


def help_text(case: unittest.TestCase, entry: Entry) -> str:
    """What ENTRY wrote to stdout given --help, asserted to exit 0."""
    stdout = io.StringIO()
    with (
        contextlib.redirect_stdout(stdout),
        case.assertRaises(SystemExit) as caught,
    ):
        entry(["--help"])
    case.assertEqual(caught.exception.code, 0)
    return stdout.getvalue()


def run_command(name: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    """tools/NAME run as a command on ARGUMENTS, its output captured as text."""
    return subprocess.run(
        [str(tools_loader.TOOLS / name), *arguments],
        capture_output=True,
        text=True,
        check=False,
        timeout=WAIT_S,
    )
