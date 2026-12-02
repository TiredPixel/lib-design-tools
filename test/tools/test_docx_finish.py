"""tools/docx-finish, on the smallest template and pandoc output that carry each case.

Every document is finished from the same few template parts, so a miss is never one
document's defect but all of them at once, and reads as design.
"""

import contextlib
import io
import re
import sys
import unittest
import unittest.mock
import warnings
import xml.dom.minidom
import zipfile

import temp_tree
import tools_loader
from docx_fixture import (
    CORE_XML,
    CP,
    DC,
    GLOSSARY,
    GLOSSARY_RELS,
    H1,
    H2,
    LOGO,
    LOGO_P,
    NAMESPACES,
    PARAS,
    SECT_BODY,
    SECT_P,
    STYLES,
    SVG,
    SVG_LOGO_P,
    TYPES,
    control,
    cover_part,
    data_binding,
    field,
    header_xml,
    lvl,
    numbering_xml,
    output_parts,
    paragraph_style,
    relationships,
    shown,
    styles_xml,
    svg_blip,
    template_parts,
    write,
)

finish = tools_loader.load("docx-finish")

MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
WP14 = "http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing"
WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
WPG = "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"
VML = "urn:schemas-microsoft-com:vml"
XMLNS = "http://www.w3.org/2000/xmlns/"

FLAGS = {"number_headings": True, "new_page_chapters": True, "header_title": True}


def canon(fragment):
    """A fragment as the finisher writes it, parsed and written back."""
    doc = xml.dom.minidom.parseString(f"<w:x {NAMESPACES}>{fragment}</w:x>")
    return "".join(node.toxml() for node in doc.documentElement.childNodes)


def filled(style, prop, text):
    """A control as the finisher leaves it, holding `text`, out of placeholder state."""
    return canon(control(style, prop, text))


def meta(text):
    return (
        '<w:p><w:pPr><w:pStyle w:val="Meta"/></w:pPr><w:r>'
        f'<w:t xml:space="preserve">{text}</w:t></w:r></w:p>'
    )


def inline(prop, text):
    """A control bound to the core property `prop` alone, to stand in a paragraph."""
    sdt = control("Label", prop, text)
    return sdt[sdt.index("<w:sdt>") : sdt.index("</w:p>")]


def cell(content):
    """A one-cell table holding `content`, its cell's width set, as Word writes one."""
    return (
        '<w:tbl><w:tr><w:tc><w:tcPr><w:tcW w:w="4000" w:type="dxa"/></w:tcPr>'
        f"{content}</w:tc></w:tr></w:tbl>"
    )


def text_box(content):
    """A paragraph holding a text box of `content` as Word saves one.

    A shape for readers that draw one, and a VML copy of it for those that do not.
    """
    return (
        '<w:p><w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
        '<wp:inline><wp:docPr id="5" name="box"/><wps:wsp><wps:cNvPr id="5" '
        f'name="box"/><wps:txbx><w:txbxContent>{content}</w:txbxContent></wps:txbx>'
        "</wps:wsp></wp:inline></w:drawing></mc:Choice><mc:Fallback><w:pict>"
        f"<v:shape><v:textbox><w:txbxContent>{content}</w:txbxContent></v:textbox>"
        "</v:shape></w:pict></mc:Fallback></mc:AlternateContent></w:r></w:p>"
    )


def with_text_boxes(parts):
    """`parts` with its glossary declaring what a text box names."""
    parts[GLOSSARY] = parts[GLOSSARY].replace(
        "<w:glossaryDocument ",
        f'<w:glossaryDocument xmlns:mc="{MC}" xmlns:wps="{WPS}" xmlns:v="{VML}" ',
    )
    return parts


class Case(temp_tree.TempTreeTestCase):
    def setUp(self):
        super().setUp()
        self.out = str(self.root / "out.docx")
        self.template = str(self.root / "template.dotx")

    def finish(self, template=None, output=None, **kw):
        write(self.template, template or template_parts())
        write(self.out, output or output_parts())
        args = {
            "category": "Example Engine",
            "title": "User Manual",
            "subtitle": "How to run it",
            "version": "1.2",
            "date": "2026-09-04",
            **FLAGS,
            **kw,
        }
        finish.finish(self.out, self.template, **args)

    def read(self, name):
        with zipfile.ZipFile(self.out) as z:
            return z.read(name)

    def names(self):
        with zipfile.ZipFile(self.out) as z:
            return z.namelist()

    def body(self):
        doc = self.read("word/document.xml").decode()
        return re.search(r"<w:body>(.*)</w:body>", doc, re.DOTALL).group(1)

    def cover(self):
        body = self.body()
        return body[: body.index("<w:sdt><w:sdtContent>TOC")]

    def style(self, style_id):
        styles = self.read("word/styles.xml").decode()
        return re.search(
            rf'<w:style\b[^>]*w:styleId="{style_id}".*?</w:style>', styles, re.DOTALL
        ).group(0)

    def refuses(self, message, **kw):
        with self.assertRaises(SystemExit) as raised:
            self.finish(**kw)
        self.assertIn(message, str(raised.exception))
        self.assertTrue(str(raised.exception).startswith("docx-finish: "))


class TestCover(Case):
    def test_replaces_the_title_block_and_keeps_the_toc_after_it(self):
        self.finish()
        body = self.body()
        self.assertNotIn("<w:t>T</w:t>", body)
        self.assertLess(
            body.index("User Manual"), body.index("<w:sdt><w:sdtContent>TOC")
        )

    def test_keeps_the_whole_cover_in_the_templates_order(self):
        self.finish()
        self.assertEqual(
            self.cover(),
            canon(
                LOGO_P.replace('r:embed="rId1"', 'r:embed="rIdCover1"')
                + control("Label", "category", "Example Engine")
                + control("Title", "title", "User Manual")
                + control("Subtitle", "subject", "How to run it")
                + PARAS["rule"]
                + meta("Version 1.2 · 4 Sep 2026")
                + SECT_P
            ),
        )

    def test_keeps_content_it_fills_nothing_in(self):
        """A lockup, a contact line, a table: each kept where the template has it."""
        lockup = "<w:p><w:r><w:t>Lockup line</w:t></w:r></w:p>"
        table = (
            "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Cell</w:t></w:r></w:p></w:tc></w:tr>"
            "</w:tbl>"
        )
        contact = (
            '<w:p><w:pPr><w:pStyle w:val="Label"/></w:pPr>'
            "<w:r><w:t>Contact</w:t></w:r></w:p>"
        )
        self.finish(
            template=template_parts(
                logo=lockup + LOGO_P,
                rule=table + PARAS["rule"],
                meta=PARAS["meta"] + contact,
            )
        )
        cover = self.cover()
        order = [
            cover.index(x)
            for x in (lockup, "User Manual", "Cell", "Version 1.2", "Contact")
        ]
        self.assertEqual(order, sorted(order))

    def test_fills_every_control_with_the_documents_own_values(self):
        self.finish()
        cover = self.cover()
        self.assertIn(filled("Label", "category", "Example Engine"), cover)
        self.assertIn(filled("Title", "title", "User Manual"), cover)
        self.assertIn(filled("Subtitle", "subject", "How to run it"), cover)
        for placeholder in ("[Category]", "[Title]", "[Subject]"):
            self.assertNotIn(placeholder, cover)

    def test_clears_each_filled_controls_placeholder_state(self):
        self.finish()
        cover = self.cover()
        self.assertNotIn("showingPlcHdr", cover)
        self.assertNotIn("PlaceholderText", cover)
        self.assertNotIn("<w:rPr/>", cover)

    def test_keeps_a_controls_other_run_formatting(self):
        title = control("Title", "title", "[Title]", placeholder=True).replace(
            '<w:rStyle w:val="PlaceholderText"/>',
            '<w:rStyle w:val="PlaceholderText"/><w:b/>',
        )
        self.finish(template=template_parts(title=title))
        self.assertIn(
            "<w:r><w:rPr><w:b/></w:rPr>"
            '<w:t xml:space="preserve">User Manual</w:t></w:r>',
            self.cover(),
        )

    def test_fills_a_control_split_across_runs_into_its_first(self):
        """As Word splits a placeholder once it has been edited."""
        title = control("Title", "title", "[Ti").replace(
            "</w:r></w:sdtContent>", "</w:r><w:r><w:t>tle]</w:t></w:r></w:sdtContent>"
        )
        self.finish(template=template_parts(title=title))
        self.assertIn(
            canon(
                '<w:sdtContent><w:r><w:t xml:space="preserve">User Manual</w:t></w:r>'
                "<w:r><w:t></w:t></w:r></w:sdtContent>"
            ),
            self.cover(),
        )

    def test_fills_the_text_of_a_control_opening_on_a_tab(self):
        title = control("Title", "title", "[Title]").replace(
            "<w:r><w:t ", "<w:r><w:tab/><w:t "
        )
        self.finish(template=template_parts(title=title))
        self.assertIn(
            '<w:r><w:tab/><w:t xml:space="preserve">User Manual</w:t></w:r>',
            self.cover(),
        )

    def test_fills_a_control_standing_among_paragraphs(self):
        """A control holding a paragraph, rather than one in a paragraph."""
        block = (
            f'<w:sdt><w:sdtPr><w:alias w:val="Subject"/>{data_binding("subject")}'
            '</w:sdtPr><w:sdtContent><w:p><w:pPr><w:pStyle w:val="Subtitle"/></w:pPr>'
            "<w:r><w:t>[Subject]</w:t></w:r></w:p></w:sdtContent></w:sdt>"
        )
        self.finish(template=template_parts(subtitle=block))
        self.assertIn("<w:t>How to run it</w:t>", self.cover())
        self.finish(template=template_parts(subtitle=block), subtitle="")
        cover = self.cover()
        self.assertNotIn("Subject", cover)
        self.assertNotIn('w:val="Subtitle"', cover)

    def test_escapes_the_values_it_writes(self):
        self.finish(title="Q&A <draft>")
        self.assertIn("Q&amp;A &lt;draft&gt;", self.body())

    def test_leaves_out_the_kicker_without_a_category(self):
        self.finish(category="")
        self.assertNotIn('w:alias w:val="Category"', self.body())
        self.assertNotIn('w:pStyle w:val="Label"', self.body())

    def test_leaves_out_the_subtitle_without_one(self):
        self.finish(subtitle="")
        self.assertNotIn('w:pStyle w:val="Subtitle"', self.body())

    def test_leaves_out_a_paragraph_whose_every_control_is_empty(self):
        both = (
            '<w:p><w:pPr><w:pStyle w:val="Label"/></w:pPr>'
            f"{inline('category', '[Category]')}{inline('subject', '[Subject]')}</w:p>"
        )
        self.finish(
            template=template_parts(kicker=both, subtitle=""), category="", subtitle=""
        )
        cover = self.cover()
        self.assertNotIn('w:val="Label"', cover)
        self.assertIn(filled("Title", "title", "User Manual"), cover)

    def test_fills_a_control_bound_to_the_core_properties_in_lower_case(self):
        title = control("Title", "title", "[Title]").replace(
            "{6C3C8BC8-F283-45AE-878A-BAB7291924A1}",
            "{6c3c8bc8-f283-45ae-878a-bab7291924a1}",
        )
        self.finish(template=template_parts(title=title))
        self.assertIn("User Manual", self.cover())

    def test_keeps_a_cells_last_paragraph_its_empty_control_stood_in(self):
        """A cell must end on a paragraph, so the one left keeps its place, emptied."""
        subtitle = PARAS["subtitle"]
        self.finish(template=template_parts(subtitle=cell(subtitle)), subtitle="")
        self.assertIn(
            '<w:tcW w:w="4000" w:type="dxa"/></w:tcPr>'
            '<w:p><w:pPr><w:pStyle w:val="Subtitle"/></w:pPr></w:p></w:tc>',
            self.cover(),
        )
        self.finish(
            template=template_parts(subtitle=cell(subtitle + PARAS["rule"])),
            subtitle="",
        )
        self.assertIn(
            f"</w:tcPr>{canon(PARAS['rule'])}</w:tc>",
            self.cover(),
        )

    def test_keeps_a_paragraph_for_an_empty_control_holding_a_cells_last(self):
        block = (
            f'<w:sdt><w:sdtPr><w:alias w:val="Subject"/>{data_binding("subject")}'
            '</w:sdtPr><w:sdtContent><w:p><w:pPr><w:pStyle w:val="Subtitle"/></w:pPr>'
            "<w:r><w:t>[Subject]</w:t></w:r></w:p></w:sdtContent></w:sdt>"
        )
        self.finish(template=template_parts(subtitle=cell(block)), subtitle="")
        cover = self.cover()
        self.assertIn(
            '</w:tcPr><w:p><w:pPr><w:pStyle w:val="Subtitle"/></w:pPr></w:p></w:tc>',
            cover,
        )
        self.assertNotIn("Subject", cover)

    def test_keeps_a_text_boxs_last_paragraph_its_empty_control_stood_in(self):
        parts = with_text_boxes(template_parts(subtitle=text_box(PARAS["subtitle"])))
        self.finish(template=parts, subtitle="")
        cover = self.cover()
        self.assertEqual(
            cover.count(
                '<w:txbxContent><w:p><w:pPr><w:pStyle w:val="Subtitle"/></w:pPr>'
                "</w:p></w:txbxContent>"
            ),
            2,
        )
        self.assertNotIn("Subject", cover)

    def test_fills_a_control_in_a_text_box_and_its_copy(self):
        parts = with_text_boxes(template_parts(subtitle=text_box(PARAS["subtitle"])))
        self.finish(template=parts)
        self.assertEqual(
            self.cover().count(filled("Subtitle", "subject", "How to run it")), 2
        )

    def test_writes_the_version_line_as_text_in_the_meta_style(self):
        self.finish()
        self.assertIn(meta("Version 1.2 · 4 Sep 2026"), self.body())

    def test_the_version_line_drops_what_it_is_not_given(self):
        for kw, text in (
            ({"date": ""}, "Version 1.2"),
            ({"version": ""}, "4 Sep 2026"),
        ):
            with self.subTest(kw):
                self.finish(**kw)
                self.assertIn(meta(text), self.body())
        self.finish(version="", date="")
        self.assertIn(
            '<w:p><w:pPr><w:pStyle w:val="Meta"/></w:pPr><w:r>'
            '<w:t xml:space="preserve"/></w:r></w:p>',
            self.body(),
        )

    def test_writes_the_version_line_into_a_text_box_and_its_copy(self):
        """The copy Word keeps for readers without the shape is the same line."""
        parts = with_text_boxes(template_parts(meta=text_box(PARAS["meta"])))
        self.finish(template=parts)
        self.assertEqual(self.cover().count(meta("Version 1.2 · 4 Sep 2026")), 2)

    def test_writes_no_version_line_for_a_cover_without_a_meta_paragraph(self):
        self.finish(template=template_parts(meta=""))
        self.assertNotIn("Version", self.body())

    def test_ends_the_cover_on_its_own_section_before_the_body_section(self):
        self.finish()
        body = self.body()
        sections = re.findall(r"<w:sectPr>.*?</w:sectPr>", body, re.DOTALL)
        self.assertEqual(
            sections,
            ['<w:sectPr><w:pgSz w:w="11906"/><w:titlePg/></w:sectPr>', SECT_BODY],
        )
        self.assertLess(body.index(SECT_P), body.index("<w:sdtContent>TOC"))

    def test_carries_no_page_break_the_section_break_would_double(self):
        self.finish()
        self.assertNotIn('w:type="page"', self.body())


