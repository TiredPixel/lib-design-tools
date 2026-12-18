"""tools/ooxml-check, on packages built in each test."""

import contextlib
import io
import pathlib
import re
import struct
import zipfile

import docx_fixture
import temp_tree
import tools_loader
import ttf_fixture

ooxml_check = tools_loader.load("ooxml-check")

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
RELS = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'
MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml"
STYLES = (
    f"<w:styles {W}>"
    '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="A" w:hAnsi="A" w:cs="A"/>'
    "</w:rPr></w:rPrDefault></w:docDefaults>"
    '<w:style w:type="paragraph" w:styleId="Normal"/>'
    '<w:style w:type="paragraph" w:styleId="Heading1"><w:basedOn w:val="Normal"/>'
    '<w:next w:val="Normal"/><w:link w:val="Heading1Char"/>'
    "<w:rPr><w:b/></w:rPr></w:style>"
    '<w:style w:type="character" w:styleId="Heading1Char"><w:link w:val="Heading1"/>'
    "<w:rPr><w:b/></w:rPr></w:style>"
    "</w:styles>"
)
NUMBERING = (
    f'<w:numbering {W}><w:abstractNum w:abstractNumId="1"/>'
    '<w:num w:numId="1"><w:abstractNumId w:val="1"/></w:num></w:numbering>'
)
FONTS = f'<w:fonts {W}><w:font w:name="A"/></w:fonts>'
DOCUMENT = (
    f'<w:document {W} {R}><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/>'
    '<w:numPr><w:numId w:val="1"/></w:numPr></w:pPr>'
    '<w:hyperlink r:id="rId1"/></w:p></w:body></w:document>'
)
DOCUMENT_RELS = (
    f"<Relationships {RELS}>"
    '<Relationship Id="rId1" Target="styles.xml" Type="t"/>'
    '<Relationship Id="rId2" Target="https://example.org/" TargetMode="External" '
    'Type="t"/></Relationships>'
)
TYPES = "[Content_Types].xml"
PARTS = {
    "[Content_Types].xml": (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-'
        'package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="{ooxml_check.GENERIC}"/>'
        '<Default Extension="png" ContentType="image/png"/>'
        + "".join(
            f'<Override PartName="/{part}" ContentType="{MAIN}.{kind}+xml"/>'
            for part, kind in (
                ("word/document.xml", "document.main"),
                ("word/styles.xml", "styles"),
                ("word/numbering.xml", "numbering"),
                ("word/fontTable.xml", "fontTable"),
                ("word/glossary/document.xml", "document.glossary"),
                ("word/glossary/styles.xml", "styles"),
                ("word/glossary/numbering.xml", "numbering"),
                ("word/glossary/fontTable.xml", "fontTable"),
            )
        )
        + "</Types>"
    ),
    "_rels/.rels": (
        f'<Relationships {RELS}><Relationship Id="rId1" '
        'Target="word/document.xml" Type="t"/></Relationships>'
    ),
    "word/document.xml": DOCUMENT,
    "word/_rels/document.xml.rels": DOCUMENT_RELS,
    "word/styles.xml": STYLES,
    "word/numbering.xml": NUMBERING,
    "word/fontTable.xml": FONTS,
    "word/media/image1.png": "png",
    "word/glossary/document.xml": f"<w:glossaryDocument {W}/>",
    "word/glossary/styles.xml": STYLES,
    "word/glossary/numbering.xml": NUMBERING,
    "word/glossary/fontTable.xml": FONTS,
}


# The package's properties: a core one, an app one, one of Word's statistics, an
# app element holding others, which names no property, and custom ones, the first
# indented, as a hand-written layer may be.
PROPERTIES = {
    "docProps/core.xml": (
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
        'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        "<dc:title>Q&amp;A</dc:title><dc:creator/></cp:coreProperties>"
    ),
    "docProps/app.xml": (
        '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
        'extended-properties"><Company>Example Ltd</Company><Pages>2</Pages>'
        "<HeadingPairs><x>y</x></HeadingPairs></Properties>"
    ),
    "docProps/custom.xml": (
        '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
        'custom-properties" xmlns:vt="http://schemas.openxmlformats.org/'
        'officeDocument/2006/docPropsVTypes"><property name="Version">\n    '
        '<vt:lpwstr>1.0</vt:lpwstr>\n  </property><property name="Summary">'
        "<vt:lpwstr>the annual REPORT</vt:lpwstr></property></Properties>"
    ),
}


