"""A test case with executables standing in for Chromium."""

import html
import json
import pathlib
import sys
import textwrap

import temp_tree

CLEAN_DOM = '<html data-render-errors="[]"><head></head><body></body></html>'


def errors_dom(entries: list, body: str = "") -> str:
    value = html.escape(json.dumps(entries), quote=True)
    return f'<html data-render-errors="{value}"><body>{body}</body></html>'


class FakeChromiumTestCase(temp_tree.TempTreeTestCase):
    def beside_fake(self, name: str) -> pathlib.Path:
        return self.root / "bin" / name

    def fake_chromium(self, body: str) -> str:
        """Write an executable running the Python ``body``; return its path."""
        path = self.beside_fake("fake-chromium")
        path.parent.mkdir(exist_ok=True)
        path.write_text(
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys, time, urllib.request\n"
            + textwrap.dedent(body),
            encoding="utf-8",
        )
        path.chmod(0o755)
        return str(path)

    def printing_chromium(self, dom: str) -> str:
        return self.fake_chromium(f"sys.stdout.write({dom!r})\n")