class TestNamespaces(Case):
    """A cover as Word saves one, its parts naming namespaces pandoc's root lacks."""

    def word_saved(self):
        paragraph_id = 'w14:paraId="1A2B3C4D" w14:textId="77777777"'
        logo = LOGO_P.replace("<w:p>", f"<w:p {paragraph_id}>").replace(
            "<wp:inline>", '<wp:inline wp14:anchorId="0A1B2C3D">'
        )
        box = (
            f"<w:p {paragraph_id}><w:r><mc:AlternateContent>"
            '<mc:Choice Requires="wps"><w:drawing><wp:inline>'
            '<wp:docPr id="3" name="box"/><wps:wsp><wps:cNvPr id="3" name="box"/>'
            "</wps:wsp></wp:inline></w:drawing></mc:Choice>"
            "<mc:Fallback><w:pict/></mc:Fallback></mc:AlternateContent></w:r></w:p>"
        )
        parts = template_parts(logo=logo + box)
        parts[GLOSSARY] = parts[GLOSSARY].replace(
            "<w:glossaryDocument ",
            f'<w:glossaryDocument xmlns:mc="{MC}" xmlns:w14="{W14}" '
            f'xmlns:wp14="{WP14}" xmlns:wps="{WPS}" mc:Ignorable="w14 wp14" ',
        )
        return parts

    def test_writes_a_document_that_parses_with_every_prefix_declared(self):
        self.finish(template=self.word_saved())
        root = xml.dom.minidom.parseString(
            self.read("word/document.xml")
        ).documentElement
        for prefix, uri in (("w14", W14), ("wp14", WP14), ("wps", WPS), ("mc", MC)):
            with self.subTest(prefix):
                self.assertEqual(root.getAttributeNS(XMLNS, prefix), uri)
        self.assertEqual(root.getAttributeNS(MC, "Ignorable"), "w14 wp14")

    def test_declares_nothing_a_cover_does_not_need(self):
        self.finish()
        root = xml.dom.minidom.parseString(
            self.read("word/document.xml")
        ).documentElement
        self.assertEqual(
            sorted(a.localName for a in root.attributes.values()),
            ["a", "pic", "r", "w", "wp"],
        )

    def test_adds_to_an_mc_ignorable_the_document_already_has(self):
        output = output_parts()
        output["word/document.xml"] = output["word/document.xml"].replace(
            "<w:document ",
            f'<w:document xmlns:mc="{MC}" xmlns:o="urn:o" mc:Ignorable="o" ',
        )
        self.finish(template=self.word_saved(), output=output)
        root = xml.dom.minidom.parseString(
            self.read("word/document.xml")
        ).documentElement
        self.assertEqual(root.getAttributeNS(MC, "Ignorable"), "o w14 wp14")

    def document_root(self):
        return xml.dom.minidom.parseString(
            self.read("word/document.xml")
        ).documentElement

    def with_glossary_namespaces(self, parts, declarations):
        parts[GLOSSARY] = parts[GLOSSARY].replace(
            "<w:glossaryDocument ", f"<w:glossaryDocument {declarations} "
        )
        return parts

    def test_declares_a_prefix_named_only_in_a_choices_requires(self):
        box = (
            '<w:p><w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:r/>'
            "</mc:Choice><mc:Fallback/></mc:AlternateContent></w:r></w:p>"
        )
        parts = self.with_glossary_namespaces(
            template_parts(rule=box), f'xmlns:mc="{MC}" xmlns:wps="{WPS}"'
        )
        self.finish(template=parts)
        self.assertEqual(self.document_root().getAttributeNS(XMLNS, "wps"), WPS)

    def test_declares_a_prefix_named_only_in_a_compatibility_attribute(self):
        """mc:Ignorable names prefixes, and mc:ProcessContent qualified names."""
        rule = '<w:p mc:Ignorable="w14" mc:ProcessContent="wps:x"/>'
        parts = self.with_glossary_namespaces(
            template_parts(rule=rule),
            f'xmlns:mc="{MC}" xmlns:w14="{W14}" xmlns:wps="{WPS}"',
        )
        self.finish(template=parts)
        root = self.document_root()
        for prefix, uri in (("w14", W14), ("wps", WPS)):
            with self.subTest(prefix):
                self.assertEqual(root.getAttributeNS(XMLNS, prefix), uri)

    def test_refuses_a_prefix_named_in_a_choices_requires_but_never_bound(self):
        box = (
            '<w:p><w:r><mc:AlternateContent><mc:Choice Requires="zz"><w:r/>'
            "</mc:Choice><mc:Fallback/></mc:AlternateContent></w:r></w:p>"
        )
        parts = self.with_glossary_namespaces(
            template_parts(rule=box), f'xmlns:mc="{MC}"'
        )
        self.refuses("template's cover names the undeclared prefix zz", template=parts)

    def test_refuses_a_document_binding_mc_to_another_namespace(self):
        """Where it would list the cover's ignorable prefixes in its mc:Ignorable."""
        parts = self.with_glossary_namespaces(
            template_parts(rule='<w:p w14:paraId="1A2B3C4D"/>'),
            f'xmlns:mc="{MC}" xmlns:w14="{W14}" mc:Ignorable="w14"',
        )
        output = output_parts()
        output["word/document.xml"] = output["word/document.xml"].replace(
            "<w:document ", '<w:document xmlns:mc="urn:other" '
        )
        self.refuses(
            "the document binds mc to another namespace than markup compatibility",
            template=parts,
            output=output,
        )

    def test_refuses_a_prefix_the_cover_comes_to_bind_twice(self):
        """An emptied control's paragraph takes the prefix the control declared itself.

        The control goes, and its declaration with it, so the glossary's root alone
        binds the prefix, for the paragraph as for what else the cover names by it.
        """
        block = (
            f'<x:sdt xmlns:x="{finish.W}"><x:sdtPr>'
            f"{data_binding('subject').replace('w:', 'x:')}</x:sdtPr><x:sdtContent>"
            "<x:p><x:r><x:t>[Subject]</x:t></x:r></x:p></x:sdtContent></x:sdt>"
        )
        parts = self.with_glossary_namespaces(
            template_parts(subtitle=cell(block) + "<w:p><x:y/></w:p>"),
            'xmlns:x="urn:x"',
        )
        self.refuses(
            "template's cover binds the prefix x to two namespaces",
            template=parts,
            subtitle="",
        )

    def test_refuses_a_prefix_the_document_binds_otherwise(self):
        output = output_parts()
        output["word/document.xml"] = output["word/document.xml"].replace(
            "<w:document ", '<w:document xmlns:w14="urn:other" '
        )
        self.refuses("bind w14 differently", template=self.word_saved(), output=output)


class TestImages(Case):
    def rels(self):
        return self.read("word/_rels/document.xml.rels").decode()

    def test_copies_the_logo_and_points_the_cover_at_it(self):
        self.finish()
        self.assertEqual(self.read("word/media/cover-1.png"), LOGO)
        self.assertIn(
            f'<Relationship Id="rIdCover1" Type="{finish.IMAGE_REL}" '
            'Target="media/cover-1.png"/>',
            self.rels(),
        )
        self.assertIn('<a:blip r:embed="rIdCover1"/>', self.body())
        self.assertNotIn('r:embed="rId1"', self.body())

    def test_copies_the_logos_svg_and_points_its_svgblip_at_it(self):
        self.finish(template=template_parts(logo=SVG_LOGO_P))
        self.assertEqual(self.read("word/media/cover-1.png"), LOGO)
        self.assertEqual(self.read("word/media/cover-2.svg"), SVG)
        self.assertIn(
            f'<Relationship Id="rIdCover2" Type="{finish.IMAGE_REL}" '
            'Target="media/cover-2.svg"/>',
            self.rels(),
        )
        body = self.body()
        self.assertIn('<a:blip r:embed="rIdCover1"><a:extLst>', body)
        self.assertIn(svg_blip("rIdCover2"), body)
        self.assertNotIn('r:embed="rId1"', body)
        self.assertNotIn('r:embed="rId2"', body)
        self.assertIn(
            '<Default Extension="svg" ContentType="image/svg+xml"/>',
            self.read("[Content_Types].xml").decode(),
        )

    def test_copies_no_svg_for_a_logo_without_one(self):
        self.finish()
        self.assertNotIn("word/media/cover-2.svg", self.names())
        self.assertNotIn("rIdCover2", self.rels())
        self.assertNotIn('Extension="svg"', self.read("[Content_Types].xml").decode())

    def test_copies_nothing_for_a_cover_without_images(self):
        output = output_parts()
        self.finish(template=template_parts(logo=""), output=output)
        self.assertEqual([n for n in self.names() if n.startswith("word/media/")], [])
        self.assertEqual(self.rels(), output["word/_rels/document.xml.rels"])
        self.assertEqual(
            self.read("[Content_Types].xml").decode(), output["[Content_Types].xml"]
        )
        self.assertIn(filled("Title", "title", "User Manual"), self.cover())

    def test_copies_an_image_used_twice_once(self):
        self.finish(template=template_parts(logo=LOGO_P + LOGO_P))
        self.assertEqual(
            [n for n in self.names() if n.startswith("word/media/")],
            ["word/media/cover-1.png"],
        )
        self.assertEqual(self.body().count('r:embed="rIdCover1"'), 2)

    def test_takes_a_relationship_id_the_document_does_not_use(self):
        rels = relationships().replace(
            "</Relationships>",
            '<Relationship Id="rIdCover1" Type="t" Target="x.xml"/></Relationships>',
        )
        self.finish(output={**output_parts(), "word/_rels/document.xml.rels": rels})
        self.assertIn('<a:blip r:embed="rIdCover2"/>', self.body())
        self.assertEqual(self.rels().count('Id="rIdCover1"'), 1)

    def test_declares_png_once(self):
        types = (
            f'<Types xmlns="{TYPES}">'
            '<Default Extension="png" ContentType="image/png"/></Types>'
        )
        self.finish(output={**output_parts(), "[Content_Types].xml": types})
        self.assertEqual(
            self.read("[Content_Types].xml").decode().count('Extension="png"'), 1
        )

    def test_overrides_an_extension_the_document_types_otherwise(self):
        types = (
            f'<Types xmlns="{TYPES}">'
            '<Default Extension="png" ContentType="image/x"/></Types>'
        )
        self.finish(output={**output_parts(), "[Content_Types].xml": types})
        self.assertIn(
            '<Override PartName="/word/media/cover-1.png" ContentType="image/png"/>',
            self.read("[Content_Types].xml").decode(),
        )

    def test_takes_an_images_content_type_from_the_templates_override(self):
        parts = template_parts()
        parts["[Content_Types].xml"] = (
            f'<Types xmlns="{TYPES}"><Override PartName="/word/media/image1.png" '
            'ContentType="image/x-special"/></Types>'
        )
        self.finish(template=parts)
        self.assertIn(
            '<Default Extension="png" ContentType="image/x-special"/>',
            self.read("[Content_Types].xml").decode(),
        )

    def test_leaves_a_media_part_the_output_already_holds_alone(self):
        """Part names match whatever their case, so either holds cover-1.png's."""
        for held in ("word/media/cover-1.png", "word/media/Cover-1.PNG"):
            with self.subTest(held):
                self.finish(output={**output_parts(), held: b"pandoc's"})
                self.assertEqual(self.read(held), b"pandoc's")
                self.assertEqual(self.read("word/media/cover-2.png"), LOGO)
                self.assertIn(
                    f'<Relationship Id="rIdCover1" Type="{finish.IMAGE_REL}" '
                    'Target="media/cover-2.png"/>',
                    self.rels(),
                )

    def test_gives_each_drawing_an_id_the_document_does_not_use(self):
        body = (
            '<w:p><wp:docPr id="9" name="x"/><pic:cNvPr id="4" name="y"/></w:p>'
            f"<w:sdt><w:sdtContent>TOC</w:sdtContent></w:sdt>{H1}{SECT_BODY}"
        )
        self.finish(
            template=template_parts(logo=LOGO_P + LOGO_P),
            output=output_parts(body=body),
        )
        cover = self.cover()
        self.assertEqual(
            re.findall(r'<(?:wp:docPr|pic:cNvPr) id="(\d+)"', cover),
            ["10", "10", "11", "11"],
        )

    def test_gives_each_drawing_an_id_no_header_or_footer_uses(self):
        output = output_parts(
            header=header_xml().replace(
                "<w:p>",
                '<w:p><w:r><w:drawing><wp:docPr id="7" name="h"/></w:drawing></w:r>',
            )
        )
        output["word/footer1.xml"] = (
            f'<w:ftr {NAMESPACES}><w:p><w:r><w:drawing><wp:docPr id="3" name="f"/>'
            "</w:drawing></w:r></w:p></w:ftr>"
        )
        self.finish(output=output)
        self.assertEqual(
            re.findall(r'<(?:wp:docPr|pic:cNvPr) id="(\d+)"', self.cover()),
            ["8", "8"],
        )

    def test_gives_each_drawing_an_id_no_note_or_comment_uses(self):
        for name, root in (
            ("word/footnotes.xml", "w:footnotes"),
            ("word/endnotes.xml", "w:endnotes"),
            ("word/comments.xml", "w:comments"),
        ):
            with self.subTest(name):
                output = output_parts()
                output[name] = (
                    f'<{root} {NAMESPACES}><w:p><w:r><w:drawing><wp:docPr id="20" '
                    f'name="n"/></w:drawing></w:r></w:p></{root}>'
                )
                self.finish(output=output)
                self.assertEqual(
                    re.findall(r'<(?:wp:docPr|pic:cNvPr) id="(\d+)"', self.cover()),
                    ["21", "21"],
                )

    def test_gives_each_shape_in_a_group_an_id_of_its_own(self):
        group = (
            '<w:p><w:r><w:drawing><wp:anchor><wp:docPr id="1" name="group"/>'
            '<wpg:wgp><wpg:cNvPr id="2" name="g"/><wps:wsp><wps:cNvPr id="3" name="a"/>'
            '</wps:wsp><wps:wsp><wps:cNvPr id="4" name="b"/></wps:wsp></wpg:wgp>'
            "</wp:anchor></w:drawing></w:r></w:p>"
        )
        parts = template_parts(logo=LOGO_P + group)
        parts[GLOSSARY] = parts[GLOSSARY].replace(
            "<w:glossaryDocument ",
            f'<w:glossaryDocument xmlns:wpg="{WPG}" xmlns:wps="{WPS}" ',
        )
        self.finish(template=parts)
        self.assertEqual(
            re.findall(r'<\w+:(?:docPr|cNvPr) id="(\d+)"', self.cover()),
            ["1", "1", "2", "3", "4", "5"],
        )

    def test_gives_an_id_under_no_drawing_one_the_document_does_not_use(self):
        """The schema puts none there, but its id could still be the document's."""
        lone = '<w:p><w:r><wp:docPr id="1" name="lone"/></w:r></w:p>'
        self.finish(template=template_parts(logo=LOGO_P + lone))
        self.assertEqual(
            re.findall(r'<wp:docPr id="(\d+)" name="lone"/>', self.cover()), ["2"]
        )

    def test_refuses_a_document_drawing_whose_id_is_not_a_number(self):
        body = (
            '<w:p><wp:docPr id="x" name="x"/></w:p>'
            f"<w:sdt><w:sdtContent>TOC</w:sdtContent></w:sdt>{SECT_BODY}"
        )
        self.refuses(
            "the document has a drawing whose id is 'x'",
            output=output_parts(body=body),
        )

    def test_copies_an_image_its_glossary_targets_from_the_package_root(self):
        parts = template_parts()
        parts[GLOSSARY_RELS] = parts[GLOSSARY_RELS].replace(
            'Target="../media/image1.png"', 'Target="/word/media/image1.png"'
        )
        self.finish(template=parts)
        self.assertEqual(self.read("word/media/cover-1.png"), LOGO)

    def test_takes_an_images_content_type_from_an_override_whatever_its_case(self):
        parts = template_parts()
        parts["[Content_Types].xml"] = (
            f'<Types xmlns="{TYPES}"><Override PartName="/WORD/Media/Image1.PNG" '
            'ContentType="image/x-special"/></Types>'
        )
        self.finish(template=parts)
        self.assertIn(
            '<Default Extension="png" ContentType="image/x-special"/>',
            self.read("[Content_Types].xml").decode(),
        )

    def test_gives_a_drawing_its_id_whatever_the_attribute_order(self):
        logo = LOGO_P.replace('id="1" name="logo"', 'name="logo" id="1"')
        body = (
            '<w:p><wp:docPr name="x" id="1"/></w:p>'
            f"<w:sdt><w:sdtContent>TOC</w:sdtContent></w:sdt>{SECT_BODY}"
        )
        self.finish(template=template_parts(logo=logo), output=output_parts(body=body))
        self.assertEqual(
            re.findall(r'<(?:wp:docPr|pic:cNvPr) name="logo" id="(\d+)"', self.cover()),
            ["2", "2"],
        )


