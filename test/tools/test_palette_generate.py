"""tools/palette-generate, on fabricated input in temporary directories."""

import json
import subprocess
import textwrap

import temp_tree
import tools_loader
from child import WAIT_S


def run(*args, cwd):
    return subprocess.run(
        [str(tools_loader.TOOLS / "palette-generate"), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=WAIT_S,
    )


class Workspace(temp_tree.TempTreeTestCase):
    def write(self, name, text):
        return super().write(name, textwrap.dedent(text).lstrip())


class PaletteGenerateTest(Workspace):
    YAML = """
        meta:
          note: prose stays data
        text_ink:
          dark: "#101010"
        steps:
          10: "#C08020"
          5: "#E0C040"
        pairs:
          warm: ["#E0B050", "#B08020"]
        nested:
          - ["#111111", "#222"]
        Mixed_Case:
          A_B: "#AABBCCDD"
        grün: "#00FF00"
        not_colour: red
    """

    def generate(self, *extra, prefix="x"):
        return run(
            "p.yml",
            "--prefix",
            prefix,
            "--json",
            "p.json",
            "--css",
            "p.css",
            *extra,
            cwd=self.root,
        )

    def test_writes_css_by_the_naming_rule_in_yaml_order(self):
        self.write("p.yml", self.YAML)
        result = self.generate()
        self.assertEqual(result.returncode, 0, result.stderr)
        css = (self.root / "p.css").read_text(encoding="utf-8").splitlines()
        self.assertEqual(css[0], '@charset "UTF-8";')
        properties = [line.strip() for line in css if line.startswith("  --")]
        self.assertEqual(
            properties,
            [
                "--x-text-ink-dark: #101010;",
                "--x-steps-10: #C08020;",
                "--x-steps-5: #E0C040;",
                "--x-pairs-warm-1: #E0B050;",
                "--x-pairs-warm-2: #B08020;",
                "--x-nested-1-1: #111111;",
                "--x-nested-1-2: #222;",
                "--x-mixed-case-a-b: #AABBCCDD;",
                "--x-grün: #00FF00;",
            ],
        )

    def test_writes_json_in_yaml_order_with_comment_first(self):
        self.write("p.yml", self.YAML)
        self.assertEqual(self.generate().returncode, 0)
        text = (self.root / "p.json").read_text(encoding="utf-8")
        self.assertIn('\n  "grün": "#00FF00",\n', text)
        document = json.loads(text)
        self.assertEqual(
            list(document),
            [
                "$comment",
                "meta",
                "text_ink",
                "steps",
                "pairs",
                "nested",
                "Mixed_Case",
                "grün",
                "not_colour",
            ],
        )
        self.assertIn("p.yml", document["$comment"])
        self.assertEqual(list(document["steps"]), ["10", "5"])

    def test_check_passes_on_current_output(self):
        self.write("p.yml", self.YAML)
        self.generate()
        result = self.generate("--check")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_check_fails_on_stale_output_and_writes_nothing(self):
        self.write("p.yml", self.YAML)
        self.generate()
        self.write("p.yml", self.YAML.replace("#101010", "#000000"))
        before = (self.root / "p.css").read_text(encoding="utf-8")
        result = self.generate("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "palette-generate: p.json or p.css is stale against p.yml\n", result.stderr
        )
        self.assertIn("#000000", result.stdout)
        self.assertEqual((self.root / "p.css").read_text(encoding="utf-8"), before)

    def test_fails_on_a_name_collision(self):
        self.write("p.yml", 'a_b: "#000000"\na-b: "#FFFFFF"\n')
        result = self.generate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("--x-a-b", result.stderr)

    def test_fails_on_a_key_css_cannot_name(self):
        self.write("p.yml", 'ok: "#000000"\n"a b": "#FFFFFF"\n')
        result = self.generate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("names CSS cannot read", result.stderr)
        self.assertIn("--x-a b", result.stderr)
        self.assertNotIn("--x-ok", result.stderr)
        self.assertFalse((self.root / "p.css").exists())

    def test_fails_on_a_yaml_without_colour(self):
        self.write("p.yml", "a: plain\n")
        result = self.generate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("holds no colour", result.stderr)

    def test_expands_aliases_and_merge_keys(self):
        self.write(
            "p.yml",
            """
            base: &b
              ink: "#101010"
              paper: "#FFFFFF"
            merged:
              paper: "#EEEEEE"
              <<: *b
            """,
        )
        result = self.generate()
        self.assertEqual(result.returncode, 0, result.stderr)
        css = (self.root / "p.css").read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            css[-3:],
            ["  --x-merged-paper: #EEEEEE;", "  --x-merged-ink: #101010;", "}"],
        )

    def test_reads_yaml_1_1_booleans_and_dates_as_strings(self):
        self.write(
            "p.yml",
            """
            meta: {dark: no, updated: 2026-12-01, shown: true}
            button: {on: "#00FF00", off: "#FF0000"}
            """,
        )
        result = self.generate()
        self.assertEqual(result.returncode, 0, result.stderr)
        document = json.loads((self.root / "p.json").read_text(encoding="utf-8"))
        self.assertEqual(
            document["meta"], {"dark": "no", "updated": "2026-12-01", "shown": True}
        )
        css = (self.root / "p.css").read_text(encoding="utf-8")
        self.assertIn("  --x-button-on: #00FF00;\n  --x-button-off: #FF0000;\n", css)

    def test_names_each_key_as_written(self):
        self.write("p.yml", 'grey:\n  050: "#F7F7F7"\n  40: "#666666"\n')
        result = self.generate()
        self.assertEqual(result.returncode, 0, result.stderr)
        css = (self.root / "p.css").read_text(encoding="utf-8")
        self.assertIn("  --x-grey-050: #F7F7F7;\n  --x-grey-40: #666666;\n", css)

    def test_fails_on_a_string_starting_with_hash_that_is_no_colour(self):
        self.write("p.yml", 'ok: "#000000"\ngroup:\n  - "#12345"\n')
        result = self.generate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("not a #RGB", result.stderr)
        self.assertIn('  group.1: "#12345"', result.stderr)
        self.assertNotIn("  ok", result.stderr)
        self.assertFalse((self.root / "p.css").exists())

    def test_fails_on_a_leaf_with_no_value(self):
        self.write("p.yml", 'ok: "#000000"\nset:\n  accent: #abc\n')
        result = self.generate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("leaves with no value; quote a colour", result.stderr)
        self.assertIn("  set.accent", result.stderr)
        self.assertFalse((self.root / "p.css").exists())

    def test_refuses_a_prefix_that_is_not_a_css_name(self):
        self.write("p.yml", self.YAML)
        result = self.generate(prefix="X y")
        self.assertEqual(result.returncode, 1)
        self.assertIn("not a CSS name", result.stderr)

    def test_fails_on_a_top_level_that_is_not_a_mapping(self):
        self.write("p.yml", '- "#000000"\n')
        result = self.generate()
        self.assertEqual(result.returncode, 1)
        self.assertFalse((self.root / "p.css").exists())
