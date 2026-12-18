"""tools/docx-finish on the smallest template and pandoc output carrying each case."""

import argparse
import re
import unittest
import unittest.mock
import warnings
import xml.dom.minidom
import zipfile

import command_line
import temp_tree
import tools_loader
from docx_fixture import (
    DC,
    DEFAULTS,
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
    titled,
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
    return canon(control(style, prop, text))


def meta(text):
    return (
        '<w:p><w:pPr><w:pStyle w:val="Meta"/></w:pPr><w:r>'
        f'<w:t xml:space="preserve">{text}</w:t></w:r></w:p>'
    )


def inline(prop, text):
    """A control bound to `prop`, to stand in a paragraph."""
    sdt = control("Label", prop, text)
    return sdt[sdt.index("<w:sdt>") : sdt.index("</w:p>")]


def block(prop, style, text):
    """A control bound to `prop` holding a paragraph in `style`."""
    return (
        f"<w:sdt><w:sdtPr>{data_binding(prop)}</w:sdtPr><w:sdtContent><w:p><w:pPr>"
        f'<w:pStyle w:val="{style}"/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>'
        "</w:sdtContent></w:sdt>"
    )


def cell(content):
    return (
        '<w:tbl><w:tr><w:tc><w:tcPr><w:tcW w:w="4000" w:type="dxa"/></w:tcPr>'
        f"{content}</w:tc></w:tr></w:tbl>"
    )


def text_box(content):
    """A paragraph holding a text box as Word saves one, with a VML copy."""
    return (
        '<w:p><w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
        '<wp:inline><wp:docPr id="5" name="box"/><wps:wsp><wps:cNvPr id="5" '
        f'name="box"/><wps:txbx><w:txbxContent>{content}</w:txbxContent></wps:txbx>'
        "</wps:wsp></wp:inline></w:drawing></mc:Choice><mc:Fallback><w:pict>"
        f"<v:shape><v:textbox><w:txbxContent>{content}</w:txbxContent></v:textbox>"
        "</v:shape></w:pict></mc:Fallback></mc:AlternateContent></w:r></w:p>"
    )


def with_namespaces(parts, declarations):
    """`parts` with its glossary's root declaring `declarations` too."""
    parts[GLOSSARY] = parts[GLOSSARY].replace(
        "<w:glossaryDocument ", f"<w:glossaryDocument {declarations} "
    )
    return parts


def with_text_boxes(parts):
    return with_namespaces(parts, f'xmlns:mc="{MC}" xmlns:wps="{WPS}" xmlns:v="{VML}"')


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
            "lang": "en-GB",
            "version": "1.2",
            "version_label": "Version",
            "date": "2026-09-04",
            "date_format": "long",
            "list_styles": False,
            "author": None,
            "opening": "cover",
            "contents": True,
            **FLAGS,
            **kw,
        }
        finish.finish(
            argparse.Namespace(input=self.out, template=self.template, **args)
        )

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
        return body[: body.index("<w:sdt><w:sdtContent>")]

    def root_element(self):
        return xml.dom.minidom.parseString(
            self.read("word/document.xml")
        ).documentElement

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
    def test_puts_the_whole_cover_in_place_of_the_title_block(self):
        self.finish()
        self.assertNotIn("<w:t>T</w:t>", self.body())
        self.assertEqual(
            self.cover(),
            canon(
                LOGO_P.replace('r:embed="rId1"', 'r:embed="rIdCover1"')
                + control("Label", "category", "Example Engine")
                + control("Title", "title", "User Manual")
                + control("Subtitle", "subject", "How to run it")
                + PARAS["rule"]
                + meta("Version 1.2 · 4 September 2026")
                + SECT_P
            ),
        )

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

    def test_fills_a_control_bound_to_the_core_properties_in_lower_case(self):
        title = control("Title", "title", "[Title]").replace(
            "{6C3C8BC8-F283-45AE-878A-BAB7291924A1}",
            "{6c3c8bc8-f283-45ae-878a-bab7291924a1}",
        )
        self.finish(template=template_parts(title=title))
        self.assertIn("User Manual", self.cover())

    def test_leaves_out_a_control_given_no_value_with_its_paragraph(self):
        self.finish(category="")
        self.assertNotIn('w:pStyle w:val="Label"', self.body())

    def test_fills_or_leaves_out_a_control_standing_among_paragraphs(self):
        subtitle = block("subject", "Subtitle", "[Subject]")
        self.finish(template=template_parts(subtitle=subtitle))
        self.assertIn("<w:t>How to run it</w:t>", self.cover())
        self.finish(template=template_parts(subtitle=subtitle), subtitle="")
        self.assertNotIn('w:val="Subtitle"', self.cover())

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

    def test_empties_a_cells_last_paragraph_rather_than_leave_it_out(self):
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
        self.assertIn(f"</w:tcPr>{canon(PARAS['rule'])}</w:tc>", self.cover())

    def test_keeps_a_paragraph_for_an_empty_control_holding_a_cells_last(self):
        subtitle = cell(block("subject", "Subtitle", "[Subject]"))
        self.finish(template=template_parts(subtitle=subtitle), subtitle="")
        cover = self.cover()
        self.assertIn(
            '</w:tcPr><w:p><w:pPr><w:pStyle w:val="Subtitle"/></w:pPr></w:p></w:tc>',
            cover,
        )
        self.assertNotIn("Subject", cover)

    def test_writes_the_version_line_into_a_text_box_and_its_copy(self):
        parts = with_text_boxes(template_parts(meta=text_box(PARAS["meta"])))
        self.finish(template=parts)
        self.assertEqual(self.cover().count(meta("Version 1.2 · 4 September 2026")), 2)

    def test_the_version_line_leaves_out_what_it_is_not_given(self):
        for label, version, date, line in (
            ("Version", "1.2", "", "Version 1.2"),
            ("Version", "", "4 Sept 2026", "4 Sept 2026"),
            ("Version", "", "", ""),
            ("", "1.2", "4 Sept 2026", "1.2 · 4 Sept 2026"),
        ):
            with self.subTest(label=label, version=version, date=date):
                self.assertEqual(finish.version_line(label, version, date), line)

    def test_writes_the_version_line_in_the_document_s_language(self):
        output = output_parts(styles=styles_xml().replace("en-GB", "cs-CZ"))
        self.finish(output=output, lang="cs-CZ", version_label="Verze")
        self.assertIn(meta("Verze 1.2 · 4. září 2026"), self.cover())

    def test_fills_a_control_in_the_document_s_language(self):
        title = control("Title", "title", "[Title]").replace(
            "<w:r>", '<w:r><w:rPr><w:b/><w:lang w:val="cs-CZ"/></w:rPr>'
        )
        self.finish(template=template_parts(title=title))
        self.assertIn(
            '<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">User Manual</w:t>',
            self.cover(),
        )