class TestBookmarks(Case):
    """The cover's bookmarks, numbered past every one the document has."""

    def bookmarks(self):
        return re.findall(
            r'<w:bookmark(Start|End) w:id="(\d+)"(?: w:name="(\w+)")?/>', self.body()
        )

    def mark(self, id_, name):
        return (
            f'<w:p><w:bookmarkStart w:id="{id_}" w:name="{name}"/><w:r><w:t>x</w:t>'
            f'</w:r><w:bookmarkEnd w:id="{id_}"/></w:p>'
        )

    def output(self, *marks):
        return output_parts(
            body=(
                f"{self.mark(0, 'title')}<w:sdt><w:sdtContent>TOC</w:sdtContent>"
                f"</w:sdt>{''.join(marks)}{SECT_BODY}"
            )
        )

    def test_gives_each_bookmark_an_id_the_document_does_not_use(self):
        self.finish(
            template=template_parts(rule=self.mark(0, "_GoBack") + self.mark(3, "b")),
            output=self.output(self.mark(0, "intro"), self.mark(4, "usage")),
        )
        self.assertEqual(
            self.bookmarks(),
            [
                ("Start", "5", "_GoBack"),
                ("End", "5", ""),
                ("Start", "6", "b"),
                ("End", "6", ""),
                ("Start", "0", "intro"),
                ("End", "0", ""),
                ("Start", "4", "usage"),
                ("End", "4", ""),
            ],
        )

    def test_gives_each_bookmark_an_id_no_header_note_or_comment_uses(self):
        for name, root in (
            ("word/header1.xml", "w:hdr"),
            ("word/footnotes.xml", "w:footnotes"),
            ("word/endnotes.xml", "w:endnotes"),
            ("word/comments.xml", "w:comments"),
        ):
            with self.subTest(name):
                output = self.output()
                output[name] = f"<{root} {NAMESPACES}>{self.mark(9, 'n')}</{root}>"
                self.finish(
                    template=template_parts(rule=self.mark(0, "_GoBack")),
                    output=output,
                    header_title=False,
                )
                self.assertEqual(self.bookmarks()[0], ("Start", "10", "_GoBack"))

    def test_refuses_a_bookmark_whose_id_is_not_a_number(self):
        self.refuses(
            "the document has a bookmark whose id is 'x'",
            output=self.output(self.mark("x", "intro")),
        )
        self.refuses(
            "template's cover has a bookmark whose id is 'x'",
            template=template_parts(rule=self.mark("x", "_GoBack")),
        )


class TestFlags(Case):
    def test_without_flags_leaves_styles_numbering_and_headers_alone(self):
        output = output_parts()
        self.finish(
            output=output,
            number_headings=False,
            new_page_chapters=False,
            header_title=False,
        )
        for name in ("word/styles.xml", "word/numbering.xml", "word/header1.xml"):
            with self.subTest(name):
                self.assertEqual(self.read(name).decode(), output[name])
        self.assertIn(H1, self.body())

    def test_without_flags_needs_nothing_their_steps_need(self):
        output = output_parts(
            styles=styles_xml(Heading1NewPage=""),
            numbering=numbering_xml(link="SomethingElse"),
            header=header_xml(title=""),
        )
        self.finish(
            output=output,
            number_headings=False,
            new_page_chapters=False,
            header_title=False,
        )

    def test_without_flags_finishes_a_template_with_no_logo_and_no_heading_list(self):
        """A cover with no logo, and no heading list among pandoc's lists."""
        output = output_parts(
            numbering=(
                f'<w:numbering {NAMESPACES}><w:abstractNum w:abstractNumId="0">'
                '<w:lvl w:ilvl="0"/></w:abstractNum><w:num w:numId="1">'
                '<w:abstractNumId w:val="0"/></w:num></w:numbering>'
            )
        )
        self.finish(
            template=template_parts(logo=""),
            output=output,
            number_headings=False,
            new_page_chapters=False,
            header_title=False,
        )
        self.assertEqual(
            self.read("word/numbering.xml").decode(), output["word/numbering.xml"]
        )
        self.assertEqual([n for n in self.names() if n.startswith("word/media/")], [])
        self.assertIn(filled("Title", "title", "User Manual"), self.cover())
        self.assertIn(H1, self.body())

    def test_numbers_the_plain_chapter_style_where_chapters_do_not_start_a_page(self):
        self.finish(new_page_chapters=False)
        self.assertIn(H1, self.body())
        self.assertIn(
            '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="3"/></w:numPr>',
            self.style("Heading1"),
        )
        self.assertNotIn("numPr", self.style("Heading1NewPage"))
        self.assertIn(lvl(0, "Heading1"), self.read("word/numbering.xml").decode())

    def test_starts_chapters_on_a_page_without_numbering_them(self):
        output = output_parts()
        self.finish(output=output, number_headings=False)
        self.assertIn('<w:pStyle w:val="Heading1NewPage"/>', self.body())
        for name in ("word/styles.xml", "word/numbering.xml"):
            with self.subTest(name):
                self.assertEqual(self.read(name).decode(), output[name])

    def test_fills_the_header_title_alone(self):
        output = output_parts()
        self.finish(output=output, number_headings=False, new_page_chapters=False)
        self.assertIn(
            field('DOCPROPERTY "Title"', shown("User Manual")),
            self.read("word/header1.xml").decode(),
        )
        self.assertIn(H1, self.body())


class TestDate(unittest.TestCase):
    def test_writes_the_day_the_months_english_abbreviation_and_the_year(self):
        self.assertEqual(finish.format_date("2026-09-04"), "4 Sep 2026")
        self.assertEqual(finish.format_date("2027-12-31"), "31 Dec 2027")

    def test_nothing_for_nothing(self):
        self.assertEqual(finish.format_date(""), "")

    def test_refuses_every_other_form(self):
        for value in (
            "20260904",
            "2026-W36-5",
            "2026-9-4",
            "2026-09-04 ",
            "2026-09-04T10:00",
            "2026-13-01",
            "0000-01-01",
            "٢٠٢٦-٠٩-٠٤",
        ):
            with self.subTest(value), self.assertRaises(ValueError):
                finish.format_date(value)


class TestChapters(Case):
    def test_every_chapter_starts_a_page(self):
        self.finish()
        body = self.body()
        self.assertIn('<w:pStyle w:val="Heading1NewPage"/>', body)
        self.assertNotIn('w:val="Heading1"', body)

    def test_lower_headings_are_left_alone(self):
        self.finish()
        self.assertIn(H2, self.body())

    def test_refuses_a_template_without_the_new_page_style(self):
        styles = styles_xml(Heading1NewPage="")
        self.refuses("no Heading1NewPage style", output=output_parts(styles=styles))


class TestHeadingNumbers(Case):
    def numpr(self, level):
        return f'<w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="3"/></w:numPr>'

    def test_ties_each_heading_style_to_its_level(self):
        self.finish()
        self.assertIn(
            f"<w:keepNext/><w:keepLines/><w:pageBreakBefore/>{self.numpr(0)}"
            "<w:outlineLvl",
            self.style("Heading1NewPage"),
        )
        self.assertIn(
            f'<w:pPr>{self.numpr(1)}<w:spacing w:before="0"/>', self.style("Heading2")
        )
        self.assertIn(
            f"<w:pPr>{self.numpr(2)}</w:pPr><w:rPr><w:b/></w:rPr></w:style>",
            self.style("Heading3"),
        )

    def test_a_style_with_neither_takes_its_pPr_at_the_close(self):
        bare = '<w:style w:styleId="Heading3" w:type="paragraph"></w:style>'
        self.finish(output=output_parts(styles=styles_xml(Heading3=bare)))
        self.assertIn(
            f"<w:pPr>{self.numpr(2)}</w:pPr></w:style>", self.style("Heading3")
        )

    def test_numpr_follows_every_element_the_schema_puts_before_it(self):
        head = '<w:style w:type="paragraph" w:styleId="Heading1NewPage"><w:pPr>'
        numpr = self.numpr(0)
        for ppr, numbered in (
            (
                '<w:pStyle w:val="Heading1"/><w:spacing w:before="0"/>',
                f'<w:pStyle w:val="Heading1"/>{numpr}<w:spacing w:before="0"/>',
            ),
            (
                '<w:framePr w:wrap="around"/><w:jc w:val="left"/>',
                f'<w:framePr w:wrap="around"/>{numpr}<w:jc w:val="left"/>',
            ),
            (
                '<w:widowControl w:val="0"/><w:jc w:val="left"/>',
                f'<w:widowControl w:val="0"/>{numpr}<w:jc w:val="left"/>',
            ),
            (
                '<w:keepNext/><w:widowControl/><w:outlineLvl w:val="0"/>',
                f'<w:keepNext/><w:widowControl/>{numpr}<w:outlineLvl w:val="0"/>',
            ),
            (
                (
                    '<w:pStyle w:val="Heading1"/><w:keepNext/><w:keepLines/>'
                    '<w:pageBreakBefore/><w:framePr w:wrap="around"/>'
                    '<w:widowControl/><w:jc w:val="left"/>'
                ),
                (
                    '<w:pStyle w:val="Heading1"/><w:keepNext/><w:keepLines/>'
                    '<w:pageBreakBefore/><w:framePr w:wrap="around"/>'
                    f'<w:widowControl/>{numpr}<w:jc w:val="left"/>'
                ),
            ),
            (
                '\n  <w:pStyle w:val="Heading1"/>\n  <w:jc w:val="left"/>\n',
                f'\n  <w:pStyle w:val="Heading1"/>{numpr}\n  <w:jc w:val="left"/>\n',
            ),
        ):
            with self.subTest(ppr):
                styles = xml.dom.minidom.parseString(
                    styles_xml(Heading1NewPage=f"{head}{ppr}</w:pPr></w:style>")
                )
                numbering = xml.dom.minidom.parseString(
                    numbering_xml(levels=lvl(0, "Heading1"))
                )
                finish.tie_heading_numbers(styles, numbering, new_page=True)
                self.assertIn(
                    f"{head}{numbered}</w:pPr></w:style>",
                    styles.documentElement.toxml(),
                )

    def test_the_list_names_the_new_page_chapter_in_place_of_the_plain_one(self):
        self.finish()
        numbering = self.read("word/numbering.xml").decode()
        self.assertIn(lvl(0, "Heading1NewPage"), numbering)
        self.assertNotIn('"Heading1"', numbering)

    def test_the_plain_chapter_style_is_left_unnumbered(self):
        self.finish()
        self.assertEqual(self.style("Heading1"), STYLES["Heading1"])

    def test_a_level_naming_no_style_does_not_take_the_next_ones(self):
        levels = '<w:lvl w:ilvl="0"><w:numFmt/></w:lvl>' + lvl(1, "Heading1")
        levels += lvl(2, "Heading2") + lvl(3, "Heading3")
        self.finish(output=output_parts(numbering=numbering_xml(levels=levels)))
        self.assertIn(self.numpr(1), self.style("Heading1NewPage"))

    def test_writes_each_w_val_in_wordprocessingmls_namespace(self):
        """In parts whose elements take it as their default, their attributes do not."""
        default = f'xmlns="{finish.W}" {NAMESPACES}'
        styles = xml.dom.minidom.parseString(
            re.sub(r"<(/?)w:", r"<\1", styles_xml()).replace(NAMESPACES, default)
        )
        numbering = xml.dom.minidom.parseString(
            re.sub(r"<(/?)w:", r"<\1", numbering_xml()).replace(NAMESPACES, default)
        )
        finish.tie_heading_numbers(styles, numbering, new_page=True)
        styles = xml.dom.minidom.parseString(styles.toxml())
        for local, value in (("ilvl", "1"), ("numId", "3")):
            with self.subTest(local):
                [e] = [
                    e
                    for e in styles.getElementsByTagNameNS(finish.W, local)
                    if e.parentNode.parentNode.parentNode.getAttributeNS(
                        finish.W, "styleId"
                    )
                    == "Heading2"
                ]
                self.assertEqual(e.getAttributeNS(finish.W, "val"), value)

    def test_refuses_a_template_without_the_list(self):
        numbering = numbering_xml(link="SomethingElse")
        self.refuses("no HeadingNumbers list", output=output_parts(numbering=numbering))

    def test_refuses_a_list_nothing_uses(self):
        numbering = numbering_xml().replace(
            '<w:num w:numId="3"><w:abstractNumId w:val="2" /></w:num>', ""
        )
        self.refuses("no numbering instance", output=output_parts(numbering=numbering))

    def test_refuses_a_list_that_does_not_number_chapters(self):
        numbering = numbering_xml(levels=lvl(1, "Heading2"))
        self.refuses(
            "does not number Heading1", output=output_parts(numbering=numbering)
        )

    def test_refuses_a_level_naming_a_style_without_a_level(self):
        numbering = numbering_xml(
            levels=lvl(0, "Heading1") + '<w:lvl><w:pStyle w:val="Heading2"/></w:lvl>'
        )
        self.refuses("level with no w:ilvl", output=output_parts(numbering=numbering))

    def test_refuses_a_level_whose_style_is_missing(self):
        styles = styles_xml(Heading3="")
        self.refuses("no Heading3 style", output=output_parts(styles=styles))

    def test_refuses_a_style_already_numbered(self):
        numbered = STYLES["Heading2"].replace("<w:pPr>", f"<w:pPr>{self.numpr(1)}")
        styles = styles_xml(Heading2=numbered)
        self.refuses("Heading2 is already numbered", output=output_parts(styles=styles))


