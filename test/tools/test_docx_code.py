"""tools/docx-code, the pandoc filter tools/docx-render runs for every document."""

import io
import json
import unittest
import unittest.mock

import tools_loader

code = tools_loader.load("docx-code")


def code_block(identifier, classes, attributes, text="x = 1"):
    return {"t": "CodeBlock", "c": [[identifier, classes, attributes], text]}


class TestPlain(unittest.TestCase):
    def test_drops_a_code_block_s_classes_and_keeps_the_rest(self):
        self.assertEqual(
            code.plain(code_block("listing", ["python", "numberLines"], [["a", "b"]])),
            code_block("listing", [], [["a", "b"]]),
        )

    def test_reaches_a_code_block_wherever_it_stands(self):
        nested = {
            "t": "BulletList",
            "c": [[{"t": "Note", "c": [code_block("", ["sh"], [])]}]],
        }
        self.assertEqual(
            code.plain(nested),
            {"t": "BulletList", "c": [[{"t": "Note", "c": [code_block("", [], [])]}]]},
        )

    def test_leaves_inline_code_and_every_other_element_as_it_is(self):
        node = {
            "t": "Para",
            "c": [{"t": "Code", "c": [["", ["python"], []], "x"]}],
        }
        self.assertEqual(code.plain(node), node)

    def test_reads_a_metadata_key_named_t_as_a_key(self):
        meta = {"t": {"t": "MetaBlocks", "c": [code_block("", ["sh"], [])]}}
        self.assertEqual(
            code.plain(meta),
            {"t": {"t": "MetaBlocks", "c": [code_block("", [], [])]}},
        )


class TestMain(unittest.TestCase):
    def test_writes_the_document_read_with_plain_code_blocks(self):
        document = {
            "pandoc-api-version": [1, 23],
            "meta": {},
            "blocks": [code_block("", ["python"], [])],
        }
        out = io.StringIO()
        with (
            unittest.mock.patch("sys.stdin", io.StringIO(json.dumps(document))),
            unittest.mock.patch("sys.stdout", out),
        ):
            code.main()
        document["blocks"] = [code_block("", [], [])]
        self.assertEqual(json.loads(out.getvalue()), document)