class TestOpenings(Case):
    def test_puts_the_letterhead_in_place_of_the_title_block(self):
        """The template's body, less its section and the paragraph text starts in."""
        parts = template_parts()
        parts["word/document.xml"] = (
            f"<w:document {NAMESPACES}><w:body>{LOGO_P}{PARAS['title']}"
            f'<w:p><w:pPr><w:jc w:val="left"/></w:pPr></w:p>{SECT_BODY}</w:body>'
            "</w:document>"
        )
        parts["word/_rels/document.xml.rels"] = relationships(
            ("image", "media/image1.png")
        )
        self.finish(template=parts, opening="letterhead")
        self.assertEqual(
            self.cover(),
            canon(
                LOGO_P.replace('r:embed="rId1"', 'r:embed="rIdLetterhead1"')
                + control("Title", "title", "User Manual")
            ),
        )
        self.assertEqual(self.read("word/media/letterhead-1.png"), LOGO)

    def test_puts_a_letterhead_holding_no_control_in_place(self):
        company = "<w:p><w:r><w:t>Example Ltd</w:t></w:r></w:p>"
        parts = template_parts()
        parts["word/document.xml"] = (
            f"<w:document {NAMESPACES}><w:body>{company}<w:p/>{SECT_BODY}</w:body>"
            "</w:document>"
        )
        self.finish(template=parts, opening="letterhead")
        self.assertEqual(self.cover(), canon(company))

    def test_puts_nothing_in_place_of_the_title_block_with_none(self):
        self.finish(opening="none")
        self.assertEqual(self.cover(), "")

    def test_leaves_the_contents_out_with_no_contents(self):
        self.finish(contents=False)
        self.assertNotIn("TOCHeading", self.body())
        self.assertIn(
            canon(SECT_P) + canon(H1).replace("Heading1", "Heading1NewPage"),
            self.body(),
        )

    def test_heads_the_contents_in_the_document_s_language(self):
        for lang in ("cs-CZ", "cs"):
            with self.subTest(lang=lang):
                styles = styles_xml().replace("en-GB", lang)
                self.finish(output=output_parts(styles=styles), lang=lang)
                self.assertIn(
                    '<w:pStyle w:val="TOCHeading"/></w:pPr><w:r>'
                    '<w:t xml:space="preserve">Obsah</w:t>',
                    self.body(),
                )

    def test_finds_pandoc_s_word_by_the_whole_tag_in_pandoc_s_case(self):
        for lang, word in (
            ("zh-hant", "目錄"),
            ("is-IS", "Efnisyfirlit"),
            ("ko", "차례"),
        ):
            with self.subTest(lang=lang):
                self.assertEqual(finish.contents_word(lang), word)

    def test_dates_nothing_without_an_opening(self):
        """So a tag CLDR cannot read stops no run that shows no date."""
        lang = "en-GB-x-house"
        output = output_parts(styles=styles_xml().replace("en-GB", lang))
        self.finish(output=output, lang=lang, opening="none", contents=False)

    def test_heads_contents_only_in_a_language_pandoc_has_a_word_for(self):
        output = output_parts(styles=styles_xml().replace("en-GB", "cy"))
        self.refuses(
            "pandoc has no translations into cy, so no word for Contents",
            output=output,
            lang="cy",
        )
        self.finish(output=output, lang="cy", contents=False)

    def test_heads_the_contents_whatever_id_the_template_gives_its_style(self):
        heading = "Inhaltsverzeichnisberschrift"
        self.finish(output=output_parts(titled(H1).replace("TOCHeading", heading)))
        self.assertIn(
            canon(
                f'<w:p><w:pPr><w:pStyle w:val="{heading}"/></w:pPr><w:r>'
                '<w:t xml:space="preserve">Contents</w:t></w:r></w:p>'
            ),
            self.body(),
        )