class TestHeaderTitle(Case):
    def header(self, name="word/header1.xml"):
        return self.read(name).decode()

    def test_shows_the_documents_title_and_keeps_the_field(self):
        self.finish()
        self.assertIn(field('DOCPROPERTY "Title"', shown("User Manual")), self.header())

    def test_leaves_the_company_alone(self):
        self.finish()
        self.assertIn(
            field('DOCPROPERTY "Company"', shown("Example Ltd")), self.header()
        )

    def test_escapes_the_title(self):
        self.finish(title="Q&A <draft>")
        self.assertIn(shown("Q&amp;A &lt;draft&gt;"), self.header())

    def test_the_first_shown_run_takes_the_title_and_the_rest_empty(self):
        title = field('DOCPROPERTY "Title"', shown("Ti") + shown("tle"))
        self.finish(output=output_parts(header=header_xml(title=title)))
        self.assertIn(
            canon(field('DOCPROPERTY "Title"', shown("User Manual") + shown(""))),
            self.header(),
        )

    def test_fills_a_title_field_naming_its_property_unquoted(self):
        """As Word writes the field when it is inserted from its dialog."""
        instr = "DOCPROPERTY  Title  \\* MERGEFORMAT"
        title = field(instr, shown("Title"))
        self.finish(output=output_parts(header=header_xml(title=title)))
        self.assertIn(field(instr, shown("User Manual")), self.header())

    def test_does_not_take_a_property_merely_starting_with_title(self):
        for instr in ('DOCPROPERTY "TitleShort"', "DOCPROPERTY TitleShort"):
            with self.subTest(instr):
                self.refuses(
                    "no header carries a title field",
                    output=output_parts(
                        header=header_xml(title=field(instr, shown("Title")))
                    ),
                )

    def test_fills_a_title_in_a_text_box_and_its_copy(self):
        """The copy Word keeps for readers without the shape shows the same title."""
        title = field('DOCPROPERTY "Title"', shown("Old"))
        box = text_box(f"<w:p>{title}</w:p>")
        header = (
            f'<w:hdr {NAMESPACES} xmlns:mc="{MC}" xmlns:wps="{WPS}" xmlns:v="{VML}">'
            f"{box}</w:hdr>"
        )
        self.finish(output=output_parts(header=header))
        self.assertEqual(
            self.header().count(field('DOCPROPERTY "Title"', shown("User Manual"))), 2
        )
        self.assertNotIn("Old", self.header())

    def test_fills_the_header_that_has_it_among_those_that_do_not(self):
        other = f"<w:hdr {NAMESPACES}><w:p/></w:hdr>"
        self.finish(output={**output_parts(), "word/header2.xml": other})
        self.assertIn(shown("User Manual"), self.header())
        self.assertEqual(self.header("word/header2.xml"), other)

    def test_refuses_when_no_header_carries_the_title(self):
        self.refuses(
            "no header carries a title field",
            output=output_parts(header=header_xml(title="")),
        )

    def test_fills_a_title_field_that_stores_no_result(self):
        """As the template ships it, blank until the field updates."""
        title = field('DOCPROPERTY "Title"', "")
        self.finish(output=output_parts(header=header_xml(title=title)))
        self.assertIn(field('DOCPROPERTY "Title"', shown("User Manual")), self.header())

    def test_fills_a_title_field_that_stores_no_result_its_end_formatted(self):
        title = field('DOCPROPERTY "Title"', "").replace(
            '<w:r><w:fldChar w:fldCharType="end"/>',
            '<w:r><w:rPr><w:noProof/></w:rPr><w:fldChar w:fldCharType="end"/>',
        )
        self.finish(output=output_parts(header=header_xml(title=title)))
        self.assertIn(
            f"{shown('User Manual')}<w:r><w:rPr><w:noProof/></w:rPr>"
            '<w:fldChar w:fldCharType="end"/>',
            self.header(),
        )

    def test_refuses_a_title_field_that_never_ends(self):
        title = field('DOCPROPERTY "Title"', shown("Title")).replace(
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>', ""
        )
        self.refuses(
            "docx-finish: the header's title field never ends",
            output=output_parts(header=header_xml(title=title)),
        )

    def test_refuses_a_title_field_with_no_separator(self):
        title = field('DOCPROPERTY "Title"', shown("Title")).replace(
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r>', ""
        )
        self.refuses(
            "docx-finish: the header's title field has no shown text",
            output=output_parts(header=header_xml(title=title)),
        )

    def test_refuses_a_title_field_showing_only_a_tab(self):
        """A tab is no text run, though its element's name begins as one does."""
        title = field('DOCPROPERTY "Title"', "<w:r><w:tab/></w:r>")
        self.refuses(
            "docx-finish: the header's title field has no shown text",
            output=output_parts(header=header_xml(title=title)),
        )

    def test_refuses_a_title_field_that_ends_before_its_separator(self):
        title = (
            '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText '
            'xml:space="preserve"> DOCPROPERTY "Title" </w:instrText></w:r>'
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            f"{shown('Title')}"
        )
        self.refuses(
            "docx-finish: the header's title field has no shown text",
            output=output_parts(header=header_xml(title=title)),
        )

    def test_every_shown_run_after_the_first_is_emptied(self):
        title = field('DOCPROPERTY "Title"', shown("T") + shown("it") + shown("le"))
        self.finish(output=output_parts(header=header_xml(title=title)))
        self.assertIn(
            canon(
                field(
                    'DOCPROPERTY "Title"', shown("User Manual") + shown("") + shown("")
                )
            ),
            self.header(),
        )

    def test_fills_words_own_title_field(self):
        """As Word inserts it from Insert > Field > Title, in any case."""
        for instr in ("TITLE  \\* MERGEFORMAT", "title"):
            with self.subTest(instr):
                title = field(instr, shown("Old"))
                self.finish(output=output_parts(header=header_xml(title=title)))
                self.assertIn(field(instr, shown("User Manual")), self.header())

    def test_fills_a_title_field_named_in_lower_case(self):
        title = field("docproperty title", shown("Old"))
        self.finish(output=output_parts(header=header_xml(title=title)))
        self.assertIn(field("docproperty title", shown("User Manual")), self.header())

    def test_fills_a_title_field_whose_instruction_is_split_across_runs(self):
        """As Word saves an instruction edited in place."""
        title = field('DOCPROPERTY "Ti', shown("Old")).replace(
            " </w:instrText></w:r>",
            '</w:instrText></w:r><w:r><w:instrText>tle" </w:instrText></w:r>',
        )
        self.finish(output=output_parts(header=header_xml(title=title)))
        self.assertIn(shown("User Manual"), self.header())
        self.assertNotIn("Old", self.header())

    def test_fills_a_simple_title_field(self):
        title = '<w:fldSimple w:instr=" DOCPROPERTY Title ">{}</w:fldSimple>'
        self.finish(output=output_parts(header=header_xml(title=title.format(""))))
        self.assertIn(canon(title.format(shown("User Manual"))), self.header())

    def test_fills_a_simple_title_field_storing_a_result(self):
        title = '<w:fldSimple w:instr=" TITLE ">{}</w:fldSimple>'
        stored = title.format(shown("Ti") + shown("tle"))
        self.finish(output=output_parts(header=header_xml(title=stored)))
        self.assertIn(
            canon(title.format(shown("User Manual") + shown(""))), self.header()
        )

    def test_refuses_a_title_field_that_sets_the_title(self):
        """Word would write its text to the property on update."""
        title = field('TITLE "Old"', shown("Old"))
        self.refuses(
            'docx-finish: the header\'s title field sets the title to "Old"',
            output=output_parts(header=header_xml(title=title)),
        )

    def test_reads_no_instruction_from_a_fields_shown_text(self):
        """An instruction's text after a field's separator is none of its code."""
        stray = '<w:r><w:instrText xml:space="preserve"> Title </w:instrText></w:r>'
        title = field("DOCPROPERTY", stray)
        self.refuses(
            "no header carries a title field",
            output=output_parts(header=header_xml(title=title)),
        )

    def test_a_header_without_the_field_is_left_to_the_caller(self):
        header = xml.dom.minidom.parseString(header_xml(title=""))
        self.assertFalse(finish.fill_header_title(header, "User Manual"))


AUTHOR = field('DOCPROPERTY "Author"', "")


def author_header(author=AUTHOR):
    """A header showing the author, a tab, then the title, as a template's may."""
    title = field('DOCPROPERTY "Title"', "")
    return f"<w:hdr {NAMESPACES}><w:p>{author}<w:r><w:tab/></w:r>{title}</w:p></w:hdr>"


class TestAuthor(Case):
    def core(self):
        return xml.dom.minidom.parseString(self.read("docProps/core.xml"))

    def creators(self):
        return [
            "".join(t.data for t in e.childNodes)
            for e in self.core().getElementsByTagNameNS(DC, "creator")
        ]

    def header(self, name="word/header1.xml"):
        return self.read(name).decode()

    def test_sets_the_author_property_pandoc_left_empty(self):
        self.finish(author="Nicolas Williams")
        self.assertEqual(self.creators(), ["Nicolas Williams"])
        title = self.core().getElementsByTagNameNS(DC, "title")
        self.assertEqual([e.firstChild.data for e in title], ["T"])

    def test_escapes_the_author(self):
        self.finish(author="Q&A <Ltd>")
        self.assertEqual(self.creators(), ["Q&A <Ltd>"])

    def test_makes_the_author_property_where_the_part_lacks_it(self):
        core = CORE_XML.replace("<dc:creator />", "")
        self.finish(output=output_parts(core=core), author="Nicolas Williams")
        self.assertEqual(self.creators(), ["Nicolas Williams"])

    def test_declares_dublin_core_where_the_part_binds_it_nowhere(self):
        core = f'<cp:coreProperties xmlns:cp="{CP}"><cp:keywords/></cp:coreProperties>'
        self.finish(output=output_parts(core=core), author="Nicolas Williams")
        self.assertEqual(self.creators(), ["Nicolas Williams"])
        self.assertEqual(self.core().documentElement.getAttributeNS(XMLNS, "dc"), DC)

    def test_takes_the_prefix_the_part_binds_to_dublin_core(self):
        core = (
            f'<cp:coreProperties xmlns:cp="{CP}" xmlns:d="{DC}"><d:title>T</d:title>'
            "</cp:coreProperties>"
        )
        self.finish(output=output_parts(core=core), author="Nicolas Williams")
        self.assertIn(
            b"<d:creator>Nicolas Williams</d:creator>", self.read("docProps/core.xml")
        )

    def test_refuses_two_author_properties(self):
        core = CORE_XML.replace("<dc:creator />", "<dc:creator/><dc:creator/>")
        self.refuses(
            "docProps/core.xml holds 2 dc:creator elements",
            output=output_parts(core=core),
            author="Nicolas Williams",
        )

    def test_refuses_core_properties_binding_dc_elsewhere(self):
        core = f'<cp:coreProperties xmlns:cp="{CP}" xmlns:dc="urn:x"/>'
        self.refuses(
            "binds dc to another namespace",
            output=output_parts(core=core),
            author="Nicolas Williams",
        )

    def test_sets_the_author_property_with_no_author_field_anywhere(self):
        self.finish(header_title=False, author="Nicolas Williams")
        self.assertEqual(self.creators(), ["Nicolas Williams"])
        self.assertNotIn("Nicolas Williams", self.header())

    def test_fills_the_header_author_beside_the_title(self):
        self.finish(output=output_parts(header=author_header()), author="Nicolas W")
        self.assertIn(
            field('DOCPROPERTY "Author"', shown("Nicolas W"))
            + "<w:r><w:tab/></w:r>"
            + field('DOCPROPERTY "Title"', shown("User Manual")),
            self.header(),
        )

    def test_fills_an_author_field_naming_its_property_unquoted(self):
        author = field("DOCPROPERTY  Author  \\* MERGEFORMAT", shown("Old"))
        header = author_header(author)
        self.finish(output=output_parts(header=header), author="Nicolas W")
        self.assertIn(
            field("DOCPROPERTY  Author  \\* MERGEFORMAT", shown("Nicolas W")),
            self.header(),
        )

    def test_fills_an_author_in_a_text_box_and_its_copy(self):
        author = field('DOCPROPERTY "Author"', shown("Old"))
        title = field('DOCPROPERTY "Title"', "")
        box = text_box(f"<w:p>{author}</w:p>")
        header = (
            f'<w:hdr {NAMESPACES} xmlns:mc="{MC}" xmlns:wps="{WPS}" xmlns:v="{VML}">'
            f"{box}<w:p>{title}</w:p></w:hdr>"
        )
        self.finish(output=output_parts(header=header), author="Nicolas W")
        self.assertEqual(
            self.header().count(field('DOCPROPERTY "Author"', shown("Nicolas W"))), 2
        )
        self.assertNotIn("Old", self.header())

    def test_fills_a_header_holding_the_author_alone(self):
        other = f"<w:hdr {NAMESPACES}><w:p>{AUTHOR}</w:p></w:hdr>"
        self.finish(
            output={**output_parts(), "word/header2.xml": other}, author="Nicolas W"
        )
        self.assertIn(
            field('DOCPROPERTY "Author"', shown("Nicolas W")),
            self.header("word/header2.xml"),
        )

    def test_refuses_a_header_author_field_without_an_author(self):
        self.refuses(
            "docx-finish: word/header1.xml holds an Author field, which needs --author",
            output=output_parts(header=author_header()),
        )

    def test_refuses_an_author_field_read_as_word_reads_it_without_an_author(self):
        split = AUTHOR.replace(
            '"Author" </w:instrText></w:r>',
            '"</w:instrText></w:r><w:r><w:instrText>Author" </w:instrText></w:r>',
        )
        for author in (
            split,
            field("docproperty author", ""),
            field("AUTHOR \\* MERGEFORMAT", shown("Template Owner")),
            '<w:fldSimple w:instr=" AUTHOR "/>',
        ):
            with self.subTest(author):
                self.refuses(
                    "docx-finish: word/header1.xml holds an Author field, which "
                    "needs --author",
                    output=output_parts(header=author_header(author)),
                )

    def test_fills_an_author_field_split_across_runs(self):
        author = AUTHOR.replace(
            '"Author" </w:instrText></w:r>',
            '"</w:instrText></w:r><w:r><w:instrText>Author" </w:instrText></w:r>',
        )
        self.finish(output=output_parts(header=author_header(author)), author="N W")
        self.assertIn(shown("N W"), self.header())

    def test_fills_words_own_author_field_over_its_stored_name(self):
        """As Word inserts it from Insert > Field > Author, its owner's name stored."""
        instr = "AUTHOR \\* MERGEFORMAT"
        author = field(instr, shown("Template Owner"))
        self.finish(output=output_parts(header=author_header(author)), author="N W")
        self.assertIn(field(instr, shown("N W")), self.header())
        self.assertNotIn("Template Owner", self.header())

    def test_fills_a_simple_author_field(self):
        author = '<w:fldSimple w:instr=" DOCPROPERTY Author "/>'
        self.finish(output=output_parts(header=author_header(author)), author="N W")
        self.assertIn(
            canon(
                '<w:fldSimple w:instr=" DOCPROPERTY Author ">'
                f"{shown('N W')}</w:fldSimple>"
            ),
            self.header(),
        )

    def test_refuses_an_author_field_that_sets_the_author(self):
        """Word would write its text to the property on update."""
        self.refuses(
            'docx-finish: the header\'s author field sets the author to "Someone"',
            output=output_parts(header=author_header(field('AUTHOR "Someone"', ""))),
            author="N W",
        )

    def test_a_header_holding_the_author_alone_does_not_carry_the_title(self):
        header = f"<w:hdr {NAMESPACES}><w:p>{AUTHOR}</w:p></w:hdr>"
        self.refuses(
            "docx-finish: no header carries a title field",
            output=output_parts(header=header),
            author="N W",
        )

    def test_refuses_a_core_properties_part_holding_something_else(self):
        self.refuses(
            "docx-finish: docProps/core.xml does not hold the core properties",
            output=output_parts(core=f'<dc:creator xmlns:dc="{DC}"/>'),
            author="N W",
        )

    def test_refuses_a_header_author_field_with_no_separator(self):
        author = AUTHOR.replace('<w:r><w:fldChar w:fldCharType="separate"/></w:r>', "")
        self.refuses(
            "docx-finish: the header's author field has no shown text",
            output=output_parts(header=author_header(author)),
            author="Nicolas W",
        )


