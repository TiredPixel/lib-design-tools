"""A throwaway repository taking this one, for the runners in bin/ to run in.

Its lib/design-tools links to this checkout, and each runner runs as
lib/design-tools/bin/RUNNER, as make runs it, with the settings make passes in set to
common.mk's defaults.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import textwrap

import temp_tree
from child import WAIT_S

ROOT = pathlib.Path(__file__).resolve().parents[1]

# common.mk's defaults for the settings the image reads.
MAKE_ENV = {"DOCX_ROOTS": "docs", "DOTX_OUT": "dist", "DOTX_SOURCES": "src/*.dotx.yml"}

SETTINGS_HEAD = "# shellcheck shell=bash\n"
# What precedes each assignment bin/settings makes for the runners alone.
READ_BY_RUNNERS = "# shellcheck disable=SC2034 # Read by the runners.\n"

# Sources runner/core as a runner beside bin/settings does, then runs what follows.
PROBE = """
set -Eeuo pipefail
shopt -s inherit_errexit failglob
source lib/design-tools/lib/shell-common/runner/core
"""

# Each set bin/settings may offer, lib-shell-common's included, printed as the set's
# name, a tab and a path, a line each.
SETS = """
for set in shell docker compose make yaml yaml_unsorted json toml md dotenv python \\
    js css html svg xml references render workflow; do
    if defines "${set}_files"; then
        collect files --may-be-empty "${set}_files"
        for f in "${files[@]}"; do
            printf '%s\\t%s\\n' "$set" "$f"
        done
    fi
done
"""


class ConsumerTestCase(temp_tree.TempTreeTestCase):
    def setUp(self) -> None:
        super().setUp()
        (self.root / "lib").mkdir()
        (self.root / "lib" / "design-tools").symlink_to(ROOT)

    def write(self, name: str, content: str | bytes) -> pathlib.Path:
        """Write NAME, its text dedented."""
        if isinstance(content, str):
            content = textwrap.dedent(content).lstrip()
        return super().write(name, content)

    def mountinfo(self, *mounts: tuple[str, str]) -> str:
        """The path of a mountinfo file mounting each (PATH, OPTIONS).

        It holds the container's root mount, then each PATH from the root, as
        /proc/self/mountinfo lays one out.
        """
        root = self.root.resolve()
        lines = ["1 0 0:1 / / rw,relatime - overlay overlay rw\n"]
        for path, options in mounts:
            point = str(root / path).replace("\\", "\\134").replace(" ", "\\040")
            lines.append(f"2 1 0:2 / {point} {options},relatime - ext4 /dev/root rw\n")
        return str(self.write(".mountinfo", "".join(lines)))

    def settings(self, text: str) -> None:
        """Write the repository's own bin/settings, holding TEXT."""
        self.write("bin/settings", SETTINGS_HEAD + textwrap.dedent(text).lstrip())

    def run_bin(
        self, runner: str, *args: str, **env: str | None
    ) -> subprocess.CompletedProcess[str]:
        """lib/design-tools/bin/RUNNER on ARGS."""
        return self.run_command(f"lib/design-tools/bin/{runner}", *args, **env)

    def probe(self, script: str, **env: str | None) -> str:
        """What SCRIPT prints, run with bin/settings sourced as a runner sources it."""
        result = self.run_command(
            "bash", "-c", PROBE + script, "lib/design-tools/bin/probe", **env
        )
        if result.returncode:
            self.fail(result.stderr)
        return result.stdout

    def sets(self, **env: str | None) -> dict[str, list[str]]:
        """Each set bin/settings defines, with its files."""
        sets: dict[str, list[str]] = {}
        for line in self.probe(SETS, **env).splitlines():
            name, path = line.split("\t")
            sets.setdefault(name, []).append(path)
        return sets

    def run_command(
        self, *command: str, **env: str | None
    ) -> subprocess.CompletedProcess[str]:
        """COMMAND, run from the root with make's settings and ENV, a None unsetting.

        Without the caller's PYTEST_ADDOPTS, so a nested pytest reads only the options
        the runner gives it, and with two workers, so its -n auto starts few.
        """
        environ = {k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"}
        environ |= {"PYTEST_XDIST_AUTO_NUM_WORKERS": "2", **MAKE_ENV}
        for name, value in env.items():
            if value is None:
                environ.pop(name, None)
            else:
                environ[name] = value
        return subprocess.run(
            command,
            cwd=self.root,
            env=environ,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=WAIT_S,
        )
