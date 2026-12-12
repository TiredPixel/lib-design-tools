"""tools/docx-txt, which reads a Word file as text for git's textconv."""

import io
import unittest
import zipfile

import tools_loader

docx_txt = tools_loader.load("docx-txt")

NAMESPACE = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def package(body, styles="", numbering=""):
    """A Word package holding `body` and the styles and lists given."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(
            "word/document.xml",
            f"<w:document {NAMESPACE}><w:body>{body}</w:body></w:document>",
        )
        z.writestr("word/styles.xml", f"<w:styles {NAMESPACE}>{styles}</w:styles>")
        z.writestr(
            "word/numbering.xml", f"<w:numbering {NAMESPACE}>{numbering}</w:numbering>"
        )
    return zipfile.ZipFile(buffer)


def lines(*arguments, **parts):
    return list(docx_txt.lines(package(*arguments, **parts)))


def run(text):
    return f"<w:r><w:t xml:space='preserve'>{text}</w:t></w:r>"


def paragraph(text, style=None, num=None, ilvl=None):
    properties = "" if style is None else f"<w:pStyle w:val='{style}'/>"
    if num is not None:
        properties += (
            f"<w:numPr><w:ilvl w:val='{ilvl}'/><w:numId w:val='{num}'/></w:numPr>"
        )
    return f"<w:p><w:pPr>{properties}</w:pPr>{run(text)}</w:p>"


def level(ilvl, text, numbering="decimal", extra=""):
    return (
        f"<w:lvl w:ilvl='{ilvl}'><w:start w:val='1'/><w:numFmt w:val='{numbering}'/>"
        f"{extra}<w:lvlText w:val='{text}'/></w:lvl>"
    )


def num(num_id, abstract, overrides=""):
    return (
        f"<w:num w:numId='{num_id}'><w:abstractNumId w:val='{abstract}'/>"
        f"{overrides}</w:num>"
    )


# One decimal level, the list behind numId 1.
DECIMAL = f"<w:abstractNum w:abstractNumId='0'>{level(0, '%1.')}</w:abstractNum>" + num(
    1, 0
)


class TestLines(unittest.TestCase):
    def test_labels_style_linked_levels_restarting_under_the_level_above(self):
        styles = (
            "<w:style w:type='paragraph' w:styleId='Heading1'><w:pPr><w:numPr>"
            "<w:numId w:val='1'/></w:numPr></w:pPr></w:style>"
            "<w:style w:type='paragraph' w:styleId='Heading2'>"
            "<w:basedOn w:val='Heading1'/><w:pPr><w:numPr><w:ilvl w:val='1'/>"
            "</w:numPr></w:pPr></w:style>"
            "<w:style w:type='paragraph' w:styleId='Heading3'>"
            "<w:basedOn w:val='Heading2'/><w:pPr><w:numPr><w:ilvl w:val='2'/>"
            "</w:numPr></w:pPr></w:style>"
            "<w:style w:type='numbering' w:styleId='Clauses'><w:pPr><w:numPr>"
            "<w:numId w:val='2'/></w:numPr></w:pPr></w:style>"
        )
        numbering = (
            "<w:abstractNum w:abstractNumId='0'><w:numStyleLink w:val='Clauses'/>"
            "</w:abstractNum>"
            "<w:abstractNum w:abstractNumId='1'><w:styleLink w:val='Clauses'/>"
            + level(0, "%1.")
            + level(1, "%1.%2")
            + level(2, "(%3)", "lowerLetter", "<w:suff w:val='space'/>")
            + "</w:abstractNum>"
            + num(1, 0)
            + num(2, 1)
        )
        body = "".join(
            paragraph(text, style)
            for text, style in [
                ("Definitions", "Heading1"),
                ("Terms", "Heading2"),
                ("first", "Heading3"),
                ("second", "Heading3"),
                ("Meaning", "Heading2"),
                ("Payment", "Heading1"),
                ("Price", "Heading2"),
                ("third", "Heading3"),
                # A style styles.xml does not define.
                ("Signed", "BodyText"),
            ]
        )
        self.assertEqual(
            lines(body, styles, numbering),
            [
                "1.\tDefinitions",
                "1.1\tTerms",
                "(a) first",
                "(b) second",
                "1.2\tMeaning",
                "2.\tPayment",
                "2.1\tPrice",
                "(a) third",
                "Signed",
            ],
        )

    def test_restarts_a_level_by_override_only_where_its_list_first_numbers_it(self):
        numbering = (
            "<w:abstractNum w:abstractNumId='0'>"
            + level(0, "%1.")
            + level(1, "%1.%2")
            + "</w:abstractNum>"
            + num(1, 0)
            + num(
                2,
                0,
                "<w:lvlOverride w:ilvl='1'><w:startOverride w:val='5'/>"
                "</w:lvlOverride>",
            )
        )
        body = "".join(
            paragraph(n, num=n, ilvl=i)
            for n, i in ((1, 0), (2, 1), (2, 1), (1, 0), (2, 1))
        )
        self.assertEqual(
            lines(body, numbering=numbering),
            ["1.\t1", "1.5\t2", "1.6\t2", "2.\t1", "2.1\t2"],
        )

    def test_writes_every_number_in_a_legal_level_as_decimal(self):
        numbering = (
            "<w:abstractNum w:abstractNumId='0'>"
            + level(0, "Article %1", "upperRoman", "<w:suff w:val='space'/>")
            + level(1, "%1.%2", "lowerLetter", "<w:isLgl/>")
            + "</w:abstractNum>"
            + num(1, 0)
        )
        body = "".join(paragraph("x", num=1, ilvl=i) for i in (0, 0, 1))
        self.assertEqual(
            lines(body, numbering=numbering), ["Article I x", "Article II x", "2.1\tx"]
        )

    def test_writes_a_numbered_ref_as_its_bookmarks_label(self):
        field = (
            "<w:r><w:fldChar w:fldCharType='begin'/></w:r>"
            "<w:r><w:instrText xml:space='preserve'> REF _Ref1 \\r \\h </w:instrText>"
            "</w:r><w:r><w:fldChar w:fldCharType='separate'/></w:r>"
            + run("9")
            + "<w:r><w:fldChar w:fldCharType='end'/></w:r>"
        )
        body = (
            f"<w:p>{run('See clause ')}{field}{run(' (')}"
            "<w:fldSimple w:instr=' REF _Ref1 \\h '>"
            + run("Payment")
            + f"</w:fldSimple>{run(')')}"
            # A bookmark on no numbered paragraph.
            + "<w:fldSimple w:instr=' REF _Ref2 \\w \\h '>"
            + run(", clause 0")
            + "</w:fldSimple></w:p>"
            + paragraph("Definitions", num=1, ilvl=0)
            + "<w:bookmarkStart w:id='0' w:name='_Ref1'/>"
            + paragraph("Payment", num=1, ilvl=0)
        )
        self.assertEqual(
            lines(body, numbering=DECIMAL),
            ["See clause 2 (Payment), clause 0", "1.\tDefinitions", "2.\tPayment"],
        )

    def test_accepts_tracked_changes(self):
        def numbered(mark, content):
            return (
                "<w:p><w:pPr><w:numPr><w:ilvl w:val='0'/><w:numId w:val='1'/>"
                f"</w:numPr><w:rPr>{mark}</w:rPr></w:pPr>{content}</w:p>"
            )

        body = (
            paragraph("one", num=1, ilvl=0)
            + numbered(
                "<w:del w:id='1'/>",
                "<w:del w:id='2'><w:r><w:delText>gone</w:delText></w:r></w:del>",
            )
            + numbered(
                "<w:moveFrom w:id='3'/>",
                f"<w:moveFrom w:id='4'>{run('moved')}</w:moveFrom>",
            )
            + numbered(
                "",
                run("kept ")
                + f"<w:ins w:id='5'>{run('added')}</w:ins>"
                + "<w:del w:id='6'><w:r><w:delText> dropped</w:delText></w:r></w:del>",
            )
            + numbered(
                "<w:moveTo w:id='7'/>", f"<w:moveTo w:id='8'>{run('moved')}</w:moveTo>"
            )
        )
        self.assertEqual(
            lines(body, numbering=DECIMAL), ["1.\tone", "2.\tkept added", "3.\tmoved"]
        )

    def test_writes_a_symbol_as_its_character(self):
        symbol = "<w:r><w:sym w:font='Symbol' w:char='F0B0'/></w:r>"
        self.assertEqual(
            lines(f"<w:p>{run('20')}{symbol}{run('C')}</w:p>"), ["20\uf0b0C"]
        )