# The styles pandoc writes code in, found by name, under ids a template saved in another
# language could give them.
CODE_STYLES = {
    "SourceCode": paragraph_style("Quellcode", "Source Code"),
    "VerbatimChar": (
        '<w:style w:type="character" w:styleId="VerbatimZeichen">'
        '<w:name w:val="Verbatim Char"/></w:style>'
    ),
}


def code_run(text, rpr='<w:rStyle w:val="VerbatimZeichen"/>'):
    return f"<w:r><w:rPr>{rpr}</w:rPr><w:t>{text}</w:t></w:r>"


def paragraph(style, *runs):
    return f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>{"".join(runs)}</w:p>'


def titled(body):
    """pandoc's title block and table of contents, then `body` and the section."""
    return (
        '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>T</w:t></w:r></w:p>'
        f"<w:sdt><w:sdtContent>TOC</w:sdtContent></w:sdt>{body}{SECT_BODY}"
    )


class TestCodeBlocks(Case):
    """Whatever the flags, code blocks lose the inline code style pandoc gives them."""

    def output(self, body, **parts):
        output = output_parts(body=titled(body), styles=styles_xml(**CODE_STYLES))
        return {**output, **parts}

    def test_takes_the_inline_code_style_off_a_code_block_s_runs_alone(self):
        block = paragraph(
            "Quellcode",
            code_run("a"),
            code_run("b", '<w:rStyle w:val="VerbatimZeichen"/><w:b/>'),
            code_run("c", '<w:rStyle w:val="KeywordTok"/>'),
        )
        self.finish(
            output=self.output(block),
            number_headings=False,
            new_page_chapters=False,
            header_title=False,
        )
        self.assertIn(
            canon(
                paragraph(
                    "Quellcode",
                    "<w:r><w:t>a</w:t></w:r>",
                    code_run("b", "<w:b/>"),
                    code_run("c", '<w:rStyle w:val="KeywordTok"/>'),
                )
            ),
            self.body(),
        )

    def test_leaves_a_code_block_s_paragraph_mark_its_style(self):
        block = paragraph("Quellcode", code_run("a")).replace(
            "</w:pPr>", '<w:rPr><w:rStyle w:val="VerbatimZeichen"/></w:rPr></w:pPr>'
        )
        self.finish(output=self.output(block))
        self.assertIn(
            canon(block.replace(code_run("a"), "<w:r><w:t>a</w:t></w:r>")),
            self.body(),
        )

    def test_leaves_inline_code_its_style(self):
        inline_code = paragraph("BodyText", code_run("x"))
        self.finish(output=self.output(inline_code))
        self.assertIn(canon(inline_code), self.body())

    def test_takes_it_off_a_code_block_in_a_note_or_comment(self):
        block = paragraph("Quellcode", code_run("a"))
        for name, root in (
            ("word/footnotes.xml", "w:footnotes"),
            ("word/endnotes.xml", "w:endnotes"),
            ("word/comments.xml", "w:comments"),
        ):
            with self.subTest(name):
                story = f"<{root} {NAMESPACES}>{block}</{root}>"
                self.finish(output=self.output("", **{name: story}))
                self.assertIn(
                    canon(paragraph("Quellcode", "<w:r><w:t>a</w:t></w:r>")),
                    self.read(name).decode(),
                )

    def test_leaves_a_code_block_alone_where_either_style_is_missing(self):
        block = paragraph("Quellcode", code_run("a"))
        for missing in CODE_STYLES:
            with self.subTest(missing):
                styles = styles_xml(**{**CODE_STYLES, missing: ""})
                output = output_parts(body=titled(block), styles=styles)
                self.finish(output=output)
                self.assertIn(canon(block), self.body())


def token_style(style_id, name=None, base="VerbatimChar", kind="character", more=""):
    """A style for highlighting code as pandoc 3.1.11 writes one, as it is by default.

    It is based on no style where `base` is None.
    """
    based = "" if base is None else f'<w:basedOn w:val="{base}" />'
    return (
        f'<w:style w:type="{kind}" w:customStyle="1" w:styleId="{style_id}">'
        f'<w:name w:val="{name or style_id}" />{based}{more}'
        '<w:rPr><w:color w:val="007020" /></w:rPr></w:style>'
    )


# pandoc's inline code style, which its token styles are based on, and three of them.
TOKEN_STYLES = {
    "VerbatimChar": (
        '<w:style w:type="character" w:styleId="VerbatimChar">'
        '<w:name w:val="Verbatim Char"/></w:style>'
    ),
    **{t: token_style(t) for t in ("KeywordTok", "AlertTok", "NormalTok")},
}


def token_run(style_id="AlertTok"):
    return f'<w:r><w:rPr><w:rStyle w:val="{style_id}"/></w:rPr><w:t>x</w:t></w:r>'


class TestTokenStyles(Case):
    """Whatever the flags, pandoc's styles for highlighting code go where unused."""

    def style_ids(self):
        styles = xml.dom.minidom.parseString(self.read("word/styles.xml"))
        return [
            s.getAttributeNS(finish.W, "styleId")
            for s in styles.getElementsByTagNameNS(finish.W, "style")
        ]

    def output(self, **styles):
        return output_parts(styles=styles_xml(**{**TOKEN_STYLES, **styles}))

    def test_leaves_out_each_one_nothing_names(self):
        for flags in (True, False):
            with self.subTest(flags=flags):
                self.finish(
                    output=self.output(),
                    number_headings=flags,
                    new_page_chapters=flags,
                    header_title=flags,
                )
                self.assertEqual(self.style_ids(), [*STYLES, "VerbatimChar"])

    def test_keeps_one_the_template_defines(self):
        template = template_parts()
        template["word/styles.xml"] = (
            f"<w:styles {NAMESPACES}>{token_style('AlertTok')}</w:styles>"
        )
        self.finish(template=template, output=self.output())
        self.assertEqual(self.style_ids(), [*STYLES, "VerbatimChar", "AlertTok"])

    def test_keeps_one_any_part_names(self):
        def document(body):
            return "word/document.xml", output_parts(body=titled(body))[
                "word/document.xml"
            ]

        def numbering(link):
            """The bullet list linked to AlertTok as by `link`."""
            bullets = '<w:lvl w:ilvl="0"/>'
            named = f'<w:{link} w:val="AlertTok"/>{bullets}'
            return "word/numbering.xml", numbering_xml().replace(bullets, named, 1)

        def settings(setting):
            return "word/settings.xml", (
                f'<w:settings {NAMESPACES}><w:{setting} w:val="AlertTok"/></w:settings>'
            )

        title = field('DOCPROPERTY "Title"', shown("Title"))
        notes = (
            f'<w:footnotes {NAMESPACES}><w:footnote w:id="1"><w:p>{token_run()}</w:p>'
            "</w:footnote></w:footnotes>"
        )
        levels = (
            lvl(0, "Heading1")
            + '<w:lvl w:ilvl="1"><w:rPr><w:rStyle w:val="AlertTok"/></w:rPr></w:lvl>'
        )
        table = (
            '<w:tbl><w:tblPr><w:tblStyle w:val="AlertTok"/></w:tblPr><w:tblGrid/>'
            "<w:tr><w:tc><w:p/></w:tc></w:tr></w:tbl>"
        )
        for what, (name, data) in (
            ("run", document(paragraph("BodyText", token_run()))),
            ("paragraph", document(paragraph("AlertTok"))),
            ("table", document(table)),
            ("header", ("word/header1.xml", header_xml(title=title + token_run()))),
            ("footnote", ("word/footnotes.xml", notes)),
            ("list level", ("word/numbering.xml", numbering_xml(levels=levels))),
            ("styleLink", numbering("styleLink")),
            ("numStyleLink", numbering("numStyleLink")),
            ("clickAndTypeStyle", settings("clickAndTypeStyle")),
            ("defaultTableStyle", settings("defaultTableStyle")),
        ):
            with self.subTest(what):
                self.finish(output={**self.output(), name: data})
                self.assertEqual(
                    self.style_ids(), [*STYLES, "VerbatimChar", "AlertTok"]
                )

    def test_keeps_one_another_style_names(self):
        for named_by in ("basedOn", "link", "next"):
            with self.subTest(named_by):
                mine = (
                    '<w:style w:type="character" w:styleId="Mine">'
                    f'<w:name w:val="Mine"/><w:{named_by} w:val="AlertTok"/></w:style>'
                )
                self.finish(output=self.output(Mine=mine))
                self.assertEqual(
                    self.style_ids(), [*STYLES, "VerbatimChar", "AlertTok", "Mine"]
                )

    def test_leaves_out_one_only_another_left_out_names(self):
        keyword = token_style("KeywordTok", more='<w:link w:val="AlertTok"/>')
        self.finish(output=self.output(KeywordTok=keyword))
        self.assertEqual(self.style_ids(), [*STYLES, "VerbatimChar"])

    def test_keeps_one_only_a_kept_one_names(self):
        keyword = token_style("KeywordTok", more='<w:link w:val="AlertTok"/>')
        body = titled(paragraph("BodyText", token_run("KeywordTok")))
        document = output_parts(body=body)["word/document.xml"]
        output = {**self.output(KeywordTok=keyword), "word/document.xml": document}
        self.finish(output=output)
        self.assertEqual(
            self.style_ids(), [*STYLES, "VerbatimChar", "KeywordTok", "AlertTok"]
        )

    def test_keeps_one_not_as_pandoc_writes_it(self):
        for what, alert in (
            ("name", token_style("AlertTok", name="Alert")),
            ("base", token_style("AlertTok", base="DefaultParagraphFont")),
            ("type", token_style("AlertTok", kind="paragraph")),
            ("no base", token_style("AlertTok", base=None)),
        ):
            with self.subTest(what):
                self.finish(output=self.output(AlertTok=alert))
                self.assertEqual(
                    self.style_ids(), [*STYLES, "VerbatimChar", "AlertTok"]
                )

    def test_keeps_one_of_an_id_pandoc_does_not_write(self):
        self.finish(output=self.output(AlertTok=token_style("AlertingTok")))
        self.assertEqual(self.style_ids(), [*STYLES, "VerbatimChar", "AlertingTok"])


def numbered(num_id, ilvl, text, style="Compact"):
    """A list item as pandoc writes one, in `style`, or none where it is None."""
    named = "" if style is None else f'<w:pStyle w:val="{style}"/>'
    return (
        f'<w:p><w:pPr>{named}<w:numPr><w:ilvl w:val="{ilvl}"/>'
        f'<w:numId w:val="{num_id}"/></w:numPr></w:pPr><w:r><w:t>{text}</w:t></w:r>'
        "</w:p>"
    )


