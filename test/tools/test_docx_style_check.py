"""tools/docx-style-check, which tools/docx-render runs under --character-styles."""

import re

import command_line
import temp_tree
import tools_loader
from docx_fixture import zipped

style_check = tools_loader.load("docx-style-check")

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
STRONG = ("character", "Strong", "Strong")
EMPHASIS = ("character", "Emphasis", "Emphasis")


def styles(*held):
    """A template holding only a styles part, with each (type, id, name) in `held`."""
    return zipped(
        {
            "word/styles.xml": f'<w:styles xmlns:w="{W}">'
            + "".join(
                f'<w:style w:type="{kind}" w:styleId="{style_id}">'
                + ("" if name is None else f'<w:name w:val="{name}"/>')
                + "</w:style>"
                for kind, style_id, name in held
            )
            + "</w:styles>"
        }
    )


class TestMain(temp_tree.TempTreeTestCase):
    def check(self, content, *arguments):
        path = self.write("Template.dotx", content)
        return command_line.run_main(style_check.main, *arguments, str(path)), path

    def test_passes_a_template_holding_both_styles(self):
        (status, stderr), _ = self.check(styles(STRONG, EMPHASIS))
        self.assertEqual((status, stderr), (0, ""))

    def test_takes_each_style_by_name_whatever_its_id(self):
        # As a template Word saved in another language holds them.
        held = (
            ("character", "Fett", "Strong"),
            ("character", "Hervorhebung", "Emphasis"),
        )
        (status, stderr), _ = self.check(styles(*held))
        self.assertEqual((status, stderr), (0, ""))

    def test_refuses_a_template_lacking_either_style(self):
        for case, (missing, held) in {
            "Strong absent": ("Strong", [EMPHASIS]),
            "Strong a paragraph style": (
                "Strong",
                [EMPHASIS, ("paragraph", "Strong", "Strong")],
            ),
            "Strong under another name": (
                "Strong",
                [EMPHASIS, ("character", "Strong", "Bold")],
            ),
            "Strong unnamed": ("Strong", [EMPHASIS, ("character", "Strong", None)]),
            "Emphasis absent": ("Emphasis", [STRONG]),
            "both absent": ("Strong", []),
        }.items():
            with self.subTest(case):
                (status, stderr), path = self.check(styles(*held))
                message = (
                    f"docx-style-check: {path}: no character style named {missing}, "
                    "for --character-styles\n"
                )
                self.assertEqual((status, stderr), (1, message))

    def test_refuses_a_template_it_cannot_read(self):
        for case, content in {
            "not a zip": b"",
            "no styles": zipped({"word/document.xml": "<w:document/>"}),
            "malformed styles": zipped({"word/styles.xml": "<w:styles"}),
        }.items():
            with self.subTest(case):
                (status, stderr), path = self.check(content)
                self.assertEqual(status, 1)
                self.assertRegex(
                    stderr, rf"\Adocx-style-check: {re.escape(str(path))}: .+\n\Z"
                )

    def test_refuses_a_template_that_is_not_there(self):
        path = self.root / "Gone.dotx"
        status, stderr = command_line.run_main(style_check.main, str(path))
        self.assertEqual(status, 1)
        self.assertRegex(
            stderr, rf"\Adocx-style-check: {re.escape(str(path))}: .*No such file.*\n\Z"
        )

    def test_reports_under_the_name_given(self):
        (status, stderr), path = self.check(styles(STRONG), "--prog=docx-render", "--")
        message = (
            f"docx-render: {path}: no character style named Emphasis, "
            "for --character-styles\n"
        )
        self.assertEqual((status, stderr), (1, message))

    def test_names_the_template_as_given(self):
        # As docx-render's own messages name it, so one run names it one way.
        self.write("Template.dotx", styles(STRONG))
        given = f"{self.root}//Template.dotx"
        status, stderr = command_line.run_main(style_check.main, given)
        message = (
            f"docx-style-check: {given}: no character style named Emphasis, "
            "for --character-styles\n"
        )
        self.assertEqual((status, stderr), (1, message))

    def test_no_template_is_a_usage_error(self):
        self.assertIn(
            "required: DOTX",
            command_line.usage_error(self, style_check.main, "docx-style-check"),
        )
