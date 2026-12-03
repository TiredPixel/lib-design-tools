"""tools/docx-styles, the pandoc filter --character-styles hands pandoc."""

import io
import json
import unittest
import unittest.mock

import tools_loader

styles = tools_loader.load("docx-styles")

WORD = {"t": "Str", "c": "word"}


def span(style, *inlines):
    return {"t": "Span", "c": [["", [], [["custom-style", style]]], list(inlines)]}


def element(tag, *inlines):
    return {"t": tag, "c": list(inlines)}


def link(*inlines):
    return {"t": "Link", "c": [["", [], []], list(inlines), ["u", ""]]}


CODE = {"t": "Code", "c": [["", [], []], "x"]}


def restyled(node):
    return styles.restyle(node)[0]


class TestRestyle(unittest.TestCase):
    def test_makes_bold_and_italic_spans_in_their_styles(self):
        for tag, style in (("Strong", "Strong"), ("Emph", "Emphasis")):
            with self.subTest(tag):
                self.assertEqual(restyled(element(tag, WORD)), span(style, WORD))

    def test_leaves_bold_or_italic_beside_another_styled_inline_direct(self):
        # pandoc gives a run only its innermost character style, so styling
        # either would lose the other's look.
        for case, node in {
            "bold link": element("Strong", link(WORD)),
            "link bold": link(element("Strong", WORD)),
            "bold code": element("Strong", CODE),
            "italic link": element("Emph", link(WORD)),
            "bold italic link": element("Strong", element("Emph", link(WORD))),
            "italic in a styled span": span("Other", element("Emph", WORD)),
        }.items():
            with self.subTest(case):
                self.assertEqual(restyled(node), node)

    def test_styles_the_bold_where_bold_and_italic_meet(self):
        # pandoc adds the italic left direct to the Strong style.
        for case, (node, expected) in {
            "bold italic": (
                element("Strong", element("Emph", WORD)),
                span("Strong", element("Emph", WORD)),
            ),
            "italic bold": (
                element("Emph", WORD, element("Strong", WORD)),
                element("Emph", WORD, span("Strong", WORD)),
            ),
        }.items():
            with self.subTest(case):
                self.assertEqual(restyled(node), expected)

    def test_styles_a_footnote_apart_from_the_text_around_its_reference(self):
        # pandoc writes a note's text with none of the run properties around it.
        for case, (node, expected) in {
            "styled inlines in a note in bold": (
                element(
                    "Strong",
                    WORD,
                    element("Note", element("Para", element("Emph", WORD), link(WORD))),
                ),
                span(
                    "Strong",
                    WORD,
                    element(
                        "Note", element("Para", span("Emphasis", WORD), link(WORD))
                    ),
                ),
            ),
            "bold in a note in italic": (
                element(
                    "Emph",
                    WORD,
                    element("Note", element("Para", element("Strong", WORD))),
                ),
                span(
                    "Emphasis",
                    WORD,
                    element("Note", element("Para", span("Strong", WORD))),
                ),
            ),
        }.items():
            with self.subTest(case):
                self.assertEqual(restyled(node), expected)

    def test_styles_each_where_neither_holds_the_other(self):
        node = element("Para", element("Strong", WORD), element("Emph", WORD))
        self.assertEqual(
            restyled(node),
            element("Para", span("Strong", WORD), span("Emphasis", WORD)),
        )

    def test_leaves_every_other_element_as_it_is(self):
        node = element("Para", WORD, element("Underline", WORD))
        self.assertEqual(restyled(node), node)

    def test_reads_a_metadata_key_named_t_as_a_key(self):
        meta = {"t": {"t": "MetaInlines", "c": [element("Strong", WORD)]}}
        self.assertEqual(
            restyled(meta), {"t": {"t": "MetaInlines", "c": [span("Strong", WORD)]}}
        )


class TestMain(unittest.TestCase):
    def test_writes_the_document_read_restyled(self):
        document = {
            "pandoc-api-version": [1, 23],
            "meta": {},
            "blocks": [element("Para", element("Emph", WORD))],
        }
        out = io.StringIO()
        with (
            unittest.mock.patch("sys.stdin", io.StringIO(json.dumps(document))),
            unittest.mock.patch("sys.stdout", out),
        ):
            styles.main()
        document["blocks"][0]["c"] = [span("Emphasis", WORD)]
        self.assertEqual(json.loads(out.getvalue()), document)