def field(instruction, result="", separated=True):
    """A complex field running INSTRUCTION, storing RESULT where SEPARATED."""
    separator = '<w:r><w:fldChar w:fldCharType="separate"/></w:r>' if separated else ""
    return (
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f"<w:r><w:instrText>{instruction}</w:instrText></w:r>{separator}{result}"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    )


def shown(*texts):
    return "<w:r>" + "".join(f"<w:t>{t}</w:t>" for t in texts) + "</w:r>"


def font(family, subfamily):
    """A TrueType file holding only a name table naming FAMILY and SUBFAMILY."""
    return ttf_fixture.font(
        {
            b"name": ttf_fixture.name_table(
                (3, 1, 0x409, 1, family), (3, 1, 0x409, 2, subfamily)
            )
        }
    )


class OoxmlCheckTest(temp_tree.TempTreeTestCase):
    def package(self, **changes):
        """The template, each part in CHANGES set to its text, or left out for None.

        A part left out loses its Override too, as a template without it has none.
        """
        parts = {k: v for k, v in {**PARTS, **changes}.items() if v is not None}
        for name in (k for k, v in changes.items() if v is None and TYPES in parts):
            parts[TYPES] = re.sub(
                f'<Override PartName="/{re.escape(name)}"[^>]*/>', "", parts[TYPES]
            )
        path = self.root / "a.dotx"
        docx_fixture.write(path, parts)
        return path

    def fonts(self, name="fonts", faces=(("A", "Regular"), ("A", "Bold"))):
        """A directory NAME of FACES, each (family, subfamily) in FAMILY-SUBFAMILY.ttf.

        By default, the regular and bold faces of A, as STYLES needs.
        """
        fonts = self.root / name
        fonts.mkdir()
        for family, subfamily in faces:
            (fonts / f"{family}-{subfamily}.ttf").write_bytes(font(family, subfamily))
        return fonts

    def check(self, *arguments):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            status = ooxml_check.main([str(a) for a in arguments])
        return status, stderr.getvalue().splitlines()

    def refused(self, *arguments):
        """The message ooxml-check stops with."""
        with self.assertRaises(SystemExit) as stop:
            ooxml_check.main([str(a) for a in arguments])
        return stop.exception.code

    def assertProblems(self, path, *problems, arguments=()):
        status, lines = self.check(*arguments, path)
        self.assertEqual(lines[:-1], [f"ooxml-check: {path}: {p}" for p in problems])
        self.assertEqual(status, 1 if problems else 0)
        self.assertEqual(
            lines[-1],
            f"ooxml-check: checked 1 template(s): {len(problems)} problem(s)",
        )

    def test_a_consistent_template_passes(self):
        self.assertProblems(self.package())

    def test_a_template_that_is_no_regular_file(self):
        self.assertEqual(
            self.refused(pathlib.Path("/dev/zero")),
            "ooxml-check: /dev/zero: not a regular file",
        )

    def test_a_directory_entry_is_no_part(self):
        path = self.package()
        with zipfile.ZipFile(path, "a") as archive:
            for directory in ("word/", "word/media/", "word/glossary/"):
                archive.writestr(directory, "")
        self.assertProblems(path)

    def test_a_template_holding_a_part_twice(self):
        path = self.package()
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("Word/Styles.xml", STYLES)
        self.assertEqual(
            self.refused(path), f"ooxml-check: {path}: holds word/styles.xml twice"
        )

    def test_a_part_named_with_control_characters_is_shown_escaped(self):
        name = "word/media/\x1b]52;c;eA==\x07\x9b\u202e.svg"
        shown = "word/media/\\x1b]52;c;eA==\\x07\\x9b\\u202e.svg"
        path = self.package(**{name: "svg"})
        self.assertProblems(path, f"{shown}: has no content type")
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr(name.upper(), "svg")
        self.assertEqual(
            self.refused(path), f"ooxml-check: {path}: holds {shown} twice"
        )

    def test_a_template_without_a_glossary_passes(self):
        glossary = {part: None for part in PARTS if part.startswith("word/glossary/")}
        self.assertProblems(self.package(**glossary))

    def test_a_part_without_a_content_type(self):
        self.assertProblems(
            self.package(**{"word/media/x.svg": "svg"}),
            "word/media/x.svg: has no content type",
        )

    def test_an_xml_part_only_the_generic_default_types(self):
        self.assertProblems(
            self.package(**{"word/footer1.xml": f"<w:ftr {W}/>"}),
            "word/footer1.xml: has no Override, only the application/xml Default",
        )

    def test_a_relationship_to_no_part(self):
        rels = DOCUMENT_RELS.replace('Target="styles.xml"', 'Target="gone.xml"')
        self.assertProblems(
            self.package(**{"word/_rels/document.xml.rels": rels}),
            "word/_rels/document.xml.rels: rId1 targets gone.xml, which is no part",
        )

    def test_a_relationship_id_the_rels_lacks(self):
        document = DOCUMENT.replace('r:id="rId1"', 'r:id="rId9"')
        self.assertProblems(
            self.package(**{"word/document.xml": document}),
            "word/document.xml: names rId9, which word/_rels/document.xml.rels does "
            "not hold",
        )

    def test_a_style_reference_of_the_wrong_type_or_missing(self):
        document = DOCUMENT.replace('"Heading1"', '"Heading1Char"')
        self.assertProblems(
            self.package(**{"word/document.xml": document}),
            "word/document.xml: pStyle: Heading1Char is no paragraph style",
        )
        styles = STYLES.replace('<w:next w:val="Normal"/>', '<w:next w:val="Gone"/>')
        self.assertProblems(
            self.package(**{"word/glossary/styles.xml": styles}),
            "word/glossary/styles.xml: Heading1: next: Gone is no paragraph style",
        )

    def test_a_list_not_defined(self):
        document = DOCUMENT.replace('<w:numId w:val="1"/>', '<w:numId w:val="2"/>')
        numbering = NUMBERING.replace(
            '<w:abstractNumId w:val="1"/>', '<w:abstractNumId w:val="3"/>'
        )
        self.assertProblems(
            self.package(
                **{"word/document.xml": document, "word/numbering.xml": numbering}
            ),
            "word/document.xml: numId 2 is not defined",
            "word/numbering.xml: num 1: abstractNum 3 is not defined",
        )

    def test_a_template_without_lists_needs_no_numbering(self):
        document = DOCUMENT.replace('<w:numPr><w:numId w:val="1"/></w:numPr>', "")
        self.assertProblems(
            self.package(**{"word/document.xml": document, "word/numbering.xml": None})
        )

    def test_a_reference_into_an_absent_part(self):
        self.assertProblems(
            self.package(**{"word/numbering.xml": None, "word/fontTable.xml": None}),
            "word/document.xml: numId 1 is not defined",
            "word/styles.xml: names font A, which fontTable.xml does not declare",
        )

    def test_a_font_not_declared(self):
        styles = STYLES.replace('w:cs="A"', 'w:cs="B"')
        self.assertProblems(
            self.package(**{"word/styles.xml": styles}),
            "word/styles.xml: names font B, which fontTable.xml does not declare",
        )

    def test_pandoc_style_ids(self):
        path = self.package()
        status, lines = self.check("--pandoc", path)
        self.assertEqual(status, 1)
        self.assertIn(
            f"ooxml-check: {path}: word/styles.xml: "
            "no paragraph style Abstract, which pandoc reads",
            lines,
        )

    def test_a_face_turned_off_is_not_looked_for(self):
        styles = STYLES.replace("<w:b/>", '<w:b w:val="0"/>')
        self.assertProblems(
            self.package(
                **{"word/styles.xml": styles, "word/glossary/styles.xml": styles}
            ),
            arguments=("--fonts", self.fonts(faces=[("A", "Regular")])),
        )

    def test_the_nearest_toggle_along_a_chain_wins(self):
        def style(style_id, based=None, toggles="<w:b/><w:i/><w:bCs/><w:iCs/>"):
            based_on = f'<w:basedOn w:val="{based}"/>' if based else ""
            return (
                f'<w:style w:type="paragraph" w:styleId="{style_id}">{based_on}'
                f"<w:rPr>{toggles}</w:rPr></w:style>"
            )

        def package(*chain):
            head = STYLES[: STYLES.index("<w:style ")]
            return self.package(
                **{
                    "word/document.xml": f"<w:document {W}/>",
                    "word/styles.xml": f"{head}{''.join(chain)}</w:styles>",
                    "word/glossary/styles.xml": None,
                }
            )

        # Only bold italic is shipped, so a repeat that cancelled would be reported.
        bold_italic = self.root / "bold-italic"
        bold_italic.mkdir()
        (bold_italic / "A.ttf").write_bytes(font("A", "Bold Italic"))
        self.assertProblems(
            package(style("One"), style("Two", "One"), style("Three", "Two")),
            arguments=("--fonts", bold_italic),
        )
        # Only regular is shipped, so the parent alone is reported, and a child turning
        # the toggles off is not.
        regular = self.root / "regular"
        regular.mkdir()
        (regular / "A.ttf").write_bytes(font("A", "Regular"))
        off = '<w:b w:val="0"/><w:i w:val="0"/><w:bCs w:val="0"/><w:iCs w:val="0"/>'
        self.assertProblems(
            package(style("One"), style("Off", "One", off)),
            *(
                f"word/styles.xml: One: {script} face ('A', True, True) is not shipped"
                for script in ("ascii", "hAnsi", "cs")
            ),
            arguments=("--fonts", regular),
        )

    def test_an_override_for_no_part_or_retyping_relationships(self):
        types = PARTS["[Content_Types].xml"].replace(
            "</Types>",
            '<Override PartName="/word/gone.xml" ContentType="application/xml"/>'
            '<Override PartName="/_rels/.rels" ContentType="application/xml"/></Types>',
        )
        self.assertProblems(
            self.package(**{"[Content_Types].xml": types}),
            "[Content_Types].xml: Override names word/gone.xml, which is no part",
            "[Content_Types].xml: Override types _rels/.rels as no relationships part",
        )

    def test_a_rels_default_of_another_type(self):
        types = PARTS[TYPES].replace(ooxml_check.RELS_TYPE, "text/plain")
        self.assertProblems(
            self.package(**{TYPES: types}),
            "[Content_Types].xml: Default types _rels/.rels as no relationships part",
            "[Content_Types].xml: Default types word/_rels/document.xml.rels as no "
            "relationships part",
        )
        # A Default every relationships part overrides types none of them.
        overrides = "".join(
            f'<Override PartName="/{part}" ContentType="{ooxml_check.RELS_TYPE}"/>'
            for part in ("_rels/.rels", "word/_rels/document.xml.rels")
        )
        self.assertProblems(
            self.package(**{TYPES: types.replace("</Types>", f"{overrides}</Types>")})
        )

    def test_an_override_without_a_content_type(self):
        types = PARTS["[Content_Types].xml"].replace(
            f'<Override PartName="/word/document.xml" ContentType="{MAIN}.document.'
            'main+xml"/>',
            '<Override PartName="/word/document.xml"/>',
        )
        self.assertProblems(
            self.package(**{"[Content_Types].xml": types}),
            "[Content_Types].xml: Override for /word/document.xml has no ContentType",
            f"word/document.xml: has no Override, only the {ooxml_check.GENERIC} "
            "Default",
        )

    def test_part_names_match_whatever_their_case(self):
        types = PARTS[TYPES].replace("/word/styles.xml", "/Word/Styles.xml")
        rels = DOCUMENT_RELS.replace('Target="styles.xml"', 'Target="Styles.XML"')
        self.assertProblems(
            self.package(**{TYPES: types, "word/_rels/document.xml.rels": rels})
        )

    def test_each_style_face_is_shipped(self):
        fonts = self.fonts(faces=[("A", "Regular")])
        path = self.package()
        self.assertProblems(
            path,
            *(
                f"{styles}: {style}: {script} face ('A', True, False) is not shipped"
                for styles in ("word/glossary/styles.xml", "word/styles.xml")
                for style in ("Heading1", "Heading1Char")
                for script in ("ascii", "hAnsi")
            ),
            arguments=("--fonts", fonts),
        )
        (fonts / "A-Bold.ttf").write_bytes(font("A", "Bold"))
        self.assertProblems(path, arguments=("--fonts", fonts))

    def test_an_east_asian_face_is_checked_where_named(self):
        styles = STYLES.replace(
            "<w:rPr><w:b/>", '<w:rPr><w:rFonts w:eastAsia="C"/><w:b/>', 1
        )
        table = FONTS.replace("</w:fonts>", '<w:font w:name="C"/></w:fonts>')
        self.assertProblems(
            self.package(**{"word/styles.xml": styles, "word/fontTable.xml": table}),
            "word/styles.xml: Heading1: eastAsia face ('C', True, False) is not "
            "shipped",
            arguments=("--fonts", self.fonts()),
        )

    def test_a_glossary_style_face_is_checked_on_its_own(self):
        styles = STYLES.replace('w:cs="A"', 'w:cs="A" w:eastAsia="C"')
        self.assertProblems(
            self.package(
                **{
                    "word/glossary/styles.xml": styles,
                    "word/glossary/fontTable.xml": FONTS.replace(
                        "</w:fonts>", '<w:font w:name="C"/></w:fonts>'
                    ),
                }
            ),
            *(
                f"word/glossary/styles.xml: {style}: eastAsia face ('C', {bold}, "
                "False) is not shipped"
                for style, bold in (
                    ("Normal", False),
                    ("Heading1", True),
                    ("Heading1Char", True),
                )
            ),
            arguments=("--fonts", self.fonts()),
        )

    def test_a_based_on_naming_no_style_is_reported_once(self):
        styles = STYLES.replace(
            '<w:basedOn w:val="Normal"/>', '<w:basedOn w:val="Gone"/>'
        )
        self.assertProblems(
            self.package(**{"word/styles.xml": styles}),
            "word/styles.xml: Heading1: basedOn: Gone is no paragraph style",
            arguments=("--fonts", self.fonts()),
        )

    def test_a_based_on_cycle(self):
        styles = STYLES.replace(
            'w:styleId="Normal"/>',
            'w:styleId="Normal"><w:basedOn w:val="Heading1"/></w:style>',
        )
        self.assertProblems(
            self.package(**{"word/styles.xml": styles}),
            *(
                f"word/styles.xml: {name}: basedOn: loops back to {name}"
                for name in ("Normal", "Heading1")
            ),
            arguments=("--fonts", self.fonts()),
        )

    def test_a_reference_without_a_value(self):
        document = DOCUMENT.replace('<w:pStyle w:val="Heading1"/>', "<w:pStyle/>")
        self.assertProblems(
            self.package(**{"word/document.xml": document}),
            "word/document.xml: pStyle: has no w:val",
        )
        styles = STYLES.replace('<w:basedOn w:val="Normal"/>', "<w:basedOn/>")
        self.assertProblems(
            self.package(**{"word/styles.xml": styles}),
            "word/styles.xml: Heading1: basedOn: has no w:val",
            arguments=("--fonts", self.fonts()),
        )

    def test_a_style_without_a_type_is_a_paragraph_style(self):
        styles = STYLES.replace(
            'w:type="paragraph" w:styleId="Normal"', 'w:styleId="Normal"'
        )
        self.assertProblems(self.package(**{"word/styles.xml": styles}))

    def test_a_table_condition_without_a_type(self):
        # Beside a typed one, so the face check passes over the untyped one rather than
        # sorting it with the types.
        styles = STYLES.replace(
            "</w:styles>",
            '<w:style w:type="table" w:styleId="Grid"><w:tblStylePr w:type="firstRow">'
            "<w:rPr><w:b/></w:rPr></w:tblStylePr><w:tblStylePr><w:rPr><w:i/>"
            "</w:rPr></w:tblStylePr></w:style></w:styles>",
        )
        self.assertProblems(
            self.package(**{"word/styles.xml": styles}),
            "word/styles.xml: Grid: tblStylePr has no w:type",
            arguments=("--fonts", self.fonts()),
        )

    def test_a_style_id_held_twice(self):
        styles = STYLES.replace(
            "</w:styles>", '<w:style w:type="paragraph" w:styleId="Normal"/></w:styles>'
        )
        self.assertProblems(
            self.package(**{"word/styles.xml": styles}),
            "word/styles.xml: Normal: styleId is held by 2 styles",
            arguments=("--fonts", self.fonts()),
        )

    def test_a_list_id_held_twice(self):
        num = '<w:num w:numId="1"><w:abstractNumId w:val="1"/></w:num>'
        numbering = (
            f'<w:numbering {W}><w:abstractNum w:abstractNumId="1"/>'
            f'<w:abstractNum w:abstractNumId="1"/>{num}{num}</w:numbering>'
        )
        self.assertProblems(
            self.package(**{"word/numbering.xml": numbering}),
            "word/numbering.xml: abstractNumId 1 is held by 2 abstractNums",
            "word/numbering.xml: numId 1 is held by 2 nums",
        )

    def test_a_list_without_an_abstract_or_a_value(self):
        for numbering, problem in (
            (
                NUMBERING.replace('<w:abstractNumId w:val="1"/>', ""),
                "num 1: has no abstractNumId",
            ),
            (
                NUMBERING.replace('<w:abstractNumId w:val="1"/>', "<w:abstractNumId/>"),
                "num 1: abstractNumId has no w:val",
            ),
        ):
            with self.subTest(problem=problem):
                self.assertProblems(
                    self.package(**{"word/numbering.xml": numbering}),
                    f"word/numbering.xml: {problem}",
                )
        document = DOCUMENT.replace('<w:numId w:val="1"/>', "<w:numId/>")
        self.assertProblems(
            self.package(**{"word/document.xml": document}),
            "word/document.xml: numId has no w:val",
        )

    def test_content_types_missing_or_without_their_attributes(self):
        self.assertProblems(
            self.package(**{"[Content_Types].xml": None}),
            "[Content_Types].xml: is missing, so no part has a content type",
        )
        types = PARTS["[Content_Types].xml"].replace(
            "</Types>",
            '<Default ContentType="image/gif"/><Override ContentType="x"/></Types>',
        )
        self.assertProblems(
            self.package(**{"[Content_Types].xml": types}),
            "[Content_Types].xml: Default has no Extension",
            "[Content_Types].xml: Override has no PartName",
        )

    def test_a_relationship_without_an_id_or_a_target(self):
        for attribute, name in (
            ('Id="rId2" ', "Id"),
            ('Target="styles.xml" ', "Target"),
        ):
            with self.subTest(name=name):
                rels = DOCUMENT_RELS.replace(attribute, "")
                self.assertProblems(
                    self.package(**{"word/_rels/document.xml.rels": rels}),
                    f"word/_rels/document.xml.rels: Relationship has no {name}",
                )

    def test_a_package_without_its_rels(self):
        self.assertProblems(
            self.package(**{"_rels/.rels": None}),
            "_rels/.rels: is missing, so the package names no document",
        )

    def test_a_list_definition_without_its_id(self):
        numbering = NUMBERING.replace(' w:abstractNumId="1"/>', "/>").replace(
            '<w:num w:numId="1">', "<w:num>"
        )
        self.assertProblems(
            self.package(**{"word/numbering.xml": numbering}),
            "word/document.xml: numId 1 is not defined",
            "word/numbering.xml: abstractNum has no w:abstractNumId",
            "word/numbering.xml: num has no w:numId",
        )

    def test_a_part_without_its_rels(self):
        self.assertProblems(
            self.package(**{"word/_rels/document.xml.rels": None}),
            "word/document.xml: names rId1, which word/_rels/document.xml.rels does "
            "not hold",
        )

    def test_a_template_that_is_not_a_zip_or_not_xml(self):
        bad = self.root / "b.dotx"
        bad.write_bytes(b"not a zip")
        self.assertEqual(
            self.refused(bad), f"ooxml-check: {bad}: not a zip: File is not a zip file"
        )
        gone = self.root / "gone.dotx"
        self.assertEqual(
            self.refused(gone), f"ooxml-check: {gone}: No such file or directory"
        )
        for text, error in (
            ("<w:styles", "unclosed token"),
            ('<?xml version="1.0" encoding="bogus"?><a/>', "unknown encoding"),
        ):
            with self.subTest(error=error):
                path = self.package(**{"word/styles.xml": text})
                self.assertTrue(
                    self.refused(path).startswith(
                        f"ooxml-check: {path}: word/styles.xml: not XML: {error}"
                    )
                )

    def test_a_zip_whose_member_cannot_be_read(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("a.xml", "<a/>")
        whole = buffer.getvalue()
        # Marked encrypted in the central directory, which zipfile raises no BadZipFile
        # for.
        flags = whole.rindex(b"PK\x01\x02") + 8
        bad = self.root / "b.dotx"
        bad.write_bytes(whole[:flags] + struct.pack("<H", 1) + whole[flags + 2 :])
        self.assertTrue(
            self.refused(bad).startswith(f"ooxml-check: {bad}: not a zip: ")
        )

    def test_a_fonts_directory_that_is_missing(self):
        path = self.package(**{"word/media/x.svg": "svg"})
        fonts = self.root / "gone"
        self.assertEqual(
            self.check("--fonts", fonts, path),
            (
                1,
                [
                    f"ooxml-check: {fonts}: No such file or directory",
                    f"ooxml-check: {path}: word/media/x.svg: has no content type",
                    "ooxml-check: checked 1 template(s): 2 problem(s)",
                ],
            ),
        )

    def test_a_font_named_with_control_characters_is_shown_escaped(self):
        fonts = self.fonts()
        (fonts / "\x1b]52;c;eA==\x07.ttf").write_bytes(b"junk")
        status, lines = self.check("--fonts", fonts, self.package())
        self.assertEqual(status, 1)
        self.assertTrue(
            lines[0].startswith(
                f"ooxml-check: {fonts}/\\x1b]52;c;eA==\\x07.ttf: not a TrueType font"
            ),
            lines[0],
        )

    def test_a_font_that_is_not_truetype(self):
        fonts = self.fonts()
        (fonts / "B.ttf").write_bytes(b"junk")
        path = self.package()
        status, lines = self.check("--fonts", fonts, path)
        self.assertEqual(status, 1)
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(
            lines[0].startswith(f"ooxml-check: {fonts / 'B.ttf'}: not a TrueType font"),
            lines[0],
        )

    def fields(self, *fields):
        """The template with PROPERTIES, its body's first paragraph ending on FIELDS."""
        overrides = "".join(
            f'<Override PartName="/{part}" ContentType="application/x"/>'
            for part in PROPERTIES
        )
        document = DOCUMENT.replace("</w:p>", "".join(fields) + "</w:p>")
        return self.package(
            **PROPERTIES,
            **{
                TYPES: PARTS[TYPES].replace("</Types>", overrides + "</Types>"),
                "word/document.xml": document,
            },
        )

    def test_each_property_field_shows_its_property(self):
        self.assertProblems(
            self.fields(
                field(' DOCPROPERTY "Title" ', shown("Q&amp;", "A")),
                field(" docproperty company \\* MERGEFORMAT ", shown("Example Ltd")),
                field("DOCPROPERTY Pages", shown("2")),
                field('DOCPROPERTY "Author"'),
                field(" PAGE ", shown("1")),
                '<w:fldSimple w:instr=" DOCPROPERTY Version ">'
                f"{shown('1.0')}</w:fldSimple>",
            )
        )

    def test_a_property_field_showing_another_value(self):
        self.assertProblems(
            self.fields(
                field('DOCPROPERTY "Title"', shown("Old")),
                field("DOCPROPERTY Company", separated=False),
                field("DOCPROPERTY Author", shown("Someone")),
                '<w:fldSimple w:instr="DOCPROPERTY Version"/>',
            ),
            "word/document.xml: DOCPROPERTY Title shows 'Old', not 'Q&A'",
            "word/document.xml: DOCPROPERTY Company shows '', not 'Example Ltd'",
            "word/document.xml: DOCPROPERTY Author shows 'Someone', not ''",
            "word/document.xml: DOCPROPERTY Version shows '', not '1.0'",
        )

    def test_a_property_field_cased_by_its_switches(self):
        """Each shows its value as Word's \\* switches case it, whatever their case."""
        self.assertProblems(
            self.fields(
                field("DOCPROPERTY Summary \\* Upper", shown("THE ANNUAL REPORT")),
                field('DOCPROPERTY "Summary" \\* Upper', shown("THE ANNUAL REPORT")),
                field("DOCPROPERTY Summary \\* lower", shown("the annual report")),
                field("DOCPROPERTY Summary \\* Caps", shown("The Annual REPORT")),
                field("DOCPROPERTY Summary \\* FirstCap", shown("The annual REPORT")),
                field(
                    "DOCPROPERTY Summary \\* CAPS \\* MERGEFORMAT",
                    shown("The Annual REPORT"),
                ),
                field("DOCPROPERTY Summary \\* CHARFORMAT", shown("the annual REPORT")),
            )
        )
        self.assertProblems(
            self.fields(
                field("DOCPROPERTY Summary \\* Upper", shown("the annual REPORT")),
                field("DOCPROPERTY Summary \\* Caps", shown("The annual REPORT")),
            ),
            "word/document.xml: DOCPROPERTY Summary shows 'the annual REPORT', not "
            "'THE ANNUAL REPORT'",
            "word/document.xml: DOCPROPERTY Summary shows 'The annual REPORT', not "
            "'The Annual REPORT'",
        )

    def test_a_property_field_with_an_unsupported_switch(self):
        self.assertProblems(
            self.fields(field("DOCPROPERTY Pages \\* Roman", shown("II"))),
            "word/document.xml: DOCPROPERTY Pages: unsupported switch \\* Roman",
        )

    def test_a_property_field_the_package_sets_no_property_for(self):
        self.assertProblems(
            self.fields(
                field("DOCPROPERTY Verison", shown("1.0")),
                field("DOCPROPERTY HeadingPairs", shown("y")),
                field("DOCPROPERTY Manager"),
            ),
            "word/document.xml: DOCPROPERTY Verison: the package sets no such property",
            "word/document.xml: DOCPROPERTY HeadingPairs: the package sets no such "
            "property",
            "word/document.xml: DOCPROPERTY Manager: the package sets no such property",
        )

    def test_a_property_field_inside_another_fields_result(self):
        """Refused whatever the outer field, the inner one's text being its too."""
        title = field("DOCPROPERTY Title", shown("Q&amp;A"))
        nested = (
            "word/document.xml: DOCPROPERTY {}: unsupported inside the stored result "
            "of {{ {} }}"
        )
        self.assertProblems(
            self.fields(field(" DOCPROPERTY  Title ", title)),
            nested.format("Title", "DOCPROPERTY Title"),
        )
        self.assertProblems(
            self.fields(field("DOCPROPERTY Company", title)),
            nested.format("Title", "DOCPROPERTY Company"),
            "word/document.xml: DOCPROPERTY Company shows 'Q&A', not 'Example Ltd'",
        )
        self.assertProblems(
            self.fields(
                field("IF 1 = 1 x", title),
                f'<w:fldSimple w:instr="PAGE">{title}</w:fldSimple>',
                field("PAGE", '<w:fldSimple w:instr="DOCPROPERTY Pages"/>'),
            ),
            nested.format("Title", "IF 1 = 1 x"),
            nested.format("Title", "PAGE"),
            nested.format("Pages", "PAGE"),
        )

    def test_a_property_field_inside_another_fields_instruction(self):
        """Checked as any other, Word taking its result as part of that instruction."""
        instruction = '<w:r><w:instrText xml:space="preserve">{}</w:instrText></w:r>'
        outer = (
            '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            + instruction.format('IF "')
            + "{}"
            + instruction.format('" = "" x y')
            + '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            + shown("y")
            + '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        )
        self.assertProblems(
            self.fields(outer.format(field("DOCPROPERTY Title", shown("Q&amp;A"))))
        )
        self.assertProblems(
            self.fields(outer.format(field("DOCPROPERTY Title", shown("Old")))),
            "word/document.xml: DOCPROPERTY Title shows 'Old', not 'Q&A'",
        )

    def test_property_fields_go_unchecked_with_no_fields(self):
        path = self.fields(field("DOCPROPERTY Title", shown("Old")))
        self.assertProblems(path, arguments=("--no-fields",))
