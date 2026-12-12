"""bin/settings, as the runners source it in a repository taking this one."""

import consumer

# One file of each kind a default set takes, and some no set takes.
TREE = {
    "bin/run": "#!/usr/bin/env bash\n",
    "bin/conf": "# shellcheck shell=bash\n",
    "bin/tool": "#!/usr/bin/env python3\n",
    "bin/notes": "plain\n",
    "a.sh": "",
    "b.bash": "",
    "Dockerfile": "",
    "x/Dockerfile": "",
    "compose.yml": "",
    "docker-compose.yml": "",
    "x.compose.yml": "",
    "Makefile": "",
    "x.mk": "",
    "conf/a.yaml": "",
    ".github/dependabot.yml": "",
    ".github/workflows/ci.yml": "",
    ".github/workflows.new/ci.yml": "",
    "a.json": "",
    "package-lock.json": "",
    "src/palette/palette.yml": "",
    "src/palette/palette.json": "",
    "src/palette/palette.css": "",
    "a.toml": "",
    "README.md": "",
    ".env.example": "",
    "x.env.example": "",
    "a.py": "",
    "a.js": "",
    "a.mjs": "",
    "a.css": "",
    "a.html": "",
    "a.svg": "",
    "a.xml": "",
    "LICENSE": "",
}

DEFAULT_SETS = {
    "shell": ["./bin/conf", "./bin/run", "./a.sh", "./b.bash"],
    "docker": ["./Dockerfile", "./x/Dockerfile"],
    "compose": ["./compose.yml", "./docker-compose.yml", "./x.compose.yml"],
    "make": ["./Makefile", "./x.mk"],
    "yaml": [
        "./.github/dependabot.yml",
        "./compose.yml",
        "./conf/a.yaml",
        "./docker-compose.yml",
        "./src/palette/palette.yml",
        "./x.compose.yml",
    ],
    "json": ["./a.json"],
    "toml": ["./a.toml"],
    "md": ["./README.md"],
    "dotenv": ["./.env.example", "./x.env.example"],
    "python": ["./bin/tool", "./a.py"],
    "js": ["./a.js", "./a.mjs"],
    "css": ["./a.css"],
    "html": ["./a.html"],
    "svg": ["./a.svg"],
    "xml": ["./a.xml"],
    "references": ["./a.css", "./a.html"],
    "render": ["./a.html"],
    "workflow": [".github/workflows.new/ci.yml", ".github/workflows/ci.yml"],
}


class Repository(consumer.ConsumerTestCase):
    def tree(self, files):
        for name, text in files.items():
            self.write(name, text)


class SetsTest(Repository):
    def test_each_set_takes_the_files_of_its_kind(self):
        self.tree(TREE)
        (self.root / "link.sh").symlink_to("a.sh")
        self.write("lib/x/a.sh", "")
        self.assertEqual(self.sets(), DEFAULT_SETS)

    def test_a_set_finding_nothing_is_not_offered(self):
        self.assertEqual(self.sets(), {})

    def test_every_submodule_is_skipped(self):
        self.write(
            ".gitmodules",
            """
            [submodule "my sub"]
            \tpath = my sub
            \turl = https://example.com/a.git
            [submodule "b"]
            \tpath = ext/b
            \turl = https://example.com/b.git
            """,
        )
        self.tree({"my sub/a.sh": "", "ext/b/a.sh": "", "ext/a.sh": ""})
        self.assertEqual(self.sets()["shell"], ["./ext/a.sh"])

    def test_a_gitmodules_with_no_submodule_skips_only_lib(self):
        self.tree({".gitmodules": "", "a.sh": ""})
        self.assertEqual(self.sets()["shell"], ["./a.sh"])

    def test_skip_paths_takes_a_folder_and_a_glob(self):
        self.settings("skip_paths+=(vendor 'src/legacy/*.css')\n")
        self.tree({"vendor/a.css": "", "src/legacy/a.css": "", "src/a.css": ""})
        self.assertEqual(self.sets()["css"], ["./src/a.css"])

    def test_a_set_found_again(self):
        self.settings(
            r"docker_found() { found \( -name Dockerfile -o -name '*.Dockerfile' \); }"
        )
        self.tree({"Dockerfile": "", "x.Dockerfile": ""})
        self.assertEqual(self.sets()["docker"], ["./Dockerfile", "./x.Dockerfile"])

    def test_a_set_turned_off(self):
        self.settings("xml_found() { :; }\n")
        self.tree({"a.xml": "", "a.svg": ""})
        sets = self.sets()
        self.assertNotIn("xml", sets)
        self.assertEqual(sets["svg"], ["./a.svg"])

    def test_a_set_of_the_repository_own_replaces_the_default(self):
        self.settings("md_files() { printf '%s\\0' README.md; }\n")
        self.tree({"README.md": "", "docs/A.md": ""})
        self.assertEqual(self.sets()["md"], ["README.md"])

    def test_a_file_moved_to_another_set(self):
        self.settings(
            """
            skip_paths+=(conf/order.yml)
            yaml_unsorted_files() { printf '%s\\0' conf/order.yml; }
            """
        )
        self.tree({"conf/order.yml": "", "conf/a.yml": ""})
        sets = self.sets()
        self.assertEqual(sets["yaml"], ["./conf/a.yml"])
        self.assertEqual(sets["yaml_unsorted"], ["conf/order.yml"])

    def test_a_moved_palette_leaves_its_outputs_out(self):
        self.settings("palette=design/colours.yml\n")
        self.tree(
            {
                f"{name}.{kind}": ""
                for name in ("design/colours", "src/palette/palette")
                for kind in ("json", "css")
            }
        )
        sets = self.sets()
        self.assertEqual(sets["json"], ["./src/palette/palette.json"])
        self.assertEqual(sets["css"], ["./src/palette/palette.css"])

    def test_a_format_run_takes_only_the_read_write_mounts(self):
        self.settings("skip_paths+=(src/legacy)\n")
        self.tree(
            {
                name: ""
                for name in (
                    "Part 1/k.md",
                    "d.md",
                    "docs/a.md",
                    "e/f.md",
                    "g h/i.md",
                    "src/b.md",
                    "src/legacy/c.md",
                    "src/new/j.md",
                )
            }
        )
        mountinfo = self.mountinfo(
            ("Part 1", "rw"),
            ("docs", "rw"),
            ("e", "ro"),
            ("g h", "rw"),
            ("src", "rw"),
            ("src/legacy", "rw"),
            ("src/new", "rw"),
        )
        self.assertEqual(
            self.sets(DESIGN_MOUNTINFO=mountinfo)["md"],
            [
                "./Part 1/k.md",
                "./docs/a.md",
                "./g h/i.md",
                "./src/b.md",
                "./src/new/j.md",
            ],
        )

    def test_the_innermost_mount_decides_whether_a_file_is_taken(self):
        self.tree({"src/a.md": "", "src/vendor/b.md": "", "src/vendor/new/c.md": ""})
        mountinfo = self.mountinfo(
            ("src", "rw"), ("src/vendor", "ro"), ("src/vendor/new", "rw")
        )
        self.assertEqual(
            self.sets(DESIGN_MOUNTINFO=mountinfo)["md"],
            ["./src/a.md", "./src/vendor/new/c.md"],
        )

    def test_a_format_run_drops_each_set_s_files_outside_the_mounts(self):
        self.tree({".github/workflows/a.yml": "", "docs/b.md": ""})
        self.assertNotIn(
            "workflow", self.sets(DESIGN_MOUNTINFO=self.mountinfo(("docs", "rw")))
        )
        self.assertEqual(
            self.sets(DESIGN_MOUNTINFO=self.mountinfo((".github", "rw")))["workflow"],
            [".github/workflows/a.yml"],
        )

    def test_settings_reached_through_a_link(self):
        self.write("conf/settings", consumer.SETTINGS_HEAD + "skip_paths+=(vendor)\n")
        (self.root / "bin").mkdir()
        (self.root / "bin" / "settings").symlink_to("../conf/settings")
        self.tree({"vendor/a.css": "", "a.css": ""})
        self.assertEqual(self.sets()["css"], ["./a.css"])


