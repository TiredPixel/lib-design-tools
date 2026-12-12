"""tools/docx_filter.py, the AST transforms tools/docx-render applies."""

import unittest

import docx_filter
import temp_tree

WORD = {"t": "Str", "c": "word"}


def element(tag, *content):
    return {"t": tag, "c": list(content)}


def span(style, *inlines):
    return {"t": "Span", "c": [["", [], [["custom-style", style]]], list(inlines)]}


def link(*inlines, target="u"):
    return {"t": "Link", "c": [["", [], []], list(inlines), [target, ""]]}


def code_block(classes):
    return {"t": "CodeBlock", "c": [["listing", classes, [["a", "b"]]], "x = 1"]}


def raw(tag, raw_format, text):
    return {"t": tag, "c": [raw_format, text]}


def transformed(node, character_styles=True):
    return docx_filter.transform(node, character_styles, root=".")[0]


def refused(node):
    return docx_filter.transform(node, character_styles=True, root=".")[1]


class TestCode(unittest.TestCase):
    def test_drops_a_code_block_s_classes_and_keeps_the_rest(self):
        self.assertEqual(
            transformed(code_block(["python", "numberLines"])), code_block([])
        )

    def test_leaves_inline_code_as_it_is(self):
        node = element("Para", {"t": "Code", "c": [["", ["python"], []], "x"]})
        self.assertEqual(transformed(node), node)


class TestCharacterStyles(unittest.TestCase):
    def test_makes_bold_and_italic_spans_in_their_styles(self):
        node = element("Para", element("Strong", WORD), element("Emph", WORD))
        self.assertEqual(
            transformed(node),
            element("Para", span("Strong", WORD), span("Emphasis", WORD)),
        )

    def test_leaves_bold_and_italic_direct_unasked(self):
        node = element("Para", element("Strong", WORD), element("Emph", WORD))
        self.assertEqual(transformed(node, character_styles=False), node)

    def test_leaves_bold_or_italic_beside_another_styled_inline_direct(self):
        # pandoc gives a run only its innermost character style, so styling either would
        # lose the other's look.
        for case, node in {
            "bold link": element("Strong", link(WORD)),
            "link bold": link(element("Strong", WORD)),
            "bold code": element("Strong", {"t": "Code", "c": [["", [], []], "x"]}),
            "bold italic link": element("Strong", element("Emph", link(WORD))),
            "italic in a styled span": span("Other", element("Emph", WORD)),
        }.items():
            with self.subTest(case):
                self.assertEqual(transformed(node), node)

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
                self.assertEqual(transformed(node), expected)

    def test_styles_a_footnote_apart_from_the_text_around_its_reference(self):
        # pandoc writes a note's text with none of the run properties around it.
        node = element(
            "Strong",
            WORD,
            element("Note", element("Para", element("Emph", WORD), link(WORD))),
        )
        self.assertEqual(
            transformed(node),
            span(
                "Strong",
                WORD,
                element("Note", element("Para", span("Emphasis", WORD), link(WORD))),
            ),
        )


class TestRaw(unittest.TestCase):
    def test_refuses_each_raw_html_block_and_inline(self):
        node = [
            raw("RawBlock", "html", "<div>\n"),
            element("Para", WORD, raw("RawInline", "html", "<br>")),
        ]
        self.assertEqual(refused(node), [("html", "<div>\n"), ("html", "<br>")])

    def test_passes_html_holding_only_comments_and_whitespace(self):
        node = [
            raw("RawBlock", "html", "<!--\na\n--> <!-- b -->\n"),
            element("Para", raw("RawInline", "html", "<!-->")),
            raw("RawBlock", "html", "<!-- c --!>\n"),
        ]
        self.assertEqual(refused(node), [])

    def test_refuses_html_holding_a_comment_and_anything_else(self):
        node = [
            raw("RawBlock", "html", "<!-- a --> <b>x</b>\n"),
            raw("RawBlock", "html", "<!-- unclosed\n"),
            # The comment ends where HTML5 ends it, leaving the text after it.
            raw("RawBlock", "html", "<!-->\nLost?\n-->\n"),
        ]
        self.assertEqual(
            [text for _, text in refused(node)],
            ["<!-- a --> <b>x</b>\n", "<!-- unclosed\n", "<!-->\nLost?\n-->\n"],
        )

    def test_passes_openxml_which_the_writer_keeps(self):
        self.assertEqual(refused(raw("RawInline", "openxml", "<w:br/>")), [])

    def test_refuses_a_comment_in_any_other_format(self):
        node = raw("RawInline", "html5", "<!-- x -->")
        self.assertEqual(refused(node), [("html5", "<!-- x -->")])