def level(ilvl, kind, shown, left=None, start=True, hanging=None):
    sides = "".join(
        f' w:{side}="{value}"'
        for side, value in (("left", left), ("hanging", hanging))
        if value is not None
    )
    ind = f"<w:pPr><w:ind{sides}/></w:pPr>" if sides else ""
    begin = '<w:start w:val="1"/>' if start else ""
    return (
        f'<w:lvl w:ilvl="{ilvl}">{begin}<w:numFmt w:val="{kind}"/>'
        f'<w:lvlText w:val="{shown}"/>{ind}</w:lvl>'
    )


def abstract(abstract_id, *levels):
    return (
        f'<w:abstractNum w:abstractNumId="{abstract_id}">{"".join(levels)}'
        "</w:abstractNum>"
    )


def num(num_id, abstract_id, start=None):
    """A w:num; pandoc's numbered ones start each level at `start`."""
    overrides = (
        ""
        if start is None
        else "".join(
            f'<w:lvlOverride w:ilvl="{n}"><w:startOverride w:val="{start}"/>'
            "</w:lvlOverride>"
            for n in range(3)
        )
    )
    return (
        f'<w:num w:numId="{num_id}"><w:abstractNumId w:val="{abstract_id}"/>'
        f"{overrides}</w:num>"
    )


def list_style(style_id, num_id, ilvl=None):
    named = "" if ilvl is None else f'<w:ilvl w:val="{ilvl}"/>'
    return paragraph_style(
        style_id,
        style_id,
        f'<w:pPr><w:numPr>{named}<w:numId w:val="{num_id}"/></w:numPr>'
        '<w:spacing w:before="40"/></w:pPr>',
    )


# The template's list styles, as the house template holds them: the bullets' first
# level in the list's own default.
LIST_STYLES = {
    "ListBullet": list_style("ListBullet", "2"),
    "ListBullet2": list_style("ListBullet2", "2", 1),
    "ListNumber": list_style("ListNumber", "3"),
}
# The template's lists, indented as the house template's are, the heading list among
# them, then pandoc's: its blank bullets for an item's later paragraphs, its bullets,
# its numbers closed by a full stop, and by a parenthesis.
TEMPLATE_LISTS = (
    abstract(
        "1",
        level(0, "bullet", "•", 340, hanging=227),
        level(1, "bullet", "·", 680, hanging=227),
    ),
    abstract(
        "2",
        level(0, "decimal", "%1.", 360, hanging=260),
        level(1, "decimal", "%1.%2.", 720, hanging=320),
    ),
    abstract("7", '<w:styleLink w:val="HeadingNumbers"/>', lvl(0, "Heading1")),
)
PANDOC_LISTS = (
    abstract("990", *(level(n, "bullet", " ", 720 * (n + 1)) for n in range(3))),
    abstract("991", *(level(n, "bullet", "•", 720 * (n + 1)) for n in range(3))),
    abstract("99411", *(level(n, "decimal", f"%{n + 1}.", 720) for n in range(3))),
    abstract("99421", *(level(n, "decimal", f"%{n + 1})", 720) for n in range(3))),
)


def list_numbering(*nums, template=TEMPLATE_LISTS):
    """The template's lists and pandoc's, then `nums`.

    Its w:nums are the template's, 2 for bullets, 3 for numbers and 7 for headings,
    and pandoc's 1000, for the later paragraphs of an item.
    """
    return (
        f"<w:numbering {NAMESPACES}>{''.join(template)}{''.join(PANDOC_LISTS)}"
        + num("2", "1")
        + num("3", "2")
        + num("7", "7")
        + num("1000", "990")
        + "".join(nums)
        + "</w:numbering>"
    )


class TestListStyles(Case):
    """--list-styles, which puts pandoc's lists in the template's list styles."""

    def finish_lists(self, *items, nums=(), styles=None, numbering=None, **parts):
        output = output_parts(
            body=titled("".join(items)),
            styles=styles or styles_xml(**LIST_STYLES),
            numbering=numbering or list_numbering(*nums),
        )
        self.finish(
            output={**output, **parts},
            number_headings=False,
            new_page_chapters=False,
            header_title=False,
            list_styles=True,
        )

    def items(self, name="word/document.xml"):
        """Each paragraph's style, numbering as (ilvl, numId), indent and text."""
        story = xml.dom.minidom.parseString(self.read(name))
        found = []
        for p in story.getElementsByTagName("w:p"):
            text = "".join(t.firstChild.data for t in p.getElementsByTagName("w:t"))
            if not text.startswith("item"):
                continue
            ppr = p.getElementsByTagName("w:pPr")[0]
            style = ppr.getElementsByTagName("w:pStyle")
            numpr = ppr.getElementsByTagName("w:numPr")
            ind = ppr.getElementsByTagName("w:ind")
            found.append(
                (
                    style[0].getAttribute("w:val") if style else None,
                    (
                        numpr[0]
                        .getElementsByTagName("w:ilvl")[0]
                        .getAttribute("w:val"),
                        numpr[0]
                        .getElementsByTagName("w:numId")[0]
                        .getAttribute("w:val"),
                    )
                    if numpr
                    else None,
                    ind[0].getAttribute("w:left") if ind else None,
                    text,
                )
            )
        return found

    def nums(self):
        """Each w:num's abstract list and start overrides, by numId."""
        numbering = xml.dom.minidom.parseString(self.read("word/numbering.xml"))
        return {
            n.getAttribute("w:numId"): (
                n.getElementsByTagName("w:abstractNumId")[0].getAttribute("w:val"),
                {
                    o.getAttribute("w:ilvl"): o.getElementsByTagName("w:startOverride")[
                        0
                    ].getAttribute("w:val")
                    for o in n.getElementsByTagName("w:lvlOverride")
                },
            )
            for n in numbering.getElementsByTagName("w:num")
        }

    def abstracts(self):
        numbering = xml.dom.minidom.parseString(self.read("word/numbering.xml"))
        return [
            a.getAttribute("w:abstractNumId")
            for a in numbering.getElementsByTagName("w:abstractNum")
        ]

    def test_puts_bullets_in_the_template_s_bullet_styles_and_list(self):
        self.finish_lists(
            numbered("1001", 0, "item a"),
            numbered("1002", 1, "item a.1"),
            numbered("1001", 0, "item b"),
            nums=(num("1001", "991"), num("1002", "991")),
        )
        self.assertEqual(
            self.items(),
            [
                ("ListBullet", ("0", "2"), None, "item a"),
                ("ListBullet2", ("1", "2"), None, "item a.1"),
                ("ListBullet", ("0", "2"), None, "item b"),
            ],
        )

    def test_gives_each_numbered_list_a_w_num_of_its_own_from_its_start(self):
        self.finish_lists(
            numbered("1001", 0, "item 1"),
            numbered("1001", 0, "item 2"),
            numbered("1002", 0, "item 3"),
            nums=(num("1001", "99411", 1), num("1002", "99411", 3)),
        )
        self.assertEqual(
            self.items(),
            [
                ("ListNumber", ("0", "1003"), None, "item 1"),
                ("ListNumber", ("0", "1003"), None, "item 2"),
                ("ListNumber", ("0", "1004"), None, "item 3"),
            ],
        )
        nums = self.nums()
        self.assertEqual(nums["1003"], ("2", {"0": "1"}))
        self.assertEqual(nums["1004"], ("2", {"0": "3"}))

    def test_joins_a_nested_numbered_list_to_its_parent_s_w_num(self):
        self.finish_lists(
            numbered("1001", 0, "item 1"),
            numbered("1002", 1, "item 1.1"),
            numbered("1001", 0, "item 2"),
            numbered("1003", 1, "item 2.1"),
            nums=(
                num("1001", "99411", 1),
                num("1002", "99411", 1),
                num("1003", "99411", 1),
            ),
        )
        self.assertEqual(
            self.items(),
            [
                ("ListNumber", ("0", "1004"), None, "item 1"),
                ("ListNumber", ("1", "1004"), None, "item 1.1"),
                ("ListNumber", ("0", "1004"), None, "item 2"),
                ("ListNumber", ("1", "1004"), None, "item 2.1"),
            ],
        )
        self.assertEqual(self.nums()["1004"], ("2", {"0": "1"}))

    def test_counts_a_nested_numbered_list_on_from_the_one_before_in_its_item(self):
        self.finish_lists(
            numbered("1001", 0, "item 1"),
            numbered("1002", 1, "item 1.1"),
            numbered("1000", 0, "item 1, again", style=None),
            numbered("1003", 1, "item 1.2"),
            numbered("1003", 1, "item 1.3"),
            numbered("1000", 0, "item 1, again", style=None),
            numbered("1004", 1, "item 1.4"),
            numbered("1001", 0, "item 2"),
            numbered("1005", 1, "item 2.1"),
            nums=(
                num("1001", "99411", 1),
                num("1002", "99411", 1),
                num("1003", "99411", 2),
                num("1004", "99411", 4),
                num("1005", "99411", 1),
            ),
        )
        self.assertEqual(
            [numbering for _, numbering, _, text in self.items() if numbering],
            [("0", "1006")] + [("1", "1006")] * 4 + [("0", "1006"), ("1", "1006")],
        )

    def test_styles_a_nested_numbered_item_list_number_2_where_the_template_has_it(
        self,
    ):
        styles = {**LIST_STYLES, "ListNumber2": list_style("ListNumber2", "3", 1)}
        self.finish_lists(
            numbered("1001", 0, "item 1"),
            numbered("1002", 1, "item 1.1"),
            nums=(num("1001", "99411", 1), num("1002", "99411", 1)),
            styles=styles_xml(**styles),
        )
        self.assertEqual(
            [style for style, *_ in self.items()], ["ListNumber", "ListNumber2"]
        )

    def test_puts_bullets_nested_in_a_numbered_item_on_the_bullet_list(self):
        self.finish_lists(
            numbered("1001", 0, "item 1"),
            numbered("1002", 1, "item 1.a"),
            numbered("1000", 1, "item 1.a, again", style=None),
            numbered("1000", 0, "item 1, again", style=None),
            numbered("1003", 1, "item 1.1"),
            numbered("1001", 0, "item 2"),
            nums=(
                num("1001", "99411", 1),
                num("1002", "991"),
                num("1003", "99411", 1),
            ),
        )
        self.assertEqual(
            self.items(),
            [
                ("ListNumber", ("0", "1004"), None, "item 1"),
                ("ListBullet2", ("1", "2"), None, "item 1.a"),
                (None, None, "680", "item 1.a, again"),
                (None, None, "360", "item 1, again"),
                ("ListNumber", ("1", "1004"), None, "item 1.1"),
                ("ListNumber", ("0", "1004"), None, "item 2"),
            ],
        )

    def test_numbers_a_list_nested_in_a_bulleted_item_on_a_w_num_of_its_own(self):
        self.finish_lists(
            numbered("1001", 0, "item a"),
            numbered("1002", 1, "item a.1"),
            numbered("1002", 1, "item a.2"),
            numbered("1000", 1, "item a.2, again", style=None),
            numbered("1001", 0, "item b"),
            numbered("1003", 1, "item b.3"),
            nums=(
                num("1001", "991"),
                num("1002", "99411", 1),
                num("1003", "99411", 3),
            ),
            # Which it takes over ListNumber2, a style for the second number level.
            styles=styles_xml(
                **LIST_STYLES, ListNumber2=list_style("ListNumber2", "3", 1)
            ),
        )
        self.assertEqual(
            self.items(),
            [
                ("ListBullet", ("0", "2"), None, "item a"),
                ("ListNumber", ("0", "1004"), "680", "item a.1"),
                ("ListNumber", ("0", "1004"), "680", "item a.2"),
                (None, None, "680", "item a.2, again"),
                ("ListBullet", ("0", "2"), None, "item b"),
                ("ListNumber", ("0", "1005"), "680", "item b.3"),
            ],
        )
        self.assertIn(
            '<w:pStyle w:val="ListNumber"/><w:numPr><w:ilvl w:val="0"/>'
            '<w:numId w:val="1005"/></w:numPr><w:ind w:left="680" w:hanging="227"/>'
            "</w:pPr>",
            self.body(),
        )
        nums = self.nums()
        self.assertEqual(nums["1004"], ("2", {"0": "1"}))
        self.assertEqual(nums["1005"], ("2", {"0": "3"}))

    def test_styles_a_loose_item_written_in_no_style(self):
        self.finish_lists(
            numbered("1001", 0, "item a", style=None), nums=(num("1001", "991"),)
        )
        self.assertIn('<w:pPr><w:pStyle w:val="ListBullet"/><w:numPr>', self.body())

    def test_keeps_the_style_of_a_block_an_item_opens_with(self):
        self.finish_lists(
            numbered("1001", 0, "item code 1", style="SourceCode"),
            numbered("1002", 1, "item code 1.1", style="SourceCode"),
            numbered("1001", 0, "item quote 2", style="BlockText"),
            numbered("1003", 0, "item a"),
            numbered("1004", 1, "item code a.1", style="SourceCode"),
            nums=(
                num("1001", "99411", 1),
                num("1002", "99411", 1),
                num("1003", "991"),
                num("1004", "99411", 1),
            ),
        )
        self.assertEqual(
            self.items(),
            [
                ("SourceCode", ("0", "1005"), None, "item code 1"),
                ("SourceCode", ("1", "1005"), None, "item code 1.1"),
                ("BlockText", ("0", "1005"), None, "item quote 2"),
                ("ListBullet", ("0", "2"), None, "item a"),
                ("SourceCode", ("0", "1006"), "680", "item code a.1"),
            ],
        )

    def test_indents_an_item_s_later_paragraphs_as_its_text(self):
        later = paragraph("SourceCode", "<w:r><w:t>item code</w:t></w:r>").replace(
            "</w:pPr>",
            '<w:numPr><w:ilvl w:val="1"/><w:numId w:val="1000"/></w:numPr>'
            '<w:jc w:val="left"/></w:pPr>',
        )
        self.finish_lists(
            numbered("1001", 0, "item a"),
            numbered("1000", 0, "item a, again", style=None),
            numbered("1002", 0, "item 1"),
            numbered("1000", 0, "item 1, again", style=None),
            numbered("1003", 1, "item 1.1"),
            later,
            nums=(
                num("1001", "991"),
                num("1002", "99411", 1),
                num("1003", "99411", 1),
            ),
        )
        self.assertEqual(
            self.items(),
            [
                ("ListBullet", ("0", "2"), None, "item a"),
                (None, None, "340", "item a, again"),
                ("ListNumber", ("0", "1004"), None, "item 1"),
                (None, None, "360", "item 1, again"),
                ("ListNumber", ("1", "1004"), None, "item 1.1"),
                ("SourceCode", None, "720", "item code"),
            ],
        )
        self.assertIn(
            '<w:pStyle w:val="SourceCode"/><w:ind w:left="720"/><w:jc w:val="left"/>',
            self.body(),
        )

    def test_finishes_lists_in_notes_and_comments_each_from_its_start(self):
        for name, root in (
            ("word/footnotes.xml", "w:footnotes"),
            ("word/endnotes.xml", "w:endnotes"),
            ("word/comments.xml", "w:comments"),
        ):
            with self.subTest(name):
                story = f"<{root} {NAMESPACES}>{numbered('1002', 0, 'item n')}</{root}>"
                self.finish_lists(
                    numbered("1001", 0, "item 1"),
                    nums=(num("1001", "99411", 1), num("1002", "99411", 1)),
                    **{name: story},
                )
                self.assertEqual(
                    self.items(name), [("ListNumber", ("0", "1004"), None, "item n")]
                )
                self.assertEqual(self.nums()["1004"], ("2", {"0": "1"}))

    def test_leaves_out_pandoc_s_lists_it_moved_every_item_off(self):
        self.finish_lists(
            numbered("1001", 0, "item a"),
            numbered("1002", 0, "item 1"),
            nums=(num("1001", "991"), num("1002", "99411", 1)),
        )
        # Its continuation list, which nothing named, stays.
        self.assertEqual(set(self.nums()), {"2", "3", "7", "1000", "1003"})
        self.assertEqual(self.abstracts(), ["1", "2", "7", "990", "99421"])

    def test_keeps_a_list_a_style_names_or_a_kept_w_num_uses(self):
        self.finish_lists(
            numbered("2", 0, "item a"),
            numbered("1001", 0, "item b"),
            nums=(num("1001", "991"), num("1002", "991")),
        )
        self.assertEqual(set(self.nums()), {"2", "3", "7", "1000", "1002"})
        self.assertEqual(
            self.abstracts(), ["1", "2", "7", "990", "991", "99411", "99421"]
        )

    def test_puts_a_new_w_num_before_numbering_s_closing_cleanup_id(self):
        self.finish_lists(
            numbered("1001", 0, "item 1"),
            nums=(num("1001", "99411", 1), '<w:numIdMacAtCleanup w:val="1"/>'),
        )
        numbering = xml.dom.minidom.parseString(self.read("word/numbering.xml"))
        elements = [
            e.tagName
            for e in numbering.documentElement.childNodes
            if e.nodeType == e.ELEMENT_NODE
        ]
        self.assertEqual(elements[-2:], ["w:num", "w:numIdMacAtCleanup"])
        self.assertIn("1002", self.nums())

    def test_without_the_flag_leaves_lists_alone(self):
        numbering = list_numbering(num("1001", "991"))
        output = output_parts(
            body=titled(numbered("1001", 0, "item a")),
            styles=styles_xml(),
            numbering=numbering,
        )
        self.finish(output=output)
        self.assertIn(canon(numbered("1001", 0, "item a")), self.body())
        self.assertEqual(self.items()[0][1], ("0", "1001"))

    def test_refuses_what_the_template_s_lists_cannot_show(self):
        nums = (
            num("1001", "991"),
            num("1002", "99411", 1),
            num("1003", "99421", 1),
            num("1004", "99411", 3),
            num("1005", "99411", 1),
            num("1006", "99411", 1),
        )
        for case, (items, message) in {
            "a third level": (
                [
                    numbered("1001", 0, "outer"),
                    numbered("1001", 1, "inner"),
                    numbered("1001", 2, "third"),
                ],
                (
                    "the list item 'third' is nested three deep, where the template's "
                    "lists have two"
                ),
            ),
            "a parenthesis": (
                [numbered("1003", 0, "one")],
                (
                    "the list item 'one' is numbered decimal as '%1)', which the "
                    "template's lists cannot show"
                ),
            ),
            "a nested start": (
                [numbered("1002", 0, "outer"), numbered("1004", 1, "inner")],
                (
                    "the list item 'inner' is in a nested numbered list starting at 3, "
                    "where the template's second level starts each at 1"
                ),
            ),
            "a nested list restarting in its item": (
                [
                    numbered("1002", 0, "outer"),
                    numbered("1005", 1, "inner"),
                    numbered("1000", 0, "outer, again", style=None),
                    numbered("1006", 1, "again"),
                ],
                (
                    "the list item 'again' is in a nested numbered list starting at 1, "
                    "where the template's second level counts on from the nested list "
                    "before it in its item, to 2"
                ),
            ),
            "a later paragraph of no item": (
                [numbered("1000", 0, "later", style=None)],
                "the paragraph 'later' continues no list item",
            ),
            "a later paragraph of a nested item past a new item": (
                [
                    numbered("1001", 0, "outer"),
                    numbered("1001", 1, "inner"),
                    numbered("1001", 0, "next"),
                    numbered("1000", 1, "later", style=None),
                ],
                "the paragraph 'later' continues no list item",
            ),
        }.items():
            with self.subTest(case):
                self.refuses(
                    f"docx-finish: word/document.xml: {message}",
                    output=output_parts(
                        body=titled("".join(items)),
                        styles=styles_xml(**LIST_STYLES),
                        numbering=list_numbering(*nums),
                    ),
                    list_styles=True,
                )

    def test_refuses_a_template_lacking_what_the_step_needs(self):
        unlisted = paragraph_style("ListNumber", "List Number")
        for case, (styles, template, message) in {
            "no ListBullet": (
                {"ListBullet": ""},
                TEMPLATE_LISTS,
                "template has no ListBullet style",
            ),
            "no ListBullet2": (
                {"ListBullet2": ""},
                TEMPLATE_LISTS,
                "template has no ListBullet2 style",
            ),
            "no ListNumber": (
                {"ListNumber": ""},
                TEMPLATE_LISTS,
                "template has no ListNumber style",
            ),
            "List Number in no list": (
                {"ListNumber": unlisted},
                TEMPLATE_LISTS,
                "template's ListNumber style is in no list",
            ),
            "List Number at its second level": (
                {"ListNumber": list_style("ListNumber", "3", 1)},
                TEMPLATE_LISTS,
                "template's ListNumber style numbers at level 1, not 0",
            ),
            "a level the list lacks": (
                {"ListBullet2": list_style("ListBullet2", "2", 4)},
                TEMPLATE_LISTS,
                (
                    "template's ListBullet2 style names list 2 level 4, which its "
                    "numbering lacks"
                ),
            ),
            "numbers with one level": (
                {},
                (TEMPLATE_LISTS[0], abstract("2", level(0, "decimal", "%1.", 360))),
                "template's ListNumber list has no second level for nested lists",
            ),
        }.items():
            with self.subTest(case):
                self.refuses(
                    message,
                    output=output_parts(
                        body=titled(""),
                        styles=styles_xml(**{**LIST_STYLES, **styles}),
                        numbering=list_numbering(template=template),
                    ),
                    list_styles=True,
                )

    def test_refuses_a_later_paragraph_its_template_level_sets_no_indent_for(self):
        template = (
            abstract("1", level(0, "bullet", "•"), level(1, "bullet", "·")),
            *TEMPLATE_LISTS[1:],
        )
        self.refuses(
            "template's bullet list's level 0 sets no indent for an item's later "
            "paragraphs",
            output=output_parts(
                body=titled(
                    numbered("1001", 0, "item a")
                    + numbered("1000", 0, "item a, again", style=None)
                ),
                styles=styles_xml(**LIST_STYLES),
                numbering=list_numbering(num("1001", "991"), template=template),
            ),
            list_styles=True,
        )

    def test_refuses_numbers_in_bullets_their_template_level_sets_no_indent_for(self):
        for case, bullet in {
            "no indent": level(1, "bullet", "·"),
            "no hanging indent": level(1, "bullet", "·", 680),
        }.items():
            template = (
                abstract("1", level(0, "bullet", "•", 340, hanging=227), bullet),
                *TEMPLATE_LISTS[1:],
            )
            with self.subTest(case):
                self.refuses(
                    "template's bullet list's level 1 sets no left and hanging indent "
                    "for a numbered list nested in a bulleted one",
                    output=output_parts(
                        body=titled(
                            numbered("1001", 0, "item a")
                            + numbered("1002", 1, "item a.1")
                        ),
                        styles=styles_xml(**LIST_STYLES),
                        numbering=list_numbering(
                            num("1001", "991"),
                            num("1002", "99411", 1),
                            template=template,
                        ),
                    ),
                    list_styles=True,
                )