class TestNamespaces(Case):
    def word_saved(self):
        """A cover as Word saves one, naming namespaces pandoc's root lacks."""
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
        return with_namespaces(
            template_parts(logo=logo + box),
            f'xmlns:mc="{MC}" xmlns:w14="{W14}" xmlns:wp14="{WP14}" '
            f'xmlns:wps="{WPS}" mc:Ignorable="w14 wp14"',
        )

    def test_declares_every_prefix_the_cover_uses(self):
        self.finish(template=self.word_saved())
        root = self.root_element()
        for prefix, uri in (("w14", W14), ("wp14", WP14), ("wps", WPS), ("mc", MC)):
            self.assertEqual(root.getAttributeNS(XMLNS, prefix), uri)
        self.assertEqual(root.getAttributeNS(MC, "Ignorable"), "w14 wp14")

    def test_declares_nothing_a_cover_does_not_need(self):
        self.finish()
        self.assertEqual(
            sorted(a.localName for a in self.root_element().attributes.values()),
            ["a", "pic", "r", "w", "wp"],
        )

    def test_adds_to_an_mc_ignorable_the_document_already_has(self):
        output = output_parts()
        output["word/document.xml"] = output["word/document.xml"].replace(
            "<w:document ",
            f'<w:document xmlns:mc="{MC}" xmlns:o="urn:o" mc:Ignorable="o" ',
        )
        self.finish(template=self.word_saved(), output=output)
        self.assertEqual(
            self.root_element().getAttributeNS(MC, "Ignorable"), "o w14 wp14"
        )

    def test_declares_a_prefix_named_only_in_a_choices_requires(self):
        box = (
            '<w:p><w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:r/>'
            "</mc:Choice><mc:Fallback/></mc:AlternateContent></w:r></w:p>"
        )
        parts = with_namespaces(
            template_parts(rule=box), f'xmlns:mc="{MC}" xmlns:wps="{WPS}"'
        )
        self.finish(template=parts)
        self.assertEqual(self.root_element().getAttributeNS(XMLNS, "wps"), WPS)

    def test_declares_a_prefix_named_only_in_a_compatibility_attribute(self):
        rule = '<w:p mc:Ignorable="w14" mc:ProcessContent="wps:x"/>'
        parts = with_namespaces(
            template_parts(rule=rule),
            f'xmlns:mc="{MC}" xmlns:w14="{W14}" xmlns:wps="{WPS}"',
        )
        self.finish(template=parts)
        root = self.root_element()
        self.assertEqual(root.getAttributeNS(XMLNS, "w14"), W14)
        self.assertEqual(root.getAttributeNS(XMLNS, "wps"), WPS)

    def test_refuses_a_prefix_named_in_a_choices_requires_but_never_bound(self):
        box = (
            '<w:p><w:r><mc:AlternateContent><mc:Choice Requires="zz"><w:r/>'
            "</mc:Choice><mc:Fallback/></mc:AlternateContent></w:r></w:p>"
        )
        parts = with_namespaces(template_parts(rule=box), f'xmlns:mc="{MC}"')
        self.refuses("template's cover names the undeclared prefix zz", template=parts)

    def test_refuses_a_document_binding_mc_to_another_namespace(self):
        parts = with_namespaces(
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
        """An emptied control's paragraph takes the prefix the control declared."""
        sdt = (
            f'<x:sdt xmlns:x="{finish.W}"><x:sdtPr>'
            f"{data_binding('subject').replace('w:', 'x:')}</x:sdtPr><x:sdtContent>"
            "<x:p><x:r><x:t>[Subject]</x:t></x:r></x:p></x:sdtContent></x:sdt>"
        )
        parts = with_namespaces(
            template_parts(subtitle=cell(sdt) + "<w:p><x:y/></w:p>"), 'xmlns:x="urn:x"'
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

    def types(self):
        return self.read("[Content_Types].xml").decode()

    def test_copies_the_logo_and_points_the_cover_at_it(self):
        self.finish()
        self.assertEqual(self.read("word/media/cover-1.png"), LOGO)
        self.assertIn(
            f'<Relationship Id="rIdCover1" Type="{finish.IMAGE_REL}" '
            'Target="media/cover-1.png"/>',
            self.rels(),
        )

    def test_copies_the_logos_svg_and_points_its_svgblip_at_it(self):
        self.finish(template=template_parts(logo=SVG_LOGO_P))
        self.assertEqual(self.read("word/media/cover-2.svg"), SVG)
        self.assertIn(
            f'<Relationship Id="rIdCover2" Type="{finish.IMAGE_REL}" '
            'Target="media/cover-2.svg"/>',
            self.rels(),
        )
        self.assertIn(svg_blip("rIdCover2"), self.body())
        self.assertIn(
            '<Default Extension="svg" ContentType="image/svg+xml"/>', self.types()
        )

    def test_leaves_the_parts_alone_for_a_cover_without_images(self):
        output = output_parts()
        self.finish(template=template_parts(logo=""), output=output)
        self.assertEqual([n for n in self.names() if n.startswith("word/media/")], [])
        self.assertEqual(self.rels(), output["word/_rels/document.xml.rels"])
        self.assertEqual(self.types(), output["[Content_Types].xml"])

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

    def test_takes_a_media_name_the_document_does_not_use_whatever_its_case(self):
        self.finish(output={**output_parts(), "word/media/Cover-1.PNG": b"pandoc's"})
        self.assertEqual(self.read("word/media/Cover-1.PNG"), b"pandoc's")
        self.assertEqual(self.read("word/media/cover-2.png"), LOGO)

    def test_declares_png_once(self):
        types = (
            f'<Types xmlns="{TYPES}">'
            '<Default Extension="png" ContentType="image/png"/></Types>'
        )
        self.finish(output={**output_parts(), "[Content_Types].xml": types})
        self.assertEqual(self.types().count('Extension="png"'), 1)

    def test_overrides_an_extension_the_document_types_otherwise(self):
        types = (
            f'<Types xmlns="{TYPES}">'
            '<Default Extension="png" ContentType="image/x"/></Types>'
        )
        self.finish(output={**output_parts(), "[Content_Types].xml": types})
        self.assertIn(
            '<Override PartName="/word/media/cover-1.png" ContentType="image/png"/>',
            self.types(),
        )

    def test_takes_an_images_content_type_from_an_override_whatever_its_case(self):
        parts = template_parts()
        parts["[Content_Types].xml"] = (
            f'<Types xmlns="{TYPES}"><Override PartName="/WORD/Media/Image1.PNG" '
            'ContentType="image/x-special"/></Types>'
        )
        self.finish(template=parts)
        self.assertIn(
            '<Default Extension="png" ContentType="image/x-special"/>', self.types()
        )

    def test_copies_an_image_its_glossary_targets_from_the_package_root(self):
        parts = template_parts()
        parts[GLOSSARY_RELS] = parts[GLOSSARY_RELS].replace(
            'Target="../media/image1.png"', 'Target="/word/media/image1.png"'
        )
        self.finish(template=parts)
        self.assertEqual(self.read("word/media/cover-1.png"), LOGO)


class TestIds(Case):
    def drawing_ids(self):
        return re.findall(r'<\w+:(?:docPr|cNvPr) id="(\d+)"', self.cover())

    def bookmarks(self):
        return re.findall(
            r'<w:bookmark(Start|End) w:id="(\d+)"(?: w:name="(\w+)")?/>', self.body()
        )

    def mark(self, id_, name):
        return (
            f'<w:p><w:bookmarkStart w:id="{id_}" w:name="{name}"/><w:r><w:t>x</w:t>'
            f'</w:r><w:bookmarkEnd w:id="{id_}"/></w:p>'
        )

    def test_gives_each_drawing_an_id_the_document_does_not_use(self):
        body = titled(
            '<w:p><wp:docPr id="9" name="x"/><pic:cNvPr id="4" name="y"/></w:p>'
        )
        self.finish(
            template=template_parts(logo=LOGO_P + LOGO_P),
            output=output_parts(body=body),
        )
        self.assertEqual(self.drawing_ids(), ["10", "10", "11", "11"])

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
        self.assertEqual(self.drawing_ids(), ["8", "8"])

    def test_gives_each_shape_in_a_group_an_id_of_its_own(self):
        group = (
            '<w:p><w:r><w:drawing><wp:anchor><wp:docPr id="1" name="group"/>'
            '<wpg:wgp><wpg:cNvPr id="2" name="g"/><wps:wsp><wps:cNvPr id="3" name="a"/>'
            '</wps:wsp><wps:wsp><wps:cNvPr id="4" name="b"/></wps:wsp></wpg:wgp>'
            "</wp:anchor></w:drawing></w:r></w:p>"
        )
        parts = with_namespaces(
            template_parts(logo=LOGO_P + group), f'xmlns:wpg="{WPG}" xmlns:wps="{WPS}"'
        )
        self.finish(template=parts)
        self.assertEqual(self.drawing_ids(), ["1", "1", "2", "3", "4", "5"])

    def test_gives_an_id_under_no_drawing_one_of_its_own(self):
        lone = '<w:p><w:r><wp:docPr id="1" name="lone"/></w:r></w:p>'
        self.finish(template=template_parts(logo=LOGO_P + lone))
        self.assertEqual(self.drawing_ids(), ["1", "1", "2"])

    def test_gives_each_bookmark_an_id_the_document_does_not_use(self):
        body = titled(self.mark(0, "intro") + self.mark(4, "usage"))
        self.finish(
            template=template_parts(rule=self.mark(0, "_GoBack") + self.mark(3, "b")),
            output=output_parts(body=body),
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

    def test_gives_each_bookmark_an_id_no_note_uses(self):
        self.finish(
            template=template_parts(rule=self.mark(0, "_GoBack")),
            output={
                **output_parts(),
                "word/footnotes.xml": (
                    f"<w:footnotes {NAMESPACES}>{self.mark(9, 'n')}</w:footnotes>"
                ),
            },
        )
        self.assertEqual(self.bookmarks()[0], ("Start", "10", "_GoBack"))


class TestFlags(Case):
    def test_without_flags_leaves_alone_and_needs_nothing_their_steps_need(self):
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
        for name in ("word/styles.xml", "word/numbering.xml", "word/header1.xml"):
            self.assertEqual(self.read(name).decode(), output[name])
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


class TestDate(unittest.TestCase):
    def test_writes_the_date_in_full_as_the_language_does(self):
        for lang, written in (
            ("en-GB", "4 September 2026"),
            ("en-US", "September 4, 2026"),
            ("cs-CZ", "4. září 2026"),
        ):
            with self.subTest(lang=lang):
                self.assertEqual(finish.format_date("2026-09-04", lang), written)
        self.assertEqual(finish.format_date("", "en-GB"), "")

    def test_writes_the_date_in_a_pattern_given(self):
        for lang, written in (("en-GB", "4 Sept 2026"), ("cs-CZ", "4 zář 2026")):
            with self.subTest(lang=lang):
                self.assertEqual(
                    finish.format_date("2026-09-04", lang, "d MMM y"), written
                )

    def test_refuses_every_other_form(self):
        for value in ("20260904", "2026-13-01"):
            with self.assertRaises(ValueError):
                finish.format_date(value, "en-GB")


class TestChapters(Case):
    def test_every_chapter_starts_a_page_and_lower_headings_are_left_alone(self):
        self.finish()
        body = self.body()
        self.assertIn('<w:pStyle w:val="Heading1NewPage"/>', body)
        self.assertNotIn('w:val="Heading1"', body)
        self.assertIn(H2, body)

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

    def test_numpr_follows_what_the_schema_puts_before_it_past_whitespace(self):
        head = '<w:style w:type="paragraph" w:styleId="Heading1NewPage"><w:pPr>'
        ppr = '\n  <w:pStyle w:val="Heading1"/>\n  <w:jc w:val="left"/>\n'
        styles = xml.dom.minidom.parseString(
            styles_xml(Heading1NewPage=f"{head}{ppr}</w:pPr></w:style>")
        )
        numbering = xml.dom.minidom.parseString(
            numbering_xml(levels=lvl(0, "Heading1"))
        )
        finish.tie_heading_numbers(styles, numbering, new_page=True)
        self.assertIn(
            f'{head}\n  <w:pStyle w:val="Heading1"/>{self.numpr(0)}\n'
            '  <w:jc w:val="left"/>\n</w:pPr></w:style>',
            styles.documentElement.toxml(),
        )

    def test_the_list_names_the_new_page_chapter_and_the_plain_one_is_left(self):
        self.finish()
        numbering = self.read("word/numbering.xml").decode()
        self.assertIn(lvl(0, "Heading1NewPage"), numbering)
        self.assertNotIn('"Heading1"', numbering)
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
            [e] = [
                e
                for e in styles.getElementsByTagNameNS(finish.W, local)
                if e.parentNode.parentNode.parentNode.getAttributeNS(
                    finish.W, "styleId"
                )
                == "Heading2"
            ]
            self.assertEqual(e.getAttributeNS(finish.W, "val"), value)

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


AUTHOR = field('DOCPROPERTY "Author"', "")


def author_header(author=AUTHOR):
    """A header showing the author, a tab, then the title."""
    title = field('DOCPROPERTY "Title"', "")
    return f"<w:hdr {NAMESPACES}><w:p>{author}<w:r><w:tab/></w:r>{title}</w:p></w:hdr>"


class TestHeaderTitle(Case):
    def header(self, name="word/header1.xml"):
        return self.read(name).decode()

    def finish_header(self, field_xml, **kw):
        self.finish(output=output_parts(header=header_xml(title=field_xml)), **kw)

    def refuses_header(self, message, field_xml, **kw):
        self.refuses(
            message, output=output_parts(header=header_xml(title=field_xml)), **kw
        )

    def test_shows_the_title_in_the_document_s_language(self):
        title = field(
            'DOCPROPERTY "Title"',
            '<w:r><w:rPr><w:b/><w:lang w:val="en-US"/></w:rPr><w:t>Title</w:t></w:r>',
        )
        self.finish_header(title)
        self.assertIn(
            field(
                'DOCPROPERTY "Title"',
                "<w:r><w:rPr><w:b/></w:rPr><w:t>User Manual</w:t></w:r>",
            ),
            self.header(),
        )

    def test_shows_the_title_and_keeps_the_field_and_the_company(self):
        self.finish()
        self.assertIn(field('DOCPROPERTY "Title"', shown("User Manual")), self.header())
        self.assertIn(
            field('DOCPROPERTY "Company"', shown("Example Ltd")), self.header()
        )

    def test_the_first_shown_run_takes_the_title_and_the_rest_empty(self):
        self.finish_header(field('DOCPROPERTY "Title"', shown("Ti") + shown("tle")))
        self.assertIn(
            canon(field('DOCPROPERTY "Title"', shown("User Manual") + shown(""))),
            self.header(),
        )

    def test_fills_a_title_field_naming_its_property_unquoted(self):
        instr = "DOCPROPERTY  Title  \\* MERGEFORMAT"
        self.finish_header(field(instr, shown("Title")))
        self.assertIn(field(instr, shown("User Manual")), self.header())

    def test_fills_words_own_title_field(self):
        instr = "title  \\* MERGEFORMAT"
        self.finish_header(field(instr, shown("Old")))
        self.assertIn(field(instr, shown("User Manual")), self.header())

    def test_fills_a_title_field_as_its_switches_case_it(self):
        """Word's \\* switches, whatever their case, case the title a field stores."""
        for instr, text in (
            ("DOCPROPERTY Title \\* Upper", "THE USER MANUAL"),
            ('DOCPROPERTY "Title" \\* lower \\* MERGEFORMAT', "the user manual"),
            ("TITLE \\* Caps", "The User MANUAL"),
            ("title \\* FirstCap \\* CHARFORMAT", "The user MANUAL"),
            ("DOCPROPERTY Title \\* MERGEFORMAT", "the user MANUAL"),
        ):
            with self.subTest(instr=instr):
                self.finish_header(field(instr, shown("Old")), title="the user MANUAL")
                self.assertIn(field(instr, shown(text)), self.header())

    def test_fills_a_simple_author_field_as_its_switch_cases_it(self):
        author = '<w:fldSimple w:instr=" AUTHOR \\* Upper ">{}</w:fldSimple>'
        header = author_header(author.format(shown("Old")))
        self.finish(output=output_parts(header=header), author="Nicolas W")
        self.assertIn(canon(author.format(shown("NICOLAS W"))), self.header())

    def test_refuses_a_title_field_with_an_unsupported_switch(self):
        for instr in ("DOCPROPERTY Title \\* Roman", "TITLE \\* MERGEFORMAT \\* Roman"):
            with self.subTest(instr=instr):
                self.refuses_header(
                    "word/header1.xml: the title field: unsupported switch \\* Roman",
                    field(instr, shown("Old")),
                )

    def test_fills_a_title_field_whose_instruction_is_split_across_runs(self):
        title = field('DOCPROPERTY "Ti', shown("Old")).replace(
            " </w:instrText></w:r>",
            '</w:instrText></w:r><w:r><w:instrText>tle" </w:instrText></w:r>',
        )
        self.finish_header(title)
        self.assertIn(shown("User Manual"), self.header())
        self.assertNotIn("Old", self.header())

    def test_fills_a_title_field_that_stores_no_result(self):
        self.finish_header(field('DOCPROPERTY "Title"', ""))
        self.assertIn(field('DOCPROPERTY "Title"', shown("User Manual")), self.header())

    def test_fills_a_title_field_that_stores_no_result_its_end_formatted(self):
        title = field('DOCPROPERTY "Title"', "").replace(
            '<w:r><w:fldChar w:fldCharType="end"/>',
            '<w:r><w:rPr><w:noProof/></w:rPr><w:fldChar w:fldCharType="end"/>',
        )
        self.finish_header(title)
        self.assertIn(
            f"{shown('User Manual')}<w:r><w:rPr><w:noProof/></w:rPr>"
            '<w:fldChar w:fldCharType="end"/>',
            self.header(),
        )

    def test_fills_a_simple_title_field_storing_a_result_or_none(self):
        title = '<w:fldSimple w:instr=" DOCPROPERTY Title ">{}</w:fldSimple>'
        self.finish_header(title.format(""))
        self.assertIn(canon(title.format(shown("User Manual"))), self.header())
        self.finish_header(title.format(shown("Ti") + shown("tle")))
        self.assertIn(
            canon(title.format(shown("User Manual") + shown(""))), self.header()
        )

    def test_fills_the_header_that_has_it_among_those_that_do_not(self):
        other = f"<w:hdr {NAMESPACES}><w:p/></w:hdr>"
        self.finish(output={**output_parts(), "word/header2.xml": other})
        self.assertIn(shown("User Manual"), self.header())
        self.assertEqual(self.header("word/header2.xml"), other)

    def test_refuses_when_no_header_carries_the_title(self):
        self.refuses_header("no header carries a title field", "")

    def test_refuses_a_property_merely_starting_with_title(self):
        self.refuses_header(
            "no header carries a title field",
            field('DOCPROPERTY "TitleShort"', shown("Title")),
        )

    def test_reads_no_instruction_from_a_fields_shown_text(self):
        stray = '<w:r><w:instrText xml:space="preserve"> Title </w:instrText></w:r>'
        self.refuses_header(
            "no header carries a title field", field("DOCPROPERTY", stray)
        )

    def test_refuses_a_title_field_that_never_ends(self):
        title = field('DOCPROPERTY "Title"', shown("Title")).replace(
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>', ""
        )
        self.refuses_header("the header's title field never ends", title)

    def test_refuses_a_title_field_showing_only_a_tab(self):
        """A tab is no text run, though its element's name begins as one does."""
        self.refuses_header(
            "the header's title field has no shown text",
            field('DOCPROPERTY "Title"', "<w:r><w:tab/></w:r>"),
        )

    def test_refuses_a_title_field_that_sets_the_title(self):
        """Word would write its text to the property on update."""
        self.refuses_header(
            'the header\'s title field sets the title to "Old"',
            field('TITLE "Old"', shown("Old")),
        )

    def test_refuses_a_title_field_inside_another_fields_result(self):
        """Its text is the outer field's too, which filling either would overwrite."""
        title = field('DOCPROPERTY "Title"', shown("Old"))
        simple = f'<w:fldSimple w:instr=" TITLE ">{shown("Old")}</w:fldSimple>'
        for fields, outer in (
            (field('DOCPROPERTY  "Title"', title), 'DOCPROPERTY "Title"'),
            (field("DOCPROPERTY Company", title), "DOCPROPERTY Company"),
            (field("IF 1 = 1 x", simple), "IF 1 = 1 x"),
            (f'<w:fldSimple w:instr="PAGE">{title}</w:fldSimple>', "PAGE"),
        ):
            with self.subTest(fields=fields):
                self.refuses_header(
                    "word/header1.xml: the title field: unsupported inside the stored "
                    f"result of {{ {outer} }}",
                    fields,
                )

    def test_fills_a_title_field_inside_another_fields_instruction(self):
        """Word takes its result as part of that instruction, not of the result."""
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
        self.finish_header(outer.format(field('DOCPROPERTY "Title"', shown("Old"))))
        self.assertIn(
            outer.format(field('DOCPROPERTY "Title"', shown("User Manual"))),
            self.header(),
        )

    def test_fills_the_author_beside_the_title(self):
        self.finish(output=output_parts(header=author_header()), author="Nicolas W")
        self.assertIn(
            field('DOCPROPERTY "Author"', shown("Nicolas W"))
            + "<w:r><w:tab/></w:r>"
            + field('DOCPROPERTY "Title"', shown("User Manual")),
            self.header(),
        )

    def test_fills_words_own_author_field_over_its_stored_name(self):
        instr = "AUTHOR \\* MERGEFORMAT"
        author = field(instr, shown("Template Owner"))
        self.finish(output=output_parts(header=author_header(author)), author="N W")
        self.assertIn(field(instr, shown("N W")), self.header())

    def test_fills_a_header_holding_the_author_alone(self):
        other = f"<w:hdr {NAMESPACES}><w:p>{AUTHOR}</w:p></w:hdr>"
        self.finish(
            output={**output_parts(), "word/header2.xml": other}, author="Nicolas W"
        )
        self.assertIn(
            field('DOCPROPERTY "Author"', shown("Nicolas W")),
            self.header("word/header2.xml"),
        )

    def test_a_header_holding_the_author_alone_does_not_carry_the_title(self):
        self.refuses(
            "no header carries a title field",
            output=output_parts(
                header=f"<w:hdr {NAMESPACES}><w:p>{AUTHOR}</w:p></w:hdr>"
            ),
            author="N W",
        )

    def test_refuses_an_author_field_without_an_author(self):
        self.refuses(
            "word/header1.xml holds an Author field, which needs --author",
            output=output_parts(header=author_header()),
        )


class TestAuthor(Case):
    def core(self):
        return xml.dom.minidom.parseString(self.read("docProps/core.xml"))

    def creators(self):
        return [
            "".join(t.data for t in e.childNodes)
            for e in self.core().getElementsByTagNameNS(DC, "creator")
        ]

    def test_sets_the_author_property_pandoc_left_empty(self):
        self.finish(author="Nicolas Williams")
        self.assertEqual(self.creators(), ["Nicolas Williams"])
        title = self.core().getElementsByTagNameNS(DC, "title")
        self.assertEqual([e.firstChild.data for e in title], ["T"])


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


class TestCodeBlocks(Case):
    def output(self, body, styles=CODE_STYLES):
        return output_parts(body=titled(body), styles=styles_xml(**styles))

    def test_takes_the_inline_code_style_off_a_code_block_s_runs_alone(self):
        block_ = paragraph(
            "Quellcode",
            code_run("a"),
            code_run("b", '<w:rStyle w:val="VerbatimZeichen"/><w:b/>'),
            code_run("c", '<w:rStyle w:val="KeywordTok"/>'),
        )
        self.finish(
            output=self.output(block_),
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
        block_ = paragraph("Quellcode", code_run("a")).replace(
            "</w:pPr>", '<w:rPr><w:rStyle w:val="VerbatimZeichen"/></w:rPr></w:pPr>'
        )
        self.finish(output=self.output(block_))
        self.assertIn(
            canon(block_.replace(code_run("a"), "<w:r><w:t>a</w:t></w:r>")),
            self.body(),
        )

    def test_leaves_inline_code_its_style(self):
        inline_code = paragraph("BodyText", code_run("x"))
        self.finish(output=self.output(inline_code))
        self.assertIn(canon(inline_code), self.body())

    def test_takes_it_off_a_code_block_in_a_note(self):
        output = self.output("")
        output["word/footnotes.xml"] = (
            f"<w:footnotes {NAMESPACES}>{paragraph('Quellcode', code_run('a'))}"
            "</w:footnotes>"
        )
        self.finish(output=output)
        self.assertIn(
            canon(paragraph("Quellcode", "<w:r><w:t>a</w:t></w:r>")),
            self.read("word/footnotes.xml").decode(),
        )

    def test_leaves_a_code_block_alone_where_a_style_is_missing(self):
        block_ = paragraph("Quellcode", code_run("a"))
        self.finish(output=self.output(block_, {**CODE_STYLES, "VerbatimChar": ""}))
        self.assertIn(canon(block_), self.body())


def token_style(style_id, name=None, base="VerbatimChar", more=""):
    """A style for highlighting code as pandoc 3.1.11 writes one."""
    return (
        f'<w:style w:type="character" w:customStyle="1" w:styleId="{style_id}">'
        f'<w:name w:val="{name or style_id}" /><w:basedOn w:val="{base}" />{more}'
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
    def style_ids(self):
        styles = xml.dom.minidom.parseString(self.read("word/styles.xml"))
        return [
            s.getAttributeNS(finish.W, "styleId")
            for s in styles.getElementsByTagNameNS(finish.W, "style")
        ]

    def output(self, body="", **styles):
        return output_parts(
            body=titled(body), styles=styles_xml(**{**TOKEN_STYLES, **styles})
        )

    def test_leaves_out_each_one_nothing_names_without_flags(self):
        self.finish(
            output=self.output(),
            number_headings=False,
            new_page_chapters=False,
            header_title=False,
        )
        self.assertEqual(self.style_ids(), [*STYLES, "VerbatimChar"])

    def test_keeps_one_the_template_defines(self):
        template = template_parts()
        template["word/styles.xml"] = (
            f"<w:styles {NAMESPACES}>{token_style('AlertTok')}</w:styles>"
        )
        self.finish(template=template, output=self.output())
        self.assertEqual(self.style_ids(), [*STYLES, "VerbatimChar", "AlertTok"])

    def test_keeps_one_a_run_names(self):
        self.finish(output=self.output(paragraph("BodyText", token_run())))
        self.assertEqual(self.style_ids(), [*STYLES, "VerbatimChar", "AlertTok"])

    def test_keeps_one_another_style_names(self):
        mine = (
            '<w:style w:type="character" w:styleId="Mine">'
            '<w:name w:val="Mine"/><w:link w:val="AlertTok"/></w:style>'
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
        body = paragraph("BodyText", token_run("KeywordTok"))
        self.finish(output=self.output(body, KeywordTok=keyword))
        self.assertEqual(
            self.style_ids(), [*STYLES, "VerbatimChar", "KeywordTok", "AlertTok"]
        )

    def test_keeps_one_not_as_pandoc_writes_it(self):
        alert = token_style("AlertTok", base="DefaultParagraphFont")
        self.finish(output=self.output(AlertTok=alert))
        self.assertEqual(self.style_ids(), [*STYLES, "VerbatimChar", "AlertTok"])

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


def level(ilvl, kind, shown, left=None, hanging=None):
    sides = "".join(
        f' w:{side}="{value}"'
        for side, value in (("left", left), ("hanging", hanging))
        if value is not None
    )
    ind = f"<w:pPr><w:ind{sides}/></w:pPr>" if sides else ""
    return (
        f'<w:lvl w:ilvl="{ilvl}"><w:start w:val="1"/><w:numFmt w:val="{kind}"/>'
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


# The template's list styles, the bullets' first level in the list's own default.
LIST_STYLES = {
    "ListBullet": list_style("ListBullet", "2"),
    "ListBullet2": list_style("ListBullet2", "2", 1),
    "ListNumber": list_style("ListNumber", "3"),
}
NUMBER_2 = list_style("ListNumber2", "3", 1)
# The template's lists, the heading list among them, then pandoc's: its blank bullets
# for an item's later paragraphs, its bullets, its numbers closed by a full stop, and by
# a parenthesis.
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


def list_output(*items, nums=(), styles=LIST_STYLES, template=TEMPLATE_LISTS):
    """pandoc's output holding `items`, its lists the template's and pandoc's.

    Its w:nums are the template's, 2 for bullets, 3 for numbers and 7 for headings,
    pandoc's 1000, for the later paragraphs of an item, then `nums`.
    """
    numbering = (
        f"<w:numbering {NAMESPACES}>{''.join(template)}{''.join(PANDOC_LISTS)}"
        + num("2", "1")
        + num("3", "2")
        + num("7", "7")
        + num("1000", "990")
        + "".join(nums)
        + "</w:numbering>"
    )
    return output_parts(
        body=titled("".join(items)), styles=styles_xml(**styles), numbering=numbering
    )


class TestListStyles(Case):
    def finish_lists(self, *items, output=None, **kw):
        self.finish(
            output=output or list_output(*items, **kw),
            number_headings=False,
            new_page_chapters=False,
            header_title=False,
            list_styles=True,
        )

    def refuses_lists(self, message, *items, **kw):
        self.refuses(message, output=list_output(*items, **kw), list_styles=True)

    def items(self, name="word/document.xml"):
        """Each item's style, numbering as (ilvl, numId), indent and text."""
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
            styles={**LIST_STYLES, "ListNumber2": NUMBER_2},
        )
        self.assertEqual(
            self.items(),
            [
                ("ListNumber", ("0", "1004"), None, "item 1"),
                ("ListNumber2", ("1", "1004"), None, "item 1.1"),
                ("ListNumber", ("0", "1004"), None, "item 2"),
                ("ListNumber2", ("1", "1004"), None, "item 2.1"),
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
            styles={**LIST_STYLES, "ListNumber2": NUMBER_2},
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

    def test_finishes_lists_in_a_note_each_from_its_start(self):
        nums = (num("1001", "99411", 1), num("1002", "99411", 1))
        output = list_output(numbered("1001", 0, "item 1"), nums=nums)
        output["word/footnotes.xml"] = (
            f"<w:footnotes {NAMESPACES}>{numbered('1002', 0, 'item n')}</w:footnotes>"
        )
        self.finish_lists(output=output)
        self.assertEqual(
            self.items("word/footnotes.xml"),
            [("ListNumber", ("0", "1004"), None, "item n")],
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

    def test_without_the_flag_leaves_lists_alone(self):
        self.finish(
            output=list_output(
                numbered("1001", 0, "item a"), nums=(num("1001", "991"),)
            )
        )
        self.assertIn(canon(numbered("1001", 0, "item a")), self.body())

    def test_refuses_what_the_template_s_lists_cannot_show(self):
        nums = (
            num("1001", "991"),
            num("1002", "99411", 1),
            num("1003", "99421", 1),
            num("1004", "99411", 3),
            num("1005", "99411", 1),
            num("1006", "99411", 1),
        )
        for items, message in (
            (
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
            (
                [numbered("1003", 0, "one")],
                (
                    "the list item 'one' is numbered decimal as '%1)', which the "
                    "template's lists cannot show"
                ),
            ),
            (
                [numbered("1002", 0, "outer"), numbered("1004", 1, "inner")],
                (
                    "the list item 'inner' is in a nested numbered list starting at 3, "
                    "where the template's second level starts each at 1"
                ),
            ),
            (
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
            (
                [numbered("1000", 0, "later", style=None)],
                "the paragraph 'later' continues no list item",
            ),
        ):
            with self.subTest(message):
                self.refuses_lists(
                    f"docx-finish: word/document.xml: {message}", *items, nums=nums
                )

    def test_refuses_a_template_lacking_what_the_step_needs(self):
        for styles, template, message in (
            ({"ListBullet2": ""}, TEMPLATE_LISTS, "template has no ListBullet2 style"),
            (
                {"ListNumber": paragraph_style("ListNumber", "List Number")},
                TEMPLATE_LISTS,
                "template's ListNumber style is in no list",
            ),
            (
                {"ListNumber": list_style("ListNumber", "3", 1)},
                TEMPLATE_LISTS,
                "template's ListNumber style numbers at level 1, not 0",
            ),
            (
                {"ListBullet2": list_style("ListBullet2", "2", 4)},
                TEMPLATE_LISTS,
                (
                    "template's ListBullet2 style names list 2 level 4, which its "
                    "numbering lacks"
                ),
            ),
            (
                {},
                (TEMPLATE_LISTS[0], abstract("2", level(0, "decimal", "%1.", 360))),
                "template's ListNumber list has no second level for nested lists",
            ),
        ):
            with self.subTest(message):
                self.refuses_lists(
                    message, styles={**LIST_STYLES, **styles}, template=template
                )

    def test_refuses_a_later_paragraph_its_template_level_sets_no_indent_for(self):
        self.refuses_lists(
            "template's bullet list's level 0 sets no indent for an item's later "
            "paragraphs",
            numbered("1001", 0, "item a"),
            numbered("1000", 0, "item a, again", style=None),
            nums=(num("1001", "991"),),
            template=(
                abstract("1", level(0, "bullet", "•"), level(1, "bullet", "·")),
                *TEMPLATE_LISTS[1:],
            ),
        )

    def test_refuses_numbers_in_bullets_their_template_level_sets_no_indent_for(self):
        self.refuses_lists(
            "template's bullet list's level 1 sets no left and hanging indent for a "
            "numbered list nested in a bulleted one",
            numbered("1001", 0, "item a"),
            numbered("1002", 1, "item a.1"),
            nums=(num("1001", "991"), num("1002", "99411", 1)),
            template=(
                abstract(
                    "1",
                    level(0, "bullet", "•", 340, hanging=227),
                    level(1, "bullet", "·", 680),
                ),
                *TEMPLATE_LISTS[1:],
            ),
        )


class TestCommandLine(Case):
    def required(self):
        return [
            *("--input", self.out, "--template", self.template),
            *("--title", "Ttl", "--lang", "en-GB"),
        ]

    def test_puts_each_argument_in_its_own_place(self):
        write(self.template, template_parts())
        write(
            self.out,
            list_output(H1, numbered("1001", 0, "item a"), nums=(num("1001", "991"),)),
        )
        command_line.run_main(
            finish.main,
            *("--input", self.out, "--template", self.template),
            *("--category", "Kicker Words", "--title", "Title Words"),
            *("--subtitle", "Subtitle Words", "--lang", "en-GB"),
            *("--version", "9.8", "--version-label", "Version"),
            *("--date-format", "d MMMM y"),
            *("--date", "2027-12-31", "--author", "N W", "--header-title"),
            *("--new-page-chapters", "--number-headings", "--list-styles"),
        )
        body = self.body()
        self.assertIn(filled("Label", "category", "Kicker Words"), body)
        self.assertIn(filled("Title", "title", "Title Words"), body)
        self.assertIn(filled("Subtitle", "subject", "Subtitle Words"), body)
        self.assertIn(meta("Version 9.8 · 31 December 2027"), body)
        self.assertIn('<w:pStyle w:val="Heading1NewPage"/>', body)
        self.assertIn('<w:pStyle w:val="ListBullet"/>', body)
        self.assertIn("numPr", self.style("Heading1NewPage"))
        self.assertIn(
            field('DOCPROPERTY "Title"', shown("Title Words")),
            self.read("word/header1.xml").decode(),
        )
        self.assertIn(b"<dc:creator>N W</dc:creator>", self.read("docProps/core.xml"))

    def test_refuses_a_blank_title_or_author(self):
        for arguments, what in (
            (
                ["--input", "x", "--template", "y", "--title", " ", "--lang", "en"],
                "title",
            ),
            ([*self.required(), "--author", " "], "author"),
        ):
            output = command_line.usage_error(
                self, finish.main, "docx-finish", *arguments
            )
            self.assertIn(f"the {what} is blank", output)

    def test_refuses_a_malformed_date(self):
        output = command_line.usage_error(
            self, finish.main, "docx-finish", *self.required(), "--date", "20260904"
        )
        self.assertIn("'20260904' is not a YYYY-MM-DD date", output)


class TestRefusals(Case):
    def test_a_document_whose_defaults_name_another_language(self):
        message = (
            "the template's document defaults hold no w:lang with w:val, so the "
            "document is not in "
        )
        for styles, lang in (
            (styles_xml().replace(DEFAULTS, ""), "en-GB"),
            (styles_xml(), "cs-CZ"),
            (styles_xml().replace('w:val="en-GB"', 'w:bidi="en-GB"'), "en-GB"),
        ):
            with self.subTest(styles=styles[:200], lang=lang):
                self.refuses(
                    message + lang, output=output_parts(styles=styles), lang=lang
                )

    def test_a_template_without_one_cover_page(self):
        one = cover_part("".join(PARAS.values()))
        other = cover_part("".join(PARAS.values()), gallery="custom1")
        self.refuses("0 cover pages", template=template_parts(parts=[other]))
        self.refuses("2 cover pages", template=template_parts(parts=[one, one]))

    def test_a_cover_without_a_title_control(self):
        self.refuses(
            "no content control bound to the title",
            template=template_parts(
                title='<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr></w:p>'
            ),
        )

    def test_a_cover_not_ending_on_its_section_break(self):
        self.refuses(
            "does not end on a paragraph holding its section break",
            template=template_parts(sect=SECT_P + "<w:p/>"),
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
        shared = (
            '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr>'
            f"{inline('category', 'x')}<w:r><w:t> – </w:t></w:r>"
            f"{inline('title', 'y')}</w:p>"
        )
        self.refuses(
            "template's cover title would go with its empty category",
            template=template_parts(kicker="", title=shared),
            category="",
        )

    def test_an_empty_control_in_the_paragraph_a_filled_one_holds(self):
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
        self.refuses(
            "template's cover holds a w:footnoteReference, which docx-finish cannot "
            "carry into the document",
            template=template_parts(
                rule='<w:p><w:r><w:footnoteReference w:id="1"/></w:r></w:p>'
            ),
        )

    def test_two_meta_paragraphs(self):
        self.refuses(
            "2 Meta paragraphs, not at most 1",
            template=template_parts(meta=PARAS["meta"] * 2),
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
        self.refuses(
            "a relationship docx-finish cannot carry into the document",
            template=template_parts(
                rule=LOGO_P.replace('r:embed="rId1"', 'r:link="rId1"')
            ),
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

    def test_a_template_declaring_no_content_type_for_an_image(self):
        parts = template_parts()
        parts["[Content_Types].xml"] = f'<Types xmlns="{TYPES}"></Types>'
        self.refuses("no content type for word/media/image1.png", template=parts)

    def test_an_image_named_with_control_characters_is_shown_escaped(self):
        parts = template_parts()
        parts["[Content_Types].xml"] = f'<Types xmlns="{TYPES}"></Types>'
        parts[GLOSSARY_RELS] = parts[GLOSSARY_RELS].replace(
            "../media/image1.png", "../media/&#13;\x9b\u202e.png"
        )
        self.refuses(
            "no content type for word/media/\\r\\x9b\\u202e.png", template=parts
        )

    def test_output_with_no_toc_to_anchor_on(self):
        self.refuses(
            "has no table of contents, so no title block to replace",
            output=output_parts(body=SECT_BODY),
        )

    def test_a_package_holding_a_part_twice(self):
        with zipfile.ZipFile(self.template, "w") as z:
            z.writestr("word/styles.xml", "<w:styles/>")
            with warnings.catch_warnings(action="ignore"):
                z.writestr("word/styles.xml", "<w:styles/>")
        with self.assertRaises(SystemExit) as raised:
            finish.Package(self.template)
        self.assertEqual(
            str(raised.exception),
            f"docx-finish: {self.template} holds word/styles.xml twice",
        )

    def test_a_part_named_with_control_characters_is_shown_escaped(self):
        name = "word/\x1b]52;c;eA==\x07\x9b\u202e.xml"
        with zipfile.ZipFile(self.template, "w") as z:
            z.writestr(name, "<w:styles/>")
            with warnings.catch_warnings(action="ignore"):
                z.writestr(name, "<w:styles/>")
        with self.assertRaises(SystemExit) as raised:
            finish.Package(self.template)
        self.assertEqual(
            str(raised.exception),
            f"docx-finish: {self.template} holds "
            "word/\\x1b]52;c;eA==\\x07\\x9b\\u202e.xml twice",
        )

    def test_a_failed_write_leaves_the_input_and_nothing_beside_it(self):
        with (
            unittest.mock.patch.object(finish.os, "replace", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.finish()
        self.assertEqual(
            sorted(p.name for p in self.root.iterdir()), ["out.docx", "template.dotx"]
        )
        self.assertIn(b"<w:t>T</w:t>", self.read("word/document.xml"))

    def test_leaves_alone_a_temporary_copy_it_did_not_make(self):
        tmp = self.root / "out.docx.tmp"
        tmp.mkdir()
        with self.assertRaises(IsADirectoryError):
            self.finish()
        self.assertTrue(tmp.is_dir())
