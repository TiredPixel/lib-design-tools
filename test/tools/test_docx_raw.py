"""tools/docx-raw, the pandoc filter tools/docx-render runs last for every document."""

import contextlib
import io
import json
import unittest
import unittest.mock

import tools_loader

raw = tools_loader.load("docx-raw")

PREFIX = "docx-raw: raw html, which the DOCX writer drops: "


def element(tag, *content):
    return {"t": tag, "c": list(content)}


def raw_element(tag, raw_format, text):
    return {"t": tag, "c": [raw_format, text]}


def word(text):
    return {"t": "Str", "c": text}


class TestDropped(unittest.TestCase):
    def test_yields_each_raw_html_block_and_inline(self):
        node = [
            raw_element("RawBlock", "html", "<div>\n"),
            element("Para", word("a"), raw_element("RawInline", "html", "<br>")),
        ]
        self.assertEqual(
            list(raw.dropped(node)), [("html", "<div>\n"), ("html", "<br>")]
        )

    def test_passes_html_holding_only_comments_and_whitespace(self):
        node = [
            raw_element("RawBlock", "html", "<!--\na\n--> <!-- b -->\n"),
            element("Para", raw_element("RawInline", "html", "<!-->")),
            raw_element("RawBlock", "html", "<!-- c --!>\n"),
        ]
        self.assertEqual(list(raw.dropped(node)), [])

    def test_yields_html_holding_a_comment_and_anything_else(self):
        node = [
            raw_element("RawBlock", "html", "<!-- a --> <b>x</b>\n"),
            raw_element("RawBlock", "html", "<!-- unclosed\n"),
            # The comment ends where HTML5 ends it, leaving the text after it.
            raw_element("RawBlock", "html", "<!-->\nLost?\n-->\n"),
        ]
        self.assertEqual(
            [text for _, text in raw.dropped(node)],
            ["<!-- a --> <b>x</b>\n", "<!-- unclosed\n", "<!-->\nLost?\n-->\n"],
        )

    def test_passes_openxml_which_the_writer_keeps(self):
        node = raw_element("RawInline", "openxml", "<w:br/>")
        self.assertEqual(list(raw.dropped(node)), [])

    def test_yields_a_comment_in_any_other_format(self):
        node = raw_element("RawInline", "html5", "<!-- x -->")
        self.assertEqual(list(raw.dropped(node)), [("html5", "<!-- x -->")])

    def test_reaches_raw_markup_wherever_it_stands(self):
        note = element("Note", element("Para", raw_element("RawInline", "html", "<i>")))
        node = element("BulletList", [element("Plain", note)])
        self.assertEqual(list(raw.dropped(node)), [("html", "<i>")])

    def test_reads_a_metadata_key_named_t_as_a_key(self):
        meta = {"t": {"t": "MetaBlocks", "c": [raw_element("RawBlock", "html", "<p>")]}}
        self.assertEqual(list(raw.dropped(meta)), [("html", "<p>")])


class TestMain(unittest.TestCase):
    def run_main(self, text):
        """The exit status, stdout and stderr of the filter handed `text`."""
        out, err = io.StringIO(), io.StringIO()
        status = 0
        with (
            unittest.mock.patch("sys.stdin", io.StringIO(text)),
            unittest.mock.patch("sys.stdout", out),
            contextlib.redirect_stderr(err),
        ):
            try:
                raw.main()
            except SystemExit as exit_:
                status = exit_.code
        return status, out.getvalue(), err.getvalue()

    def test_writes_a_document_holding_nothing_dropped_back_as_read(self):
        # Spaced and ordered as json.dump would not write it, so a document parsed
        # and written again would differ.
        text = (
            '{ "blocks" : [ {"c": ["html", "<!-- x -->\\n"], "t": "RawBlock"},'
            ' {"t":"Para","c":[{"t":"Str","c":"\\u00e9"}]} ],'
            ' "pandoc-api-version": [1,23], "meta": {} }\n'
        )
        self.assertEqual(self.run_main(text), (0, text, ""))

    def test_refuses_each_raw_element_dropped_writing_nothing(self):
        document = {
            "pandoc-api-version": [1, 23],
            "meta": {},
            "blocks": [
                raw_element("RawBlock", "html", '<div lang="cs">\nPraha\n</div>\n'),
                element("Para", raw_element("RawInline", "html", "<sup>")),
            ],
        }
        self.assertEqual(
            self.run_main(json.dumps(document)),
            (
                1,
                "",
                f'{PREFIX}"<div lang=\\"cs\\">\\nPraha\\n</div>\\n"\n{PREFIX}"<sup>"\n',
            ),
        )

    def test_quotes_text_beyond_ascii_as_written(self):
        document = {
            "pandoc-api-version": [1, 23],
            "meta": {},
            "blocks": [raw_element("RawBlock", "html", "<p>hlavní</p>\n")],
        }
        status, _, err = self.run_main(json.dumps(document))
        self.assertEqual((status, err), (1, f'{PREFIX}"<p>hlavní</p>\\n"\n'))