class TemplatesTest(Repository):
    def test_each_template_found(self):
        self.write(
            ".gitmodules",
            """
            [submodule "house"]
            \tpath = lib/house
            \turl = https://example.com/house.git
            """,
        )
        self.tree(
            {
                "src/House.dotx.yml": "design-system: d\n",
                "src/My Brand.dotx.yml": "pandoc: true\n",
                "src/Letter.dotx.yml": "pandoc: false\n",
                "lib/house/src/Base.dotx.yml": "",
                "lib/house/src/Memo.dotx.yml": "pandoc: false\n",
            }
        )
        self.assertEqual(
            self.printed("docx_templates"),
            ["dist/House.dotx", "dist/My Brand.dotx", "lib/house/dist/Base.dotx"],
        )

    def test_moved_sources_and_outputs(self):
        self.tree({"templates/House.dotx.yml": "", "src/Other.dotx.yml": ""})
        self.assertEqual(
            self.printed(
                "docx_templates",
                DOTX_SOURCES="templates/*.dotx.yml",
                DOTX_OUT="out",
            ),
            ["out/House.dotx"],
        )

    def test_none_where_no_source_matches(self):
        self.assertEqual(self.printed("docx_templates"), [])

    def test_refuses_a_pandoc_that_is_not_a_boolean(self):
        self.write("src/House.dotx.yml", "pandoc: no\n")
        result = self.run_command(
            "bash", "-c", consumer.PROBE + "docx_templates", "lib/design-tools/bin/x"
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "x: src/House.dotx.yml: pandoc is no, not true or false", result.stderr
        )

    def printed(self, function, **env):
        return self.probe(
            f"collect out --may-be-empty {function}\n"
            'for f in "${out[@]}"; do printf \'%s\\n\' "$f"; done\n',
            **env,
        ).splitlines()


class RefusalTest(Repository):
    def test_refuses_a_setting_of_an_earlier_release(self):
        for name in (
            "docx_args",
            "dotx_args",
            "glyph_args",
            "ooxml_args",
            "palette_args",
            "pytest_args",
            "references_args",
            "render_args",
            "xml_lint_files",
        ):
            with self.subTest(name):
                self.settings(f"{name}() {{ :; }}\n")
                result = self.run_bin("lint")
                self.assertEqual(result.returncode, 1)
                self.assertEqual(
                    result.stderr,
                    f"lint: bin/settings defines {name}, which nothing runs; see the "
                    "README's Migrating from a release with links\n",
                )

    def test_refuses_a_preview_start(self):
        self.settings("preview_start=/pages/\n")
        result = self.run_bin("preview")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr,
            "preview: bin/settings sets preview_start, which nothing reads; see the "
            "README's Migrating from a release with links\n",
        )

    def test_a_run_bypassing_make_stops(self):
        self.write("a.md", "a\n")
        result = self.run_bin("lint", DOTX_SOURCES=None)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DOTX_SOURCES: unbound variable", result.stderr)
