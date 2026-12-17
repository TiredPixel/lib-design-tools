"""tools/docx_filter.py, the AST transforms tools/docx-render applies."""

import unittest

import docx_filter

WORD = {"t": "Str", "c": "word"}
SPACE = {"t": "Space"}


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
    return docx_filter.transform(node, character_styles)[0]


def refused(node):
    return docx_filter.transform(node, character_styles=True)[1]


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
            docx_filter.transform(node, character_styles=True),
            (
                element("Para", WORD, self.tagged("Span", "cs", WORD)),
                [],
                [],
                [],
                [],
                [],
                [],
            ),
        )

    def test_makes_a_div_of_blocks_between_div_tags(self):
        node = [
            raw("RawBlock", "html", '<div lang="de">\n'),
            element("Para", WORD),
            raw("RawBlock", "html", "</div>\n"),
        ]
        self.assertEqual(
            docx_filter.transform(node, character_styles=True),
            (
                [self.tagged("Div", "de", element("Para", WORD))],
                [],
                [],
                [],
                [],
                [],
                [],
            ),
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


class TestCustomStyle(unittest.TestCase):
    def opening(self, style="Plain Link"):
        return raw("RawInline", "html", f'<span custom-style="{style}">')

    def closing(self):
        return raw("RawInline", "html", "</span>")

    def outstyled(self, node):
        return docx_filter.transform(node, character_styles=True)[3]

    def test_makes_a_span_of_a_passage_between_span_tags(self):
        target = "https://example.com/"
        node = link(WORD, self.opening(), WORD, self.closing(), target=target)
        self.assertEqual(
            docx_filter.transform(node, character_styles=True),
            (
                link(WORD, span("Plain Link", WORD), target=target),
                [],
                [],
                [],
                [],
                [],
                [],
            ),
        )

    def test_pairs_tags_nested_in_another_language(self):
        node = element(
            "Para",
            raw("RawInline", "html", '<span lang="cs">'),
            self.opening(),
            WORD,
            self.closing(),
            self.closing(),
        )
        self.assertEqual(
            transformed(node),
            element(
                "Para",
                {
                    "t": "Span",
                    "c": [["", [], [["lang", "cs"]]], [span("Plain Link", WORD)]],
                },
            ),
        )

    def test_leaves_bold_and_italic_inside_or_around_it_direct(self):
        for case, (node, expected) in {
            "bold and italic inside": (
                element(
                    "Para",
                    self.opening(),
                    element("Strong", WORD),
                    element("Emph", WORD),
                    self.closing(),
                ),
                element(
                    "Para",
                    span("Plain Link", element("Strong", WORD), element("Emph", WORD)),
                ),
            ),
            "bold around": (
                element("Strong", self.opening(), WORD, self.closing()),
                element("Strong", span("Plain Link", WORD)),
            ),
        }.items():
            with self.subTest(case):
                self.assertEqual(transformed(node), expected)

    def test_refuses_one_around_a_link_or_code(self):
        # pandoc gives a run only its innermost character style.
        code = {"t": "Code", "c": [["", [], []], "x"]}
        node = element(
            "Para",
            self.opening(),
            link(WORD),
            self.closing(),
            self.opening("Mark"),
            WORD,
            code,
            self.closing(),
        )
        self.assertEqual(
            self.outstyled(node), [("Plain Link", "Link"), ("Mark", "Code")]
        )

    def test_refuses_one_around_another(self):
        node = element(
            "Para",
            self.opening(),
            self.opening("Mark"),
            WORD,
            self.closing(),
            self.closing(),
        )
        self.assertEqual(self.outstyled(node), [("Plain Link", "Span")])

    def test_passes_one_around_a_language(self):
        node = element(
            "Para",
            self.opening(),
            raw("RawInline", "html", '<span lang="cs">'),
            WORD,
            self.closing(),
            self.closing(),
        )
        self.assertEqual(self.outstyled(node), [])

    def test_passes_one_around_a_link_in_a_note(self):
        note = element("Note", element("Para", link(WORD)))
        node = element("Para", self.opening(), WORD, note, self.closing())
        self.assertEqual(self.outstyled(node), [])

    def test_passes_one_around_an_image_whose_alt_holds_a_link_or_code(self):
        code = {"t": "Code", "c": [["", [], []], "x"]}
        image = element("Image", ["", [], []], [link(WORD), code], ["i.png", ""])
        node = element("Para", self.opening(), image, self.closing())
        self.assertEqual(self.outstyled(node), [])


class TestParagraphStyle(unittest.TestCase):
    def opening(self, style="Quote"):
        return raw("RawBlock", "html", f'<div custom-style="{style}">\n')

    def closing(self):
        return raw("RawBlock", "html", "</div>\n")

    def misplaced(self, node):
        return docx_filter.transform(node, character_styles=True)[4]

    def test_makes_a_div_of_paragraphs_between_div_tags(self):
        para = element("Para", WORD)
        node = [self.opening(), para, para, self.closing()]
        div = {"t": "Div", "c": [["", [], [["custom-style", "Quote"]]], [para, para]]}
        self.assertEqual(
            docx_filter.transform(node, character_styles=True),
            ([div], [], [], [], [], [], []),
        )

    def test_refuses_one_holding_anything_but_paragraphs(self):
        node = [
            self.opening(),
            element("Para", WORD),
            element("Header", 1, ["", [], []], [WORD]),
            element("BulletList", [element("Plain", WORD)]),
            code_block([]),
            element("BlockQuote", element("Para", WORD)),
            element("HorizontalRule"),
            self.closing(),
        ]
        self.assertEqual(
            self.misplaced(node),
            [
                ("Quote", "holding", tag)
                for tag in (
                    "BlockQuote",
                    "BulletList",
                    "CodeBlock",
                    "Header",
                    "HorizontalRule",
                )
            ],
        )

    def test_refuses_one_inside_any_other_element(self):
        def blocks():
            return [self.opening(), element("Para", WORD), self.closing()]

        lang = raw("RawBlock", "html", '<div lang="de">\n')
        for case, (node, tag) in {
            "list item": (element("BulletList", blocks()), "BulletList"),
            "block quote": (element("BlockQuote", *blocks()), "BlockQuote"),
            "footnote": (element("Para", element("Note", *blocks())), "Note"),
            # A stand-in for a table, its blocks nested in bare lists as a cell's are.
            "table cell": (element("Table", ["", [], []], [[blocks()]]), "Table"),
            "div in another language": ([lang, *blocks(), self.closing()], "Div"),
        }.items():
            with self.subTest(case):
                self.assertEqual(self.misplaced(node), [("Quote", "inside", tag)])

    def test_refuses_one_inside_another_and_the_other_holding_it(self):
        node = [
            self.opening("Outer"),
            self.opening(),
            element("Para", WORD),
            self.closing(),
            self.closing(),
        ]
        self.assertEqual(
            self.misplaced(node),
            [("Quote", "inside", "Div"), ("Outer", "holding", "Div")],
        )


class TestLinks(unittest.TestCase):
    def missing(self, *blocks):
        return docx_filter.transform(list(blocks), character_styles=True)[2]

    def test_refuses_a_link_to_an_id_nothing_carries(self):
        heading = element("Header", 1, ["intro", [], []], [WORD])
        para = element(
            "Para",
            link(WORD, target="#intro"),
            link(WORD, target="#x"),
            link(WORD, target="#"),
        )
        self.assertEqual(self.missing(heading, para), ["#x", "#"])

    def test_writes_a_link_to_a_markdown_document_as_its_text(self):
        para = element(
            "Para",
            link(WORD, target="Other.md"),
            link(WORD, target="../a%20b.md?q#part"),
        )
        document, _, missing, _, _, unlinked, files = docx_filter.transform(
            para, character_styles=True
        )
        plain = {"t": "Span", "c": [["", [], []], [WORD]]}
        self.assertEqual(document, element("Para", plain, plain))
        self.assertEqual(
            (missing, unlinked, files), ([], ["Other.md", "../a%20b.md?q#part"], [])
        )

    def test_refuses_a_relative_link_to_any_other_file(self):
        para = element(
            "Para",
            link(WORD, target="../src/x.yml"),
            link(WORD, target="figure.png#a"),
            link(WORD, target="https://example.com/x.yml"),
            link(WORD, target="mailto:a@example.com"),
            link(WORD, target="/src/x.yml"),
            link(WORD, target="/docs/Other.md"),
        )
        *_, unlinked, files = docx_filter.transform(para, character_styles=True)
        self.assertEqual(
            (unlinked, files),
            (["/docs/Other.md"], ["../src/x.yml", "figure.png#a", "/src/x.yml"]),
        )

    def test_decodes_a_link_to_an_id(self):
        heading = element("Header", 1, ["café", [], []], [WORD])
        para = element("Para", link(WORD, target="#caf%C3%A9"))
        document, _, missing, *_ = docx_filter.transform(
            [heading, para], character_styles=True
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
        document, dropped, *_ = docx_filter.transform(node, character_styles=True)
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


def text(*words, space=SPACE):
    """A paragraph of `words` as Strs, each pair parted by `space`."""
    inlines = []
    for word in words:
        if inlines:
            inlines.append(space)
        inlines.append({"t": "Str", "c": word})
    return element("Para", *inlines)


def grouped(node):
    return docx_filter.transform(node, character_styles=False, nbsp_digit_groups=True)[
        0
    ]


class TestDigitGroups(unittest.TestCase):
    def test_makes_the_space_between_digit_groups_a_no_break_space(self):
        for case, (words, expected) in {
            "thousands": (["260", "000"], ["260 000"]),
            "millions": (["1", "234", "567"], ["1 234 567"]),
            "a currency and a full stop": (["£12", "500."], ["£12 500."]),
            "words around": (
                ["about", "260", "000", "people"],
                ["about", "260 000", "people"],
            ),
        }.items():
            with self.subTest(case):
                self.assertEqual(grouped(text(*words)), text(*expected))

    def test_joins_across_a_line_break_too(self):
        self.assertEqual(
            grouped(text("260", "000", space={"t": "SoftBreak"})),
            text("260 000"),
        )

    def test_leaves_numbers_that_are_not_groups(self):
        for case, words in {
            "a year then a number": ["2018", "100"],
            "a group of two after": ["260", "00"],
            "a group of four after": ["260", "0000"],
            "a word after": ["260", "people"],
            "a word before": ["page", "260"],
        }.items():
            with self.subTest(case):
                self.assertEqual(grouped(text(*words)), text(*words))

    def test_leaves_a_space_beside_other_inlines(self):
        code = {"t": "Code", "c": [["", [], []], "000"]}
        node = element("Para", {"t": "Str", "c": "260"}, SPACE, code)
        self.assertEqual(grouped(node), node)

    def test_reaches_groups_inside_other_inlines(self):
        self.assertEqual(
            grouped(element("Emph", *text("260", "000")["c"])),
            element("Emph", *text("260 000")["c"]),
        )

    def test_leaves_the_space_unasked(self):
        self.assertEqual(transformed(text("260", "000")), text("260", "000"))


def primed(node):
    return docx_filter.transform(node, character_styles=False, smart=True)[0]


def quoted(kind, *inlines):
    return element("Quoted", {"t": kind}, list(inlines))


class TestPrimes(unittest.TestCase):
    """Under smart, as pandoc's smart extension reads each case."""

    def test_makes_a_mark_after_a_digit_a_prime(self):
        for case, (words, expected) in {
            "feet and inches": (["5’10“"], ["5′10″"]),
            "inches": (["30“", "screen"], ["30″", "screen"]),
            "punctuation after": (["12“,", "3’."], ["12″,", "3′."]),
            "a hyphen after": (["5’-long"], ["5′-long"]),
            "two single marks": (["5’’", "tall"], ["5″", "tall"]),
            "dimensions": (["12“x10“", "5’’x3’’"], ["12″x10″", "5″x3″"]),
            "a times sign": (["12“×10“"], ["12″×10″"]),
            "an upper-case x": (["12“X10“", "5’’X3’’"], ["12″X10″", "5″X3″"]),
        }.items():
            with self.subTest(case):
                self.assertEqual(primed(text(*words)), text(*expected))

    def test_leaves_a_mark_a_letter_follows_or_no_digit_precedes(self):
        for case, words in {
            "an apostrophe": ["1990’s"],
            "after a letter": ["it’s", "“so“"],
            "a word in x": ["5“xylophone", "5“Xylophone"],
            "two before a letter": ["5’’s"],
            "a closing mark typed": ["“1”"],
            "a straight mark escaped": ["5'", '5"', "5''"],
        }.items():
            with self.subTest(case):
                self.assertEqual(primed(text(*words)), text(*words))

    def test_unpicks_a_double_quotation_feet_and_inches_end(self):
        """Its opening mark kept as text, as where a quotation mark opens one."""
        node = element(
            "Para", quoted("DoubleQuote", *text("He", "is", "5’10")["c"]), WORD
        )
        self.assertEqual(
            primed(node),
            element(
                "Para", {"t": "Str", "c": "“"}, *text("He", "is", "5′10″")["c"], WORD
            ),
        )

    def test_reaches_a_quotation_s_text_and_one_inside_another(self):
        inner = quoted("DoubleQuote", {"t": "Str", "c": "6’2"})
        node = element(
            "Para",
            quoted("DoubleQuote", *text("it", "was", "5’")["c"]),
            quoted("SingleQuote", WORD, SPACE, inner),
        )
        self.assertEqual(
            primed(node),
            element(
                "Para",
                quoted("DoubleQuote", *text("it", "was", "5′")["c"]),
                quoted(
                    "SingleQuote",
                    WORD,
                    SPACE,
                    {"t": "Str", "c": "“"},
                    {"t": "Str", "c": "6′2″"},
                ),
            ),
        )

    def test_leaves_a_quotation_ending_otherwise(self):
        for case, node in {
            "in a year": quoted("DoubleQuote", *text("Mar", "2018")["c"]),
            "in a number": quoted("DoubleQuote", {"t": "Str", "c": "1"}),
            "single, in feet": quoted("SingleQuote", *text("Tis", "5")["c"]),
            "in a word": quoted("DoubleQuote", WORD),
        }.items():
            with self.subTest(case):
                self.assertEqual(primed(element("Para", node)), element("Para", node))

    def test_keeps_a_quotation_feet_and_inches_end_but_in_a_str(self):
        for case, (node, expected) in {
            "single": (
                quoted("SingleQuote", {"t": "Str", "c": "6’2"}),
                quoted("SingleQuote", {"t": "Str", "c": "6′2"}),
            ),
            "in an emphasis": (
                quoted("DoubleQuote", element("Emph", {"t": "Str", "c": "6’2"})),
                quoted("DoubleQuote", element("Emph", {"t": "Str", "c": "6′2"})),
            ),
        }.items():
            with self.subTest(case):
                self.assertEqual(
                    primed(element("Para", node)), element("Para", expected)
                )

    def test_leaves_the_marks_unasked(self):
        self.assertEqual(transformed(text("5’10“")), text("5’10“"))


def header(identifier, *inlines):
    return element("Header", 2, [identifier, [], []], list(inlines))


class TestIds(unittest.TestCase):
    def test_gives_each_heading_its_plain_reading_s_id_wherever_it_stands(self):
        smart = [
            header("before--after", WORD),
            element("BlockQuote", header("a", WORD)),
        ]
        plain = [header("before----after", WORD), element("BlockQuote", header("b"))]
        self.assertEqual(
            docx_filter.with_ids(smart, plain),
            [header("before----after", WORD), element("BlockQuote", header("b", WORD))],
        )
