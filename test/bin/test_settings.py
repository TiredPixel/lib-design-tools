"""bin/settings, as the runners source it in a repository taking this one."""

import consumer

# One file of each kind a search finds, and some none finds.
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
    ".github/prompts/a.prompt.md": "",
    "a.json": "",
    "package-lock.json": "",
    "Dockerfile.lock/js/package.json": "",
    "group_vars/all/vault.yml": "",
    "src/palette/palette.yml": "",
    "src/palette/palette.json": "",
    "src/palette/palette.css": "",
    "a.toml": "",
    "README.md": "",
    "a.prompt.md": "",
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

# What workflow_found finds in TREE.
WORKFLOWS = [".github/workflows.new/ci.yml", ".github/workflows/ci.yml"]

# What each set finds in TREE, named as SET_files() { SET_found; }.
FOUND_SETS = {
    "shell": ["a.sh", "b.bash", "bin/conf", "bin/run", "bin/settings"],
    "docker": ["Dockerfile", "x/Dockerfile"],
    "compose": ["compose.yml", "docker-compose.yml"],
    "make": ["Makefile", "x.mk"],
    "yaml": [
        ".github/dependabot.yml",
        "compose.yml",
        "conf/a.yaml",
        "docker-compose.yml",
        "src/palette/palette.yml",
        "x.compose.yml",
    ],
    "json": ["a.json"],
    "toml": ["a.toml"],
    "md": [".github/prompts/a.prompt.md", "README.md", "a.prompt.md"],
    "dotenv": [".env.example", "x.env.example"],
    "python": ["a.py", "bin/tool"],
    "js": ["a.js", "a.mjs"],
    "css": ["a.css"],
    "html": ["a.html"],
    "svg": ["a.svg"],
    "xml": ["a.xml"],
    "references": ["a.css", "a.html"],
    "render": ["a.html"],
    "glyph": ["a.css", "a.html", "a.prompt.md", "src/palette/palette.css"],
    "workflow": WORKFLOWS,
    "vault": ["group_vars/all/vault.yml"],
}


class Repository(consumer.ConsumerTestCase):
    def tree(self, files):
        for name, text in files.items():
            self.write(name, text)


class SetsTest(Repository):
    def test_each_search_finds_the_files_of_its_kind(self):
        self.named(
            *FOUND_SETS,
            text=consumer.READ_BY_RUNNERS + "palette=src/palette/palette.yml\n",
        )
        self.tree(TREE)
        (self.root / "link.sh").symlink_to("a.sh")
        self.write("lib/x/a.sh", "")
        self.assertEqual(self.sets(), FOUND_SETS)

    def test_no_set_unless_named(self):
        self.tree(TREE)
        self.assertEqual(self.sets(), {})

    def test_a_named_set_alone(self):
        self.named("svg")
        self.tree(TREE)
        self.assertEqual(self.sets(), {"svg": ["a.svg"]})

    def test_every_submodule_is_skipped(self):
        self.named("shell")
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
        self.assertEqual(self.sets()["shell"], ["bin/settings", "ext/a.sh"])

    def test_a_gitmodules_with_no_submodule_skips_only_lib(self):
        self.named("shell")
        self.tree({".gitmodules": "", "a.sh": ""})
        self.assertEqual(self.sets()["shell"], ["a.sh", "bin/settings"])

    def test_skip_paths_takes_a_folder_and_a_glob(self):
        self.named("css", text="skip_paths+=(vendor 'src/legacy/*.css')\n")
        self.tree({"vendor/a.css": "", "src/legacy/a.css": "", "src/a.css": ""})
        self.assertEqual(self.sets()["css"], ["src/a.css"])

    def test_a_file_moved_to_another_set(self):
        self.named(
            "yaml", text="yaml_unsorted_files() { printf '%s\\0' conf/order.yml; }\n"
        )
        self.tree({"conf/order.yml": "", "conf/a.yml": ""})
        sets = self.sets()
        self.assertEqual(sets["yaml"], ["conf/a.yml"])
        self.assertEqual(sets["yaml_unsorted"], ["conf/order.yml"])

    def test_a_moved_palette_leaves_its_outputs_out(self):
        self.named("json", "css", text="palette=design/colours.yml\n")
        self.tree(
            {
                f"{name}.{kind}": ""
                for name in ("design/colours", "src/palette/palette")
                for kind in ("json", "css")
            }
        )
        sets = self.sets()
        self.assertEqual(sets["json"], ["src/palette/palette.json"])
        self.assertEqual(sets["css"], ["src/palette/palette.css"])

    def test_settings_reached_through_a_link(self):
        self.write(
            "conf/settings",
            consumer.SETTINGS_HEAD
            + "css_files() { css_found; }\nskip_paths+=(vendor)\n",
        )
        (self.root / "bin").mkdir()
        (self.root / "bin" / "settings").symlink_to("../conf/settings")
        self.tree({"vendor/a.css": "", "a.css": ""})
        self.assertEqual(self.sets()["css"], ["a.css"])


class TemplatesTest(Repository):
    def test_each_template_found(self):
        self.make["DOTX_SOURCES"] = "src/*.dotx.yml"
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

    def test_none_but_the_submodules_where_no_source_is_named(self):
        self.write(
            ".gitmodules",
            """
            [submodule "house"]
            \tpath = lib/house
            \turl = https://example.com/house.git
            """,
        )
        self.tree({"src/House.dotx.yml": "", "lib/house/src/Base.dotx.yml": ""})
        self.assertEqual(self.printed("docx_templates"), ["lib/house/dist/Base.dotx"])

    def test_refuses_a_word_matching_nothing(self):
        self.write("src/House.dotx.yml", "")
        result = self.run_command(
            "bash",
            "-c",
            consumer.PROBE + "collect out --may-be-empty template_sources",
            "lib/design-tools/bin/x",
            DOTX_SOURCES="src/*.dotx.yml templates/*.dotx.yml",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("no match: templates/*.dotx.yml", result.stderr)

    def test_refuses_a_pandoc_that_is_not_a_boolean(self):
        self.make["DOTX_SOURCES"] = "src/*.dotx.yml"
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
