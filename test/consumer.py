"""A fabricated repository taking this one, for the runners in bin/ to run in.

Its lib/design-tools links to this checkout, its bin/ links to the runners through
it, and its bin/settings sources the design layer, as a repository taking this one
has them.
"""

from __future__ import annotations

import pathlib

import temp_tree

ROOT = pathlib.Path(__file__).resolve().parents[1]

SETTINGS = "# shellcheck shell=bash\nsource lib/design-tools/bin/layer\n"


class ConsumerTestCase(temp_tree.TempTreeTestCase):
    # The runners in bin/ the repository links to, each by name.
    RUNNERS: tuple[str, ...] = ()

    def setUp(self) -> None:
        super().setUp()
        (self.root / "lib").mkdir()
        (self.root / "lib" / "design-tools").symlink_to(ROOT)
        (self.root / "bin").mkdir()
        for runner in self.RUNNERS:
            (self.root / "bin" / runner).symlink_to(f"../lib/design-tools/bin/{runner}")

    def settings(self, text: str) -> None:
        """Write bin/settings, sourcing the design layer, then TEXT."""
        self.write("bin/settings", SETTINGS + text)