class TestLanguage(unittest.TestCase):
    def tagged(self, tag, lang, *content):
        return {"t": tag, "c": [["", [], [["lang", lang]]], list(content)]}

    def test_makes_a_span_of_a_passage_between_span_tags(self):
        node = element(
            "Para",
            WORD,
            raw("RawInline", "html", '<span lang="cs">'),
            WORD,
            raw("RawInline", "html", "</span>"),
        )
        self.assertEqual(
            docx_filter.transform(node, character_styles=True, root="."),
            (element("Para", WORD, self.tagged("Span", "cs", WORD)), [], []),
        )

    def test_makes_a_div_of_blocks_between_div_tags(self):
        node = [
            raw("RawBlock", "html", '<div lang="de">\n'),
            element("Para", WORD),
            raw("RawBlock", "html", "</div>\n"),
        ]
        self.assertEqual(
            docx_filter.transform(node, character_styles=True, root="."),
            ([self.tagged("Div", "de", element("Para", WORD))], [], []),
        )

    def test_refuses_a_tag_without_its_pair(self):
        node = element(
            "Para",
            raw("RawInline", "html", "</span>"),
            raw("RawInline", "html", '<span lang="cs">'),
        )
        self.assertEqual(
            refused(node), [("html", "</span>"), ("html", '<span lang="cs">')]
        )


class TestLinks(temp_tree.TempTreeTestCase):
    def missing(self, *blocks):
        return docx_filter.transform(
            list(blocks), character_styles=True, root=self.root
        )[2]

    def test_refuses_a_link_to_an_id_nothing_carries(self):
        heading = element("Header", 1, ["intro", [], []], [WORD])
        para = element(
            "Para",
            link(WORD, target="#intro"),
            link(WORD, target="#x"),
            link(WORD, target="#"),
        )
        self.assertEqual(self.missing(heading, para), ["#x", "#"])

    def test_refuses_a_link_to_a_file_missing_from_the_root(self):
        self.write("a b.md", "")
        para = element(
            "Para",
            link(WORD, target="a%20b.md?q#part"),
            link(WORD, target="c.md#part"),
        )
        self.assertEqual(self.missing(para), ["c.md#part"])

    def test_decodes_a_link_to_an_id(self):
        heading = element("Header", 1, ["café", [], []], [WORD])
        para = element("Para", link(WORD, target="#caf%C3%A9"))
        document, _, missing = docx_filter.transform(
            [heading, para], character_styles=True, root=self.root
        )
        self.assertEqual(missing, [])
        self.assertEqual(document[1]["c"][0]["c"][2][0], "#café")

    def test_passes_a_link_to_an_id_a_span_carries_or_a_url(self):
        anchor = {"t": "Span", "c": [["here", [], []], [WORD]]}
        para = element(
            "Para",
            anchor,
            link(WORD, target="#here"),
            link(WORD, target="https://example.com/none.md"),
        )
        self.assertEqual(self.missing(para), [])


class TestWalk(unittest.TestCase):
    def test_reaches_every_element_wherever_it_stands(self):
        def nested(*blocks):
            return element("BulletList", [element("Note", *blocks)])

        node = nested(
            code_block(["sh"]),
            element("Para", element("Emph", WORD), raw("RawInline", "html", "<i>")),
        )
        document, dropped, _ = docx_filter.transform(
            node, character_styles=True, root="."
        )
        self.assertEqual(
            document,
            nested(
                code_block([]),
                element(
                    "Para", span("Emphasis", WORD), raw("RawInline", "html", "<i>")
                ),
            ),
        )
        self.assertEqual(dropped, [("html", "<i>")])

    def test_reads_a_metadata_key_named_t_as_a_key(self):
        meta = {"t": {"t": "MetaInlines", "c": [element("Strong", WORD)]}}
        self.assertEqual(
            transformed(meta), {"t": {"t": "MetaInlines", "c": [span("Strong", WORD)]}}
        )