class TestCommandLine(Case):
    """tools/docx-finish run as tools/docx-render runs it, its arguments on argv."""

    def main(self, *args, output=None):
        """Run `main()` on the fixtures, `output` as pandoc's, returning its stdout.

        What it printed to stderr is kept as `self.stderr`. `main()` turns every warning
        into an error for the rest of the process, so the filters are restored around
        it.
        """
        write(self.template, template_parts())
        write(self.out, output or output_parts())
        stdout = io.StringIO()
        stderr = io.StringIO()
        try:
            with (
                unittest.mock.patch.object(sys, "argv", ["docx-finish", *args]),
                warnings.catch_warnings(),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                finish.main()
        finally:
            self.stderr = stderr.getvalue()
        return stdout.getvalue()

    def required(self):
        return ["--input", self.out, "--template", self.template, "--title", "Ttl"]

    def test_puts_each_argument_in_its_own_place(self):
        self.main(
            *("--input", self.out, "--template", self.template),
            *("--category", "Kicker Words", "--title", "Title Words"),
            *("--subtitle", "Subtitle Words", "--version", "9.8"),
            *("--date", "2027-12-31", "--header-title"),
        )
        body = self.body()
        self.assertIn(filled("Label", "category", "Kicker Words"), body)
        self.assertIn(filled("Title", "title", "Title Words"), body)
        self.assertIn(filled("Subtitle", "subject", "Subtitle Words"), body)
        self.assertIn(meta("Version 9.8 · 31 Dec 2027"), body)
        self.assertIn(
            field('DOCPROPERTY "Title"', shown("Title Words")),
            self.read("word/header1.xml").decode(),
        )

    def test_prints_nothing(self):
        self.assertEqual(self.main(*self.required()), "")

    def test_sets_the_author_given(self):
        self.main(*self.required(), "--author", "Nicolas Williams")
        self.assertIn(
            b"<dc:creator>Nicolas Williams</dc:creator>",
            self.read("docProps/core.xml"),
        )

    def test_refuses_a_blank_author_before_reading_anything(self):
        for author in ("", " ", "\t \n"):
            with self.subTest(author=author):
                with self.assertRaises(SystemExit) as raised:
                    self.main(*self.required(), "--author", author)
                self.assertEqual(raised.exception.code, 2)
                self.assertTrue(
                    self.stderr.startswith("Usage: docx-finish "), self.stderr
                )
                self.assertIn("the author is blank", self.stderr)
                self.assertEqual(self.read("docProps/core.xml"), CORE_XML.encode())

    def test_without_the_optional_flags_writes_no_kicker_subtitle_or_meta_text(self):
        self.main(*self.required())
        body = self.body()
        self.assertIn(filled("Title", "title", "Ttl"), body)
        self.assertNotIn('w:alias w:val="Category"', body)
        self.assertNotIn('w:pStyle w:val="Subtitle"', body)
        self.assertIn(
            '<w:p><w:pPr><w:pStyle w:val="Meta"/></w:pPr><w:r>'
            '<w:t xml:space="preserve"/></w:r></w:p>',
            body,
        )

    def test_runs_only_the_steps_its_flags_ask_for(self):
        for flag, done in (
            ("--new-page-chapters", lambda: "Heading1NewPage" in self.body()),
            ("--number-headings", lambda: "numPr" in self.style("Heading2")),
            (
                "--header-title",
                lambda: "Ttl" in self.read("word/header1.xml").decode(),
            ),
        ):
            with self.subTest(flag):
                self.main(*self.required())
                self.assertFalse(done())
                self.main(*self.required(), flag)
                self.assertTrue(done())

    def test_puts_lists_in_the_template_s_list_styles_only_with_list_styles(self):
        output = output_parts(
            body=titled(numbered("1001", 0, "item a")),
            styles=styles_xml(**LIST_STYLES),
            numbering=list_numbering(num("1001", "991")),
        )
        self.main(*self.required(), output=output)
        self.assertIn(canon(numbered("1001", 0, "item a")), self.body())
        self.main(*self.required(), "--list-styles", output=output)
        self.assertIn(
            canon(numbered("2", 0, "item a", style="ListBullet")), self.body()
        )

    def test_exits_with_usage_status_without_a_required_flag(self):
        for missing in ("--input", "--template", "--title"):
            with self.subTest(missing):
                args = self.required()
                at = args.index(missing)
                del args[at : at + 2]
                with self.assertRaises(SystemExit) as raised:
                    self.main(*args)
                self.assertEqual(raised.exception.code, 2)
                self.assertTrue(
                    self.stderr.startswith("Usage: docx-finish "), self.stderr
                )

    def test_refuses_a_blank_title_before_reading_anything(self):
        """The cover would show no title."""
        for title in ("", " ", "\t \n"):
            with self.subTest(title=title):
                args = self.required()
                args[args.index("--title") + 1] = title
                with self.assertRaises(SystemExit) as raised:
                    self.main(*args)
                self.assertEqual(raised.exception.code, 2)
                self.assertTrue(
                    self.stderr.startswith("Usage: docx-finish "), self.stderr
                )
                self.assertIn("the title is blank", self.stderr)
                with zipfile.ZipFile(self.out) as z:
                    self.assertIn(b"<w:t>T</w:t>", z.read("word/document.xml"))

    def test_refuses_a_malformed_date_before_reading_anything(self):
        with self.assertRaises(SystemExit) as raised:
            self.main(*self.required(), "--date", "20260904")
        self.assertEqual(raised.exception.code, 2)
        self.assertTrue(self.stderr.startswith("Usage: docx-finish "), self.stderr)
        self.assertIn("'20260904' is not a YYYY-MM-DD date", self.stderr)
        with zipfile.ZipFile(self.out) as z:
            self.assertIn(b"<w:t>T</w:t>", z.read("word/document.xml"))


class TestRefusals(Case):
    def test_a_template_without_building_blocks(self):
        parts = template_parts()
        del parts[GLOSSARY]
        self.refuses("no building blocks", template=parts)

    def test_a_template_without_a_cover_page(self):
        other = cover_part("".join(PARAS.values()), gallery="custom1")
        self.refuses("0 cover pages", template=template_parts(parts=[other]))

    def test_a_template_with_two_cover_pages(self):
        one = cover_part("".join(PARAS.values()))
        self.refuses("2 cover pages", template=template_parts(parts=[one, one]))

    def test_a_cover_without_a_title_control(self):
        self.refuses(
            "no content control bound to the title",
            template=template_parts(
                title='<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr></w:p>'
            ),
        )

    def test_a_cover_not_ending_on_its_section_break(self):
        for sect in ("", SECT_P + "<w:p/>"):
            with self.subTest(sect):
                self.refuses(
                    "does not end on a paragraph holding its section break",
                    template=template_parts(sect=sect),
                )

    def test_a_cover_section_that_names_a_header(self):
        sect = SECT_P.replace(
            "<w:sectPr>", '<w:sectPr><w:headerReference r:id="rId9"/>'
        )
        self.refuses("names a header or footer", template=template_parts(sect=sect))

    def test_a_control_bound_to_nothing(self):
        title = control("Title", "title", "x").replace(data_binding("title"), "")
        self.refuses(
            "the content control Title, bound to nothing docx-finish fills",
            template=template_parts(kicker=title),
        )

    def test_a_control_bound_to_what_it_does_not_fill(self):
        creator = control("Label", "title", "x").replace(
            "ns0:title[1]", "ns0:creator[1]"
        )
        self.refuses(
            "bound to /ns1:coreProperties[1]/ns0:creator[1], which docx-finish does "
            "not fill",
            template=template_parts(kicker=creator),
        )

    def test_a_control_bound_to_another_store(self):
        other = control("Label", "title", "x").replace(
            "{6C3C8BC8-F283-45AE-878A-BAB7291924A1}",
            "{00000000-0000-0000-0000-000000000000}",
        )
        self.refuses(
            "which docx-finish does not fill", template=template_parts(kicker=other)
        )

    def test_a_control_with_no_text_run(self):
        title = control("Title", "title", "x").replace(
            '<w:r><w:t xml:space="preserve">x</w:t></w:r>', "<w:r><w:tab/></w:r>"
        )
        self.refuses(
            "control bound to the title holds no text run",
            template=template_parts(title=title),
        )

    def test_an_empty_control_whose_paragraph_holds_the_section_break(self):
        kicker = control("Label", "category", "x").replace(
            '<w:pStyle w:val="Label"/>',
            '<w:pStyle w:val="Label"/><w:sectPr><w:titlePg/></w:sectPr>',
        )
        self.refuses(
            "section break would go with its empty category",
            template=template_parts(kicker="", sect=kicker),
            category="",
        )

    def test_an_empty_control_sharing_its_paragraph_with_a_filled_one(self):
        """Leaving out the paragraph would take the title with it, in either order."""
        for first, second in (("category", "title"), ("title", "category")):
            with self.subTest(first):
                shared = (
                    '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr>'
                    f"{inline(first, 'x')}<w:r><w:t> – </w:t></w:r>"
                    f"{inline(second, 'y')}</w:p>"
                )
                self.refuses(
                    "template's cover title would go with its empty category",
                    template=template_parts(kicker="", title=shared),
                    category="",
                )

    def test_an_empty_control_in_the_paragraph_a_filled_one_holds(self):
        """The title's text run is in the paragraph that would go, not its control."""
        title = (
            f"<w:sdt><w:sdtPr>{data_binding('title')}</w:sdtPr><w:sdtContent>"
            '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>[Title]</w:t></w:r>'
            f"{inline('category', 'x')}</w:p></w:sdtContent></w:sdt>"
        )
        self.refuses(
            "template's cover title would go with its empty category",
            template=template_parts(kicker="", title=title),
            category="",
        )

    def test_an_empty_control_holding_a_filled_one(self):
        subtitle = (
            f"<w:sdt><w:sdtPr>{data_binding('category')}</w:sdtPr><w:sdtContent>"
            f"{PARAS['subtitle']}</w:sdtContent></w:sdt>"
        )
        self.refuses(
            "template's cover subject would go with its empty category",
            template=template_parts(kicker="", subtitle=subtitle),
            category="",
        )

    def test_a_cover_naming_a_note_or_comment(self):
        """Its id would name the document's note or comment of the same id."""
        for reference in (
            '<w:r><w:footnoteReference w:id="1"/></w:r>',
            '<w:r><w:endnoteReference w:id="1"/></w:r>',
            '<w:r><w:commentReference w:id="0"/></w:r>',
            '<w:commentRangeStart w:id="0"/>',
            '<w:commentRangeEnd w:id="0"/>',
        ):
            with self.subTest(reference):
                name = re.match(r"(?:<w:r>)?<(w:\w+)", reference).group(1)
                self.refuses(
                    f"template's cover holds a {name}, which docx-finish cannot "
                    "carry into the document",
                    template=template_parts(rule=f"<w:p>{reference}</w:p>"),
                )

    def test_a_cover_page_without_a_body(self):
        part = cover_part("").replace("<w:docPartBody></w:docPartBody>", "")
        self.refuses(
            "template's cover page has no body", template=template_parts(parts=[part])
        )

    def test_two_meta_paragraphs(self):
        self.refuses(
            "2 Meta paragraphs, not at most 1",
            template=template_parts(meta=PARAS["meta"] * 2),
        )

    def test_two_meta_paragraphs_in_a_text_box(self):
        self.refuses(
            "2 Meta paragraphs, not at most 1",
            template=with_text_boxes(template_parts(meta=text_box(PARAS["meta"] * 2))),
        )

    def test_a_meta_paragraph_holding_a_control(self):
        meta_p = (
            '<w:p><w:pPr><w:pStyle w:val="Meta"/></w:pPr><w:sdt><w:sdtPr>'
            f"{data_binding('category')}</w:sdtPr><w:sdtContent><w:r><w:t>x</w:t>"
            "</w:r></w:sdtContent></w:sdt></w:p>"
        )
        self.refuses(
            "Meta paragraph holds a content control",
            template=template_parts(meta=meta_p),
        )

    def test_a_cover_naming_a_relationship_other_than_an_image_it_embeds(self):
        """Carried across, its id would name whatever pandoc numbered the same."""
        for name, rule in (
            (
                "hyperlink",
                (
                    '<w:p><w:hyperlink r:id="rId1"><w:r><w:t>x</w:t></w:r>'
                    "</w:hyperlink></w:p>"
                ),
            ),
            ("linked image", LOGO_P.replace('r:embed="rId1"', 'r:link="rId1"')),
        ):
            with self.subTest(name):
                self.refuses(
                    "a relationship docx-finish cannot carry into the document",
                    template=template_parts(rule=rule),
                )

    def test_a_cover_embedding_what_is_not_an_image(self):
        parts = template_parts()
        parts[GLOSSARY_RELS] = relationships(("oleObject", "../embeddings/x.bin"))
        self.refuses("embeds rId1, which is not an image", template=parts)

    def test_a_cover_embedding_an_image_outside_the_template(self):
        parts = template_parts()
        parts[GLOSSARY_RELS] = parts[GLOSSARY_RELS].replace(
            'Target="../media/image1.png"',
            'Target="https://example.com/x.png" TargetMode="External"',
        )
        self.refuses("embeds rId1, which is outside it", template=parts)

    def test_a_logo_whose_relationship_is_missing(self):
        logo = LOGO_P.replace('r:embed="rId1"', 'r:embed="rId7"')
        self.refuses("no relationship rId7", template=template_parts(logo=logo))

    def test_a_logo_whose_svg_relationship_is_missing(self):
        logo = SVG_LOGO_P.replace('r:embed="rId2"', 'r:embed="rId7"')
        self.refuses("no relationship rId7", template=template_parts(logo=logo))

    def test_a_template_missing_its_glossarys_relationships(self):
        parts = template_parts()
        del parts[GLOSSARY_RELS]
        self.refuses(f"has no {GLOSSARY_RELS}", template=parts)

    def test_a_template_missing_an_image_its_glossary_names(self):
        parts = template_parts()
        del parts["word/media/image1.png"]
        self.refuses("targets word/media/image1.png, which it lacks", template=parts)

    def test_a_template_declaring_no_content_type_for_an_image(self):
        parts = template_parts()
        parts["[Content_Types].xml"] = f'<Types xmlns="{TYPES}"></Types>'
        self.refuses("no content type for word/media/image1.png", template=parts)

    def test_a_glossary_that_is_not_well_formed(self):
        parts = template_parts()
        parts[GLOSSARY] = parts[GLOSSARY].replace("</w:docParts>", "")
        self.refuses(f"{GLOSSARY}: not well-formed", template=parts)

    def test_a_template_that_is_not_a_zip(self):
        write(self.out, output_parts())
        (self.root / "template.dotx").write_bytes(b"not a zip")
        with self.assertRaises(SystemExit) as raised:
            finish.finish(self.out, self.template, "", "T", "", "", "")
        self.assertEqual(
            str(raised.exception),
            f"docx-finish: {self.template}: File is not a zip file",
        )

    def corrupt_template(self, method, offset):
        """A template of one entry, compressed by `method`, corrupt at `offset`."""
        write(self.out, output_parts())
        with zipfile.ZipFile(self.template, "w", method) as z:
            z.writestr("word/styles.xml", "<w:styles/>" * 100)
        with open(self.template, "rb") as f:
            data = bytearray(f.read())
        with zipfile.ZipFile(self.template) as z:
            [info] = z.infolist()
        # Past the local header, into the compressed data.
        start = info.header_offset + 30 + len(info.filename) + offset
        data[start : start + 4] = b"\xff\xff\xff\xff"
        with open(self.template, "wb") as f:
            f.write(data)

    def test_a_template_with_a_corrupt_entry(self):
        """Each compression's decoder fails in its own way.

        LZMA's data opens on its properties, after a four-byte header.
        """
        for method, offset, message in (
            (zipfile.ZIP_DEFLATED, 0, "invalid"),
            (zipfile.ZIP_BZIP2, 0, "Invalid data stream"),
            (zipfile.ZIP_LZMA, 4, "Invalid or unsupported options"),
        ):
            with self.subTest(method):
                self.corrupt_template(method, offset)
                with self.assertRaises(SystemExit) as raised:
                    finish.finish(self.out, self.template, "", "T", "", "", "")
                self.assertRegex(
                    str(raised.exception),
                    rf"^docx-finish: {re.escape(str(self.template))}: .*{message}",
                )

    def test_a_template_naming_an_entry_in_utf8_that_is_not(self):
        write(self.out, output_parts())
        with zipfile.ZipFile(self.template, "w") as z:
            z.writestr("w\u00f6rd.xml", "<w:styles/>")
        # The same length, so only the name's bytes change, its UTF-8 flag still set.
        template = self.root / "template.dotx"
        data = template.read_bytes().replace("\u00f6".encode(), b"\xff\xfe")
        template.write_bytes(data)
        with self.assertRaises(SystemExit) as raised:
            finish.finish(self.out, self.template, "", "T", "", "", "")
        self.assertRegex(
            str(raised.exception),
            rf"^docx-finish: {re.escape(str(self.template))}: 'utf-8' codec can't "
            "decode byte 0xff",
        )

    def test_an_input_holding_a_part_twice(self):
        """Only one could be read and written back, and nothing is left beside it."""
        write(self.template, template_parts())
        with zipfile.ZipFile(self.out, "w") as z:
            for name, data in output_parts().items():
                z.writestr(name, data)
            with warnings.catch_warnings(action="ignore"):
                z.writestr("word/styles.xml", "<w:styles/>")
        with self.assertRaises(SystemExit) as raised:
            finish.finish(self.out, self.template, "", "T", "", "", "")
        self.assertEqual(
            str(raised.exception),
            f"docx-finish: {self.out} holds word/styles.xml twice",
        )
        self.assertEqual(
            sorted(p.name for p in self.root.iterdir()), ["out.docx", "template.dotx"]
        )

    def test_a_document_that_cannot_be_written(self):
        """The input is left as it was, and nothing beside it."""
        write(self.template, template_parts())
        write(self.out, output_parts())
        with (
            unittest.mock.patch.object(
                finish.zipfile.ZipFile,
                "writestr",
                side_effect=OSError(28, "No space left on device"),
            ),
            self.assertRaises(SystemExit) as raised,
        ):
            finish.finish(self.out, self.template, "", "T", "", "", "")
        self.assertEqual(
            str(raised.exception), f"docx-finish: {self.out}: No space left on device"
        )
        self.assertEqual(
            sorted(p.name for p in self.root.iterdir()), ["out.docx", "template.dotx"]
        )
        with zipfile.ZipFile(self.out) as z:
            self.assertIn(b"<w:t>T</w:t>", z.read("word/document.xml"))

    def test_a_document_whose_temporary_copy_cannot_be_removed(self):
        """The failure that stopped the run is the one reported."""
        write(self.template, template_parts())
        write(self.out, output_parts())
        with (
            unittest.mock.patch.object(
                finish.zipfile.ZipFile,
                "writestr",
                side_effect=OSError(28, "No space left on device"),
            ),
            unittest.mock.patch.object(
                finish.os, "remove", side_effect=OSError(13, "Permission denied")
            ),
            self.assertRaises(SystemExit) as raised,
        ):
            finish.finish(self.out, self.template, "", "T", "", "", "")
        self.assertEqual(
            str(raised.exception), f"docx-finish: {self.out}: No space left on device"
        )

    def test_a_temporary_copy_that_cannot_be_opened(self):
        """A file in its place is not the run's, so it is left as it was."""
        write(self.template, template_parts())
        write(self.out, output_parts())
        tmp = self.root / "out.docx.tmp"
        tmp.write_bytes(b"the user's")
        with (
            unittest.mock.patch.object(
                finish,
                "open",
                create=True,
                side_effect=PermissionError(13, "Permission denied", str(tmp)),
            ),
            self.assertRaises(SystemExit) as raised,
        ):
            finish.finish(self.out, self.template, "", "T", "", "", "")
        self.assertEqual(
            str(raised.exception), f"docx-finish: {tmp}: Permission denied"
        )
        self.assertEqual(tmp.read_bytes(), b"the user's")

    def test_a_temporary_copy_whose_place_a_directory_holds(self):
        write(self.template, template_parts())
        write(self.out, output_parts())
        tmp = self.root / "out.docx.tmp"
        tmp.mkdir()
        with self.assertRaises(SystemExit) as raised:
            finish.finish(self.out, self.template, "", "T", "", "", "")
        self.assertEqual(str(raised.exception), f"docx-finish: {tmp}: Is a directory")
        self.assertTrue(tmp.is_dir())

    def test_an_input_that_is_missing(self):
        write(self.template, template_parts())
        with self.assertRaises(SystemExit) as raised:
            finish.finish(self.out, self.template, "", "T", "", "", "")
        self.assertEqual(
            str(raised.exception), f"docx-finish: {self.out}: No such file or directory"
        )

    def test_output_with_no_toc_to_anchor_on(self):
        self.refuses(
            "has no table of contents, so no title block to replace",
            output=output_parts(body=SECT_BODY),
        )
