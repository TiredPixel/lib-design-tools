"""tools/dotx.py and bin/build-dotx, on a template and design system built per test."""

import io
import os
import pathlib
import struct
import subprocess
import tarfile
import xml.etree.ElementTree as ET
import zipfile

import command_line
import consumer
import design_ttf
import dotx
import temp_tree
import yaml
from child import WAIT_S
from ttf_fixture import font, name_table

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
PARTS = {
    "-Content_Types-.xml": (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'
    ),
    "_rels__.rels": (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
        'relationships"/>'
    ),
    "docProps__core.xml": (
        '<cp:coreProperties xmlns:cp="urn:cp" xmlns:dcterms="http://purl.org/dc/terms/">'
        "<dcterms:modified>2026-01-02T00:00:00Z</dcterms:modified>"
        "</cp:coreProperties>"
    ),
    "docProps__custom.xml": (
        '<Properties xmlns="urn:p" xmlns:vt="urn:vt"><property pid="2" '
        'name="TemplateVersion"><vt:lpwstr>1.2</vt:lpwstr></property>'
        "</Properties>"
    ),
    "word__document.xml": (
        f"<w:document {W}><w:body><w:p><w:r><w:rPr>"
        '<w:color w:val="{--ink}"/><w:shd w:fill="{--veil}"/>'
        "</w:rPr></w:r></w:p></w:body></w:document>"
    ),
    "word__fontTable.xml": f"<w:fonts {W}/>",
    "word__glossary__document.xml": (
        f"<w:glossaryDocument {W}><w:docParts/></w:glossaryDocument>"
    ),
    "word__numbering.xml": f"<w:numbering {W}/>",
    "word__styles.xml": (
        f"<w:styles {W}><w:docDefaults><w:rPrDefault><w:rPr>"
        '<w:sz w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:styleId="Title"><w:rPr>'
        '<w:spacing w:val="{--wide}"/><w:sz w:val="40"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Subtitle"><w:basedOn w:val="Title"/>'
        '<w:rPr><w:color w:val="{--alias}"/><w:spacing w:val="{--wide}"/></w:rPr>'
        "</w:style></w:styles>"
    ),
}
TOKENS = """
:root {
  --ink: #112233;
  --veil: #11223380;
  --alias: var(--ink);
  --wide: 0.05em;
}
"""
LOGO = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 2">'
    '<rect width="8" height="2" fill="#112233"/></svg>\n'
)


SECTION = '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>'


def field(instruction, result="", separated=True):
    """A complex field running INSTRUCTION, storing RESULT where SEPARATED."""
    separator = '<w:r><w:fldChar w:fldCharType="separate"/></w:r>' if separated else ""
    return (
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f"<w:r><w:instrText>{instruction}</w:instrText></w:r>{separator}{result}"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    )


def lists(*ids):
    """numbering.xml's abstractNum and num elements for list IDS."""
    return "".join(f'<w:abstractNum w:abstractNumId="{i}"/>' for i in ids) + "".join(
        f'<w:num w:numId="{i}"><w:abstractNumId w:val="{i}"/></w:num>' for i in ids
    )


class Template(temp_tree.TempTreeTestCase):
    def setUp(self):
        super().setUp()
        for name, text in PARTS.items():
            self.write(f"src/{name}", text)
        self.write("design/tokens.css", TOKENS)

    def build(self, layers=("src",), **keys):
        """The template built from LAYERS and design/tokens.css, KEYS added."""
        source = {
            "design-system": str(self.root / "design"),
            "tokens": ["tokens.css"],
            "source": [str(self.root / layer) for layer in layers],
            **keys,
        }
        path = self.write("House.dotx.yml", yaml.safe_dump(source))
        return dotx.build(dotx.settings(path))

    def built(self, layers=("src",), **keys):
        return zipfile.ZipFile(io.BytesIO(self.build(layers, **keys)))

    def nest_source(self):
        """Move the parts to src/word/, beside another kind's src/other/."""
        (self.root / "src").rename(self.root / "word")
        (self.root / "src").mkdir()
        (self.root / "word").rename(self.root / "src" / "word")
        self.write("src/other/notes.txt", "not a part\n")

    def part(self, archive, path):
        return archive.read(path).decode()

    def name_colour(self, token):
        """word/document.xml naming TOKEN as its one colour."""
        self.write(
            "src/word__document.xml",
            f'<w:document {W}><w:color w:val="{{{token}}}"/></w:document>',
        )

    def styles(self, *styles):
        """styles.xml holding STYLES and no document defaults."""
        self.write(
            "src/word__styles.xml", f"<w:styles {W}>{''.join(styles)}</w:styles>"
        )

    def assertRefused(self, message, layers=("src",), **keys):
        with self.assertRaises(dotx.BuildError) as refusal:
            self.build(layers, **keys)
        self.assertIn(message, str(refusal.exception))

    def languages(self):
        """Parts naming en-GB as Word writes them, and a style's own en-US."""
        self.write(
            "src/word__styles.xml",
            PARTS["word__styles.xml"]
            .replace(
                '<w:sz w:val="22"/>',
                '<w:sz w:val="22"/><w:lang w:val="en-GB" w:eastAsia="en-GB" '
                'w:bidi="ar-SA"/>',
            )
            .replace('<w:sz w:val="40"/>', '<w:sz w:val="40"/><w:lang w:val="en-US"/>'),
        )
        settings = (
            f'<w:settings {W}><w:themeFontLang w:val="en-GB" w:eastAsia="ja-JP" '
            'w:bidi="ar-SA"/></w:settings>'
        )
        self.write("src/word__settings.xml", settings)
        self.write("src/word__glossary__settings.xml", settings)
        self.write(
            "src/docProps__core.xml",
            PARTS["docProps__core.xml"]
            .replace(
                "<dcterms:modified>",
                "<dc:language>en-GB</dc:language><dcterms:modified>",
            )
            .replace(
                'xmlns:cp="urn:cp"',
                'xmlns:cp="urn:cp" xmlns:dc="http://purl.org/dc/elements/1.1/"',
            ),
        )

    def titled(self, element="<dc:title></dc:title>"):
        """docProps/core.xml holding ELEMENT, by default an empty dc:title."""
        self.write(
            "src/docProps__core.xml",
            PARTS["docProps__core.xml"]
            .replace("<dcterms:modified>", f"{element}<dcterms:modified>")
            .replace(
                'xmlns:cp="urn:cp"',
                'xmlns:cp="urn:cp" xmlns:dc="http://purl.org/dc/elements/1.1/"',
            ),
        )


class BuildTest(Template):
    def test_resolves_colour_and_spacing_tokens(self):
        archive = self.built()
        document = self.part(archive, "word/document.xml")
        self.assertIn('w:val="112233"', document)
        self.assertIn(
            f'w:fill="{dotx.design_colour.flatten("#11223380", "#FFFFFF")[1:]}"',
            document,
        )
        styles = self.part(archive, "word/styles.xml")
        # 0.05em of a 20 pt size, in twips; Subtitle takes its size from Title.
        self.assertEqual(styles.count('<w:spacing w:val="20"/>'), 2)
        self.assertIn('<w:color w:val="112233"/>', styles)

    def test_a_later_token_file_wins(self):
        self.write("design/more.css", ":root { --ink: #445566; }\n")
        archive = self.built(tokens=["tokens.css", "more.css"])
        self.assertIn('w:val="445566"', self.part(archive, "word/document.xml"))

    def colour_of(self, css, token="--t"):
        """The RRGGBB the built template writes for TOKEN, under the CSS given."""
        self.write("design/tokens.css", css)
        self.name_colour(token)
        self.write("src/word__styles.xml", f"<w:styles {W}/>")
        document = self.part(self.built(), "word/document.xml")
        return document.split('w:val="')[1].split('"')[0]

    def test_a_selector_list_holding_root(self):
        self.assertEqual(self.colour_of(".a, :root { --t: #445566 }"), "445566")

    def test_a_byte_order_mark_or_a_stray_semicolon(self):
        for css in (
            "\ufeff:root { --t: #445566 }",
            ":root { --a: #000000 };\n:root { --t: #445566 }",
        ):
            with self.subTest(css=css):
                self.assertEqual(self.colour_of(css), "445566")

    def test_a_conditional_or_compound_root_leaves_base_tokens(self):
        for other in (
            "@media print { :root { --t: #000000 } }",
            ".dark:root { --t: #000000 }",
            "*|:root { --t: #000000 }",
            ":root { .nested { --t: #000000 } }",
        ):
            with self.subTest(other=other):
                self.assertEqual(
                    self.colour_of(f":root {{ --t: #445566 }}\n{other}"), "445566"
                )

    def test_a_root_rule_in_a_cascade_layer(self):
        for css in (
            "@layer a, b;\n@layer a { :root { --t: #445566 } }",
            ":root { @layer a { --t: #445566 } }",
        ):
            with self.subTest(css=css):
                self.assertEqual(self.colour_of(css), "445566")

    def test_a_token_whose_winner_needs_the_cascade_order(self):
        for first, second in (
            ("@layer a { :root { --t: #000000 } }\n:root { --t: #445566 }", ""),
            (":root { --t: #000000; --t: #445566 !important }", ""),
            (":root { --t: #000000 !important }", ":root { --t: #445566 }"),
        ):
            with self.subTest(first=first):
                self.write("design/tokens.css", first)
                self.write("design/more.css", second)
                self.name_colour("--t")
                self.assertRefused(
                    "--t is declared more than once with @layer",
                    tokens=["tokens.css", "more.css"],
                )

    def test_var_with_a_fallback(self):
        for value, expected in (
            ("var(--gone, #445566)", "445566"),
            ("var(--set, #000000)", "112233"),
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    self.colour_of(f":root {{ --set: #112233; --t: {value} }}"),
                    expected,
                )

    def test_a_colour_mix_in_another_form(self):
        half = dotx.design_colour.composite("#112233", 50, "#FFFFFF")[1:]
        quarter = dotx.design_colour.composite("#112233", 25, "#FFFFFF")[1:]
        for value, expected in (
            ("color-mix(var(--ink) 50%, transparent)", half),
            ("color-mix(in srgb, 25% var(--ink), transparent)", quarter),
            ("color-mix(in srgb, var(--ink), transparent 75%)", quarter),
            ("color-mix(in srgb, var(--ink) 80%, transparent 80%)", half),
            ("color-mix(in srgb, #000000 25%, #ffffff 25%)", "BFBFBF"),
            ("color-mix(in oklch longer hue, var(--ink), var(--clear))", half),
        ):
            with self.subTest(value=value):
                tokens = f"--ink: #112233; --clear: transparent; --t: {value}"
                self.assertEqual(self.colour_of(f":root {{ {tokens} }}"), expected)

    def test_a_token_name_with_upper_case_or_an_underscore(self):
        self.write(
            "design/tokens.css",
            ":root { --Ink_1: #445566; --Alias_A: var(--Ink_1); --ink_1: #000000;"
            " --Wide_1: 0.05em }",
        )
        self.name_colour("--Alias_A")
        self.styles(
            '<w:style w:type="paragraph" w:styleId="S"><w:rPr>'
            '<w:spacing w:val="{--Wide_1}"/><w:sz w:val="40"/></w:rPr></w:style>'
        )
        archive = self.built()
        self.assertIn('w:val="445566"', self.part(archive, "word/document.xml"))
        self.assertIn('<w:spacing w:val="20"/>', self.part(archive, "word/styles.xml"))

    def test_a_style_without_a_size_but_no_tracking_builds(self):
        self.styles(
            '<w:style w:type="paragraph" w:styleId="Normal"><w:rPr>'
            '<w:color w:val="{--ink}"/></w:rPr></w:style>'
        )
        self.assertIn('w:val="112233"', self.part(self.built(), "word/styles.xml"))

    def test_a_spacing_token_through_var(self):
        self.write(
            "design/tokens.css",
            ":root { --base: 0.05em; --wide: var(--gone, var(--base)); --ink: #112233;"
            " --veil: #11223380; --alias: var(--ink) }",
        )
        styles = self.part(self.built(), "word/styles.xml")
        self.assertEqual(styles.count('<w:spacing w:val="20"/>'), 2)

    def test_a_spacing_tag_in_another_layout(self):
        for written, expected in (
            ("<w:spacing  w:val = '{--wide}'/>", "<w:spacing  w:val = '20'/>"),
            (
                '<w:spacing w:val="{--wide}" ></w:spacing>',
                '<w:spacing w:val="20" ></w:spacing>',
            ),
        ):
            with self.subTest(written=written):
                self.styles(
                    '<w:style w:type="paragraph" w:styleId="S"><w:rPr>'
                    f'{written}<w:sz w:val="40"/></w:rPr></w:style>'
                )
                self.assertIn(expected, self.part(self.built(), "word/styles.xml"))

    def test_a_token_nested_past_the_recursion_limit_the_template_does_not_name(self):
        depth = 5000
        self.write(
            "design/tokens.css",
            TOKENS.replace(
                "}", f"--deep: {'var(--gone, ' * depth}#000000{')' * depth};\n}}"
            ),
        )
        self.assertIn('w:val="112233"', self.part(self.built(), "word/document.xml"))

    def test_a_mix_naming_a_token_twice_along_a_chain(self):
        links = 200
        chain = "".join(
            f"--m{i}: color-mix(in srgb, var(--m{i + 1}), var(--m{i + 1}));\n"
            for i in range(links)
        )
        self.write(
            "design/tokens.css", f":root {{ {chain} --m{links}: #445566; --wide: 0 }}"
        )
        self.styles()
        self.name_colour("--m0")
        self.assertIn('w:val="445566"', self.part(self.built(), "word/document.xml"))

    def test_a_view_box_in_another_form(self):
        self.write("design/logo.svg", LOGO.replace("0 0 8 2", "+0,-0 8e0 , .2e1"))
        png = self.built(logo="logo.svg").read(dotx.LOGO_PNG)
        self.assertEqual(png[16:24], (1600).to_bytes(4) + (400).to_bytes(4))

    def test_dates_every_entry_at_the_modified_date(self):
        core = PARTS["docProps__core.xml"].replace("2026-01-02", "2026-01-03")
        self.write("src/docProps__core.xml", core)
        for info in self.built().infolist():
            with self.subTest(path=info.filename):
                self.assertEqual(info.date_time, (2026, 1, 3, 0, 0, 0))

    def test_generates_the_glossary_twins(self):
        archive = self.built()
        for twin in dotx.GLOSSARY_TWINS:
            with self.subTest(twin=twin):
                self.assertEqual(
                    archive.read(f"word/glossary/{twin}"), archive.read(f"word/{twin}")
                )

    def test_needs_no_numbering_or_font_table_without_a_glossary_document(self):
        for name in ("glossary__document", "numbering", "fontTable"):
            (self.root / "src" / f"word__{name}.xml").unlink()
        names = self.built().namelist()
        self.assertEqual([n for n in names if n.startswith("word/glossary/")], [])

    def test_parts_in_package_order_and_stored(self):
        archive = self.built()
        names = archive.namelist()
        self.assertEqual(
            names[:4],
            [
                "[Content_Types].xml",
                "_rels/.rels",
                "docProps/core.xml",
                "docProps/custom.xml",
            ],
        )
        self.assertEqual(names[4:], sorted(names[4:]))
        for info in archive.infolist():
            with self.subTest(part=info.filename):
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED)

    def test_the_same_parts_give_the_same_bytes(self):
        self.assertEqual(self.build(), self.build())

    def test_builds_from_another_source(self):
        expected = self.build()
        self.nest_source()
        self.assertEqual(self.build(layers=("src/word",)), expected)

    def test_a_layer_replaces_parts_and_adds_styles_and_lists(self):
        self.write(
            "src/word__numbering.xml", f"<w:numbering {W}>{lists(1)}</w:numbering>"
        )
        self.write(
            "layer/word__numbering.xml", f"<w:numbering {W}>{lists(2, 3)}</w:numbering>"
        )
        self.write(
            "layer/word__styles.xml",
            f'<w:styles {W}><w:style w:type="paragraph" w:styleId="Clause">'
            '<w:basedOn w:val="Title"/><w:rPr><w:spacing w:val="{--wide}"/></w:rPr>'
            "</w:style></w:styles>",
        )
        self.write(
            "layer/word__document.xml",
            f'<w:document {W}><w:color w:val="{{--alias}}"/></w:document>',
        )
        archive = self.built(layers=("src", "layer"))
        self.assertEqual(
            self.part(archive, "word/document.xml"),
            f'<w:document {W}><w:color w:val="112233"/></w:document>',
        )
        styles = ET.fromstring(archive.read("word/styles.xml"))
        self.assertEqual(
            [s.get(f"{dotx.W}styleId") for s in styles.iter(f"{dotx.W}style")],
            ["Title", "Subtitle", "Clause"],
        )
        spacing = styles.find(
            f"*[@{dotx.W}styleId='Clause']/{dotx.W}rPr/{dotx.W}spacing"
        )
        # 0.05em of Title's 20pt, in twips.
        self.assertEqual(spacing.get(f"{dotx.W}val"), "20")
        self.assertEqual(
            self.part(archive, "word/numbering.xml"),
            f"<w:numbering {W}>{lists(1, 2, 3)}</w:numbering>",
        )

    def test_a_layer_adds_lists_to_a_base_without_any(self):
        self.write(
            "layer/word__numbering.xml", f"<w:numbering {W}>{lists(1)}</w:numbering>"
        )
        archive = self.built(layers=("src", "layer"))
        self.assertEqual(
            self.part(archive, "word/numbering.xml"),
            f"<w:numbering {W}>{lists(1)}</w:numbering>",
        )

    def body(self, path, content):
        """word/document.xml at PATH, its body holding CONTENT."""
        self.write(
            path,
            f'<?xml version="1.0"?>\n<w:document {W}><w:body>{content}</w:body>'
            "</w:document>\n",
        )

    def document(self, *layers):
        """The body content of word/document.xml built from LAYERS."""
        built = self.part(self.built(layers=layers), "word/document.xml")
        return built.split("<w:body>")[1].split("</w:body>")[0]

    def test_a_layer_without_a_section_adds_to_the_body_below(self):
        self.body("src/word__document.xml", f"<w:p>head</w:p>{SECTION}")
        self.body(
            "layer/word__document.xml", '<w:p><w:color w:val="{--alias}"/></w:p>\n'
        )
        self.assertEqual(
            self.document("src", "layer"),
            f'<w:p>head</w:p><w:p><w:color w:val="112233"/></w:p>\n{SECTION}',
        )

    def test_a_layer_takes_the_place_of_a_last_empty_paragraph(self):
        for empty in ("<w:p/>", "<w:p></w:p>", "<w:p />"):
            for after in (SECTION, ""):
                with self.subTest(empty=empty, after=after):
                    self.body("src/word__document.xml", f"<w:p>a</w:p>{empty}{after}")
                    self.body("layer/word__document.xml", "<w:p>b</w:p>")
                    self.assertEqual(
                        self.document("src", "layer"),
                        f"<w:p>a</w:p><w:p>b</w:p>{after}",
                    )

    def test_a_layer_takes_the_place_of_an_empty_paragraph_and_whitespace(self):
        for after in (SECTION, ""):
            with self.subTest(after=after):
                self.body("src/word__document.xml", f"<w:p>a</w:p><w:p/>\n\n{after}")
                self.body("layer/word__document.xml", "<w:p>b</w:p>")
                self.assertEqual(
                    self.document("src", "layer"), f"<w:p>a</w:p><w:p>b</w:p>{after}"
                )

    def test_a_layer_takes_the_place_of_a_body_holding_only_an_empty_paragraph(self):
        self.body("src/word__document.xml", f"<w:p/>{SECTION}")
        self.body("layer/word__document.xml", "<w:p>b</w:p>")
        self.assertEqual(self.document("src", "layer"), f"<w:p>b</w:p>{SECTION}")

    def test_a_layer_keeps_a_last_paragraph_holding_anything(self):
        for kept in (
            '<w:p><w:pPr><w:spacing w:after="0"/></w:pPr></w:p>',
            f"<w:p><w:pPr>{SECTION}</w:pPr></w:p>",
            "<w:p><w:r><w:t>a</w:t></w:r></w:p>",
            '<w:p w:rsidR="00A1"/>',
        ):
            with self.subTest(kept=kept):
                self.body("src/word__document.xml", f"{kept}{SECTION}")
                self.body("layer/word__document.xml", "<w:p>b</w:p>")
                self.assertEqual(
                    self.document("src", "layer"), f"{kept}<w:p>b</w:p>{SECTION}"
                )

    def test_a_layer_ending_on_a_paragraph_and_a_comment_takes_its_place(self):
        self.body("src/word__document.xml", f"<w:p/>{SECTION}")
        self.body("layer/word__document.xml", "<w:p>b</w:p><!-- c -->\n")
        self.assertEqual(
            self.document("src", "layer"), f"<w:p>b</w:p><!-- c -->\n{SECTION}"
        )

    def test_a_layer_ending_on_other_than_a_paragraph_goes_before_an_empty_one(self):
        for added in (
            "<w:p>b</w:p><w:tbl/>",
            "<w:p>b</w:p><w:sdt/>",
            '<w:p>b</w:p><w:bookmarkEnd w:id="0"/>',
            '<w:bookmarkStart w:id="0" w:name="b"/><w:bookmarkEnd w:id="0"/>',
        ):
            with self.subTest(added=added):
                self.body("src/word__document.xml", f"<w:p/>{SECTION}")
                self.body("layer/word__document.xml", added)
                self.assertEqual(
                    self.document("src", "layer"), f"{added}<w:p/>{SECTION}"
                )

    def test_a_layer_takes_the_place_of_the_empty_paragraph_a_layer_ends_on(self):
        self.body("src/word__document.xml", f"<w:p>a</w:p><w:p/>{SECTION}")
        self.body("one/word__document.xml", "<w:p>b</w:p><w:p/>")
        self.body("two/word__document.xml", "<w:p>c</w:p><w:p/>")
        self.assertEqual(
            self.document("src", "one", "two"),
            f"<w:p>a</w:p><w:p>b</w:p><w:p>c</w:p><w:p/>{SECTION}",
        )

    def test_a_body_split_into_layers_builds_the_same_bytes(self):
        self.body(
            "src/word__document.xml", f"\n<w:p>a</w:p>\n<w:p>b</w:p>\n{SECTION}\n"
        )
        whole = self.build()
        self.body("src/word__document.xml", f"\n<w:p>a</w:p>\n{SECTION}\n")
        self.body("layer/word__document.xml", "\n<w:p>b</w:p>\n")
        self.assertEqual(self.build(layers=("src", "layer")), whole)

    def test_layers_without_a_section_add_in_order(self):
        self.body("src/word__document.xml", f"<w:p>a</w:p>{SECTION}")
        self.body("one/word__document.xml", "<w:p>b</w:p>")
        self.body("two/word__document.xml", "<w:p>c</w:p>")
        self.assertEqual(
            self.document("src", "one", "two"),
            f"<w:p>a</w:p><w:p>b</w:p><w:p>c</w:p>{SECTION}",
        )

    def test_a_layer_with_a_section_replaces_the_body(self):
        self.body("src/word__document.xml", f"<w:p>a</w:p>{SECTION}")
        self.body("layer/word__document.xml", f"<w:p>b</w:p>{SECTION}")
        self.assertEqual(self.document("src", "layer"), f"<w:p>b</w:p>{SECTION}")

    def test_a_section_in_a_paragraph_is_content(self):
        self.body("src/word__document.xml", f"<w:p>a</w:p>{SECTION}")
        own = f"<w:p><w:pPr>{SECTION}</w:pPr></w:p>"
        self.body("layer/word__document.xml", own)
        self.assertEqual(self.document("src", "layer"), f"<w:p>a</w:p>{own}{SECTION}")

    def test_a_layer_adds_at_the_end_of_a_body_without_a_section(self):
        for below, expected in (
            ("<w:p>a</w:p>", "<w:p>a</w:p><w:p>b</w:p>"),
            ("", "<w:p>b</w:p>"),
        ):
            with self.subTest(below=below):
                self.write(
                    "src/word__document.xml",
                    f"<w:document {W}><w:body>{below}</w:body></w:document>"
                    if below
                    else f"<w:document {W}><w:body/></w:document>",
                )
                self.body("layer/word__document.xml", "<w:p>b</w:p>")
                self.assertEqual(self.document("src", "layer"), expected)

    def test_an_empty_layer_body_adds_nothing(self):
        self.body("src/word__document.xml", f"<w:p>a</w:p>{SECTION}")
        whole = self.build()
        self.write(
            "layer/word__document.xml", f"<w:document {W}><w:body/></w:document>"
        )
        self.assertEqual(self.build(layers=("src", "layer")), whole)

    def test_names_the_language_in_its_slot(self):
        self.languages()
        for tag, slot, names in (
            ("cs-CZ", "val", ('w:val="cs-CZ"', 'w:eastAsia="en-GB"', 'w:bidi="ar-SA"')),
            ("he-IL", "bidi", ('w:val="en-GB"', 'w:bidi="he-IL"')),
            ("zh-CN", "eastAsia", ('w:val="en-GB"', 'w:eastAsia="zh-CN"')),
        ):
            with self.subTest(tag=tag):
                archive = self.built(lang=tag)
                for path in ("word/styles.xml", "word/glossary/styles.xml"):
                    styles = self.part(archive, path)
                    for name in names:
                        self.assertIn(name, styles)
                    # Each style's own too, as pandoc sets a document's.
                    expected = tag if slot == "val" else "en-US"
                    self.assertIn(f'<w:lang w:val="{expected}"/>', styles)
                for path in ("word/settings.xml", "word/glossary/settings.xml"):
                    self.assertIn(f'w:{slot}="{tag}"', self.part(archive, path))
                self.assertIn(
                    f"<dc:language>{tag}</dc:language>",
                    self.part(archive, "docProps/core.xml"),
                )

    def test_adds_no_language_the_core_properties_lack(self):
        self.languages()
        self.write("src/docProps__core.xml", PARTS["docProps__core.xml"])
        archive = self.built(lang="cs-CZ")
        self.assertEqual(
            self.part(archive, "docProps/core.xml"), PARTS["docProps__core.xml"]
        )

    def test_names_the_language_a_variant_gives_its_base(self):
        self.languages()
        self.write("cs/word__document.xml", PARTS["word__document.xml"])
        base = self.built()
        variant = self.built(layers=("src", "cs"), lang="cs-CZ")
        self.assertIn('w:val="en-GB"', self.part(base, "word/styles.xml"))
        self.assertIn('w:val="cs-CZ"', self.part(variant, "word/styles.xml"))

    def test_sets_the_title_as_text(self):
        self.titled()
        for title, written in (
            ("Invoice", "Invoice"),
            ("Q&A <draft>", "Q&amp;A &lt;draft&gt;"),
            ("{--ink}", "{--ink}"),
        ):
            with self.subTest(title=title):
                self.assertIn(
                    f"<dc:title>{written}</dc:title>",
                    self.part(self.built(title=title), "docProps/core.xml"),
                )

    def test_replaces_the_title_the_core_properties_hold(self):
        self.titled("<dc:title>House</dc:title>")
        core = self.part(self.built(title="Invoice"), "docProps/core.xml")
        self.assertIn("<dc:title>Invoice</dc:title>", core)
        self.assertNotIn("House", core)

    def test_titles_a_variant_its_base_leaves_untitled(self):
        self.titled()
        self.write("cs/word__document.xml", PARTS["word__document.xml"])
        base = self.built()
        variant = self.built(layers=("src", "cs"), title="Faktura")
        self.assertIn("<dc:title></dc:title>", self.part(base, "docProps/core.xml"))
        self.assertIn(
            "<dc:title>Faktura</dc:title>", self.part(variant, "docProps/core.xml")
        )

    def test_fills_the_title_fields(self):
        self.titled()
        header = (
            f"<w:hdr {W}><w:p>"
            + field(' DOCPROPERTY "Title" ')
            + field(" docproperty title \\* MERGEFORMAT ", "<w:r><w:t>Old</w:t></w:r>")
            + field(' DOCPROPERTY "Title" ', "<w:r><w:t>Ol</w:t><w:t/></w:r>")
            + field(' DOCPROPERTY "Company" ', "<w:r><w:t>Example Ltd</w:t></w:r>")
            + field(" PAGE ", "<w:r><w:t>1</w:t></w:r>")
            + '<w:fldSimple w:instr=" DOCPROPERTY Title "/>'
            + '<w:fldSimple w:instr=" DOCPROPERTY Title "><w:r/></w:fldSimple>'
            + "</w:p></w:hdr>"
        )
        self.write("src/word__header1.xml", header)
        shown = '<w:t xml:space="preserve">Q&amp;A</w:t>'
        run = f"<w:r>{shown}</w:r>"
        self.assertEqual(
            self.part(self.built(title="Q&A"), "word/header1.xml"),
            f"<w:hdr {W}><w:p>"
            + field(' DOCPROPERTY "Title" ', run)
            + field(" docproperty title \\* MERGEFORMAT ", run)
            + field(' DOCPROPERTY "Title" ', f"<w:r>{shown}<w:t/></w:r>")
            + field(' DOCPROPERTY "Company" ', "<w:r><w:t>Example Ltd</w:t></w:r>")
            + field(" PAGE ", "<w:r><w:t>1</w:t></w:r>")
            + f'<w:fldSimple w:instr=" DOCPROPERTY Title ">{run}</w:fldSimple>'
            + f'<w:fldSimple w:instr=" DOCPROPERTY Title "><w:r/>{run}</w:fldSimple>'
            + "</w:p></w:hdr>",
        )
        self.assertEqual(
            self.part(self.built(), "word/header1.xml"), header, "no title, no change"
        )

    def test_keeps_a_title_field_already_showing_the_title(self):
        self.titled()
        header = (
            f"<w:hdr {W}><w:p>"
            + field("DOCPROPERTY Title", "<w:r><w:t>Inv</w:t><w:t>oice</w:t></w:r>")
            + "</w:p></w:hdr>"
        )
        self.write("src/word__header1.xml", header)
        self.assertEqual(
            self.part(self.built(title="Invoice"), "word/header1.xml"), header
        )

    def test_fills_a_title_field_as_its_switches_case_it(self):
        """Word's \\* switches, whatever their case, case the title a field stores."""
        self.titled()
        for switches, text in (
            ("\\* Upper", "THE ANNUAL REPORT"),
            ("\\* lower", "the annual report"),
            ("\\* Caps", "The Annual REPORT"),
            ("\\* FirstCap", "The annual REPORT"),
            ("\\* CAPS \\* MERGEFORMAT", "The Annual REPORT"),
            ("\\* CHARFORMAT", "the annual REPORT"),
        ):
            with self.subTest(switches=switches):
                instruction = f" DOCPROPERTY Title {switches} "
                old = field(instruction, "<w:r><w:t>Old</w:t></w:r>")
                header = f"<w:hdr {W}><w:p>{old}</w:p></w:hdr>"
                self.write("src/word__header1.xml", header)
                new = field(
                    instruction, f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'
                )
                built = self.built(title="the annual REPORT")
                self.assertEqual(
                    self.part(built, "word/header1.xml"),
                    f"<w:hdr {W}><w:p>{new}</w:p></w:hdr>",
                )

    def test_a_title_field_with_an_unsupported_switch(self):
        self.titled()
        title = field(" DOCPROPERTY Title \\* Roman ", "<w:r><w:t>Old</w:t></w:r>")
        self.write("src/word__header1.xml", f"<w:hdr {W}><w:p>{title}</w:p></w:hdr>")
        self.assertRefused(
            "word/header1.xml: DOCPROPERTY Title: unsupported switch \\* Roman",
            title="Invoice",
        )

    def test_a_title_field_with_no_stored_result(self):
        """One with no separator, or its separator in its end's run, refused."""
        self.titled()
        for fields in (
            field("DOCPROPERTY Title", separated=False),
            (
                '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
                "<w:r><w:instrText>DOCPROPERTY Title</w:instrText></w:r>"
                '<w:r><w:fldChar w:fldCharType="separate"/>'
                '<w:fldChar w:fldCharType="end"/></w:r>'
            ),
        ):
            with self.subTest(fields=fields):
                self.write(
                    "src/word__header1.xml", f"<w:hdr {W}><w:p>{fields}</w:p></w:hdr>"
                )
                self.assertRefused(
                    "word/header1.xml: a DOCPROPERTY Title field has no stored result "
                    "to fill, needing a separator in a run before its end's",
                    title="Invoice",
                )

    def test_a_property_field_inside_another_fields_result(self):
        """Refused whatever either names, the inner one's text being the outer's too."""
        self.titled()
        old = "<w:r><w:t>Old</w:t></w:r>"
        title = field("DOCPROPERTY Title", old)
        simple = f'<w:fldSimple w:instr=" DOCPROPERTY Title ">{old}</w:fldSimple>'
        for fields, inner, outer in (
            (field(" DOCPROPERTY  Title ", title), "Title", "DOCPROPERTY Title"),
            (
                field("DOCPROPERTY Company \\* MERGEFORMAT", title),
                "Title",
                "DOCPROPERTY Company \\* MERGEFORMAT",
            ),
            (field("IF 1 = 1 x", title), "Title", "IF 1 = 1 x"),
            (field("IF 1 = 1 x", simple), "Title", "IF 1 = 1 x"),
            (f'<w:fldSimple w:instr="PAGE">{title}</w:fldSimple>', "Title", "PAGE"),
            (
                field("DOCPROPERTY Title", field("DOCPROPERTY Company", old)),
                "Company",
                "DOCPROPERTY Title",
            ),
        ):
            with self.subTest(fields=fields):
                self.write(
                    "src/word__header1.xml", f"<w:hdr {W}><w:p>{fields}</w:p></w:hdr>"
                )
                self.assertRefused(
                    f"word/header1.xml: DOCPROPERTY {inner}: unsupported inside the "
                    f"stored result of {{ {outer} }}",
                    title="Invoice",
                )

    def test_fills_a_title_field_inside_another_fields_instruction(self):
        """Word takes its result as part of that instruction, not of the result."""
        self.titled()
        header = (
            f"<w:hdr {W}><w:p>"
            '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            '<w:r><w:instrText xml:space="preserve">IF "</w:instrText></w:r>'
            + field("DOCPROPERTY Title", "<w:r><w:t>Old</w:t></w:r>")
            + '<w:r><w:instrText xml:space="preserve">" = "" x y</w:instrText></w:r>'
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            "<w:r><w:t>y</w:t></w:r>"
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
            "</w:p></w:hdr>"
        )
        self.write("src/word__header1.xml", header)
        self.assertEqual(
            self.part(self.built(title="Invoice"), "word/header1.xml"),
            header.replace("<w:t>Old</w:t>", '<w:t xml:space="preserve">Invoice</w:t>'),
        )

    def test_an_exempt_literal_passes(self):
        self.write(
            "src/word__document.xml",
            f'<w:document {W}><w:color w:val="abcdef"/></w:document>',
        )
        self.built(literal=["word/document.xml=ABCDEF"])

    def test_embeds_the_logo_with_a_png_fallback(self):
        self.write("design/logo.svg", LOGO)
        archive = self.built(logo="logo.svg")
        self.assertEqual(archive.read(dotx.LOGO_SVG), LOGO.encode())
        png = archive.read(dotx.LOGO_PNG)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(png[16:24], (1600).to_bytes(4) + (400).to_bytes(4))


class RefusalTest(Template):
    def test_a_glossary_twin_in_src(self):
        self.write("src/word__glossary__styles.xml", PARTS["word__styles.xml"])
        self.assertRefused("word/glossary/styles.xml is built from word/styles.xml")

    def test_a_layer_declaring_a_namespace_the_base_does_not(self):
        self.write("layer/word__styles.xml", f'<styles {W} xmlns="{dotx.W[1:-1]}"/>')
        self.assertRefused(
            "word/styles.xml: a layer's root declares xmlns other than the root below",
            layers=("src", "layer"),
        )

    def test_a_layer_holding_more_than_it_may_add(self):
        for part, inner, held, adds in (
            (
                "word__styles.xml",
                '<w:docDefaults/><w:style w:styleId="A"/><w:latentStyles/>',
                "w:docDefaults, w:latentStyles",
                "w:style",
            ),
            (
                "word__numbering.xml",
                f'{lists(2)}<w:numIdMacAtCleanup w:val="2"/>',
                "w:numIdMacAtCleanup",
                "w:abstractNum, w:num",
            ),
        ):
            root = "w:styles" if part == "word__styles.xml" else "w:numbering"
            with self.subTest(part=part):
                self.write(f"layer/{part}", f"<{root} {W}>{inner}</{root}>")
                self.assertRefused(
                    f"{dotx.part_name(part)}: a layer's root holds {held}, where a "
                    f"layer adds only {adds}",
                    layers=("src", "layer"),
                )
                (self.root / "layer" / part).unlink()

    def test_a_layer_body_beside_more_than_it_may_add(self):
        self.write(
            "layer/word__document.xml",
            f"<w:document {W}><w:background/><w:body><w:p/></w:body></w:document>",
        )
        self.assertRefused(
            "word/document.xml: a layer's root holds w:background, where a layer adds "
            "only w:body",
            layers=("src", "layer"),
        )

    def test_a_layer_body_declaring_a_namespace_the_base_does_not(self):
        self.write(
            "layer/word__document.xml",
            f'<w:document {W} xmlns:x="urn:x"><w:body><w:p/></w:body></w:document>',
        )
        self.assertRefused(
            "word/document.xml: a layer's root declares xmlns:x other than the root "
            "below",
            layers=("src", "layer"),
        )

    def test_a_layer_root_holding_two_bodies(self):
        self.write(
            "layer/word__document.xml",
            f"<w:document {W}><w:body><w:p/></w:body><w:body><w:p/></w:body>"
            "</w:document>",
        )
        self.assertRefused(
            "word/document.xml: a layer's root holds w:body more than once",
            layers=("src", "layer"),
        )

    def test_a_layer_body_declaring_a_namespace(self):
        self.write(
            "layer/word__document.xml",
            f'<w:document {W}><w:body xmlns:x="urn:x"><w:p x:a="1"/></w:body>'
            "</w:document>",
        )
        self.assertRefused(
            "word/document.xml: a layer's w:body declares xmlns:x, which only its root "
            "may",
            layers=("src", "layer"),
        )

    def test_a_layer_body_over_a_part_without_one(self):
        self.name_colour("--ink")
        self.write(
            "layer/word__document.xml",
            f"<w:document {W}><w:body><w:p/></w:body></w:document>",
        )
        self.assertRefused(
            "word/document.xml: a layer adds to a body the part below lacks",
            layers=("src", "layer"),
        )

    def test_a_language_with_nowhere_to_go(self):
        self.languages()
        styles = PARTS["word__styles.xml"]
        for part, text, message in (
            (
                "word__styles.xml",
                styles,
                "word/styles.xml: the document defaults hold no w:lang with w:val",
            ),
            (
                "word__styles.xml",
                styles.replace('<w:sz w:val="22"/>', '<w:lang w:bidi="ar-SA"/>'),
                "word/styles.xml: the document defaults hold no w:lang with w:val",
            ),
            (
                "word__settings.xml",
                f"<w:settings {W}/>",
                "word/settings.xml: no w:themeFontLang",
            ),
            (
                "word__glossary__settings.xml",
                f'<w:settings {W}><w:themeFontLang w:eastAsia="ja-JP"/></w:settings>',
                "word/glossary/settings.xml: a w:themeFontLang has no w:val",
            ),
            (
                "docProps__core.xml",
                (self.root / "src" / "docProps__core.xml")
                .read_text(encoding="utf-8")
                .replace("<dc:language>en-GB</dc:language>", "<dc:language/>"),
                "docProps/core.xml: dc:language is empty",
            ),
        ):
            with self.subTest(message=message):
                kept = (self.root / "src" / part).read_text(encoding="utf-8")
                self.write(f"src/{part}", text)
                self.assertRefused(message, lang="cs-CZ")
                self.write(f"src/{part}", kept)

    def test_a_title_with_nowhere_to_go(self):
        self.assertRefused("docProps/core.xml: no dc:title", title="Invoice")
        self.titled("<dc:title/>")
        self.assertRefused(
            "docProps/core.xml: dc:title is self-closing, so has no content to replace",
            title="Invoice",
        )

    def test_a_colour_literal(self):
        self.write(
            "src/word__document.xml",
            f'<w:document {W}><w:color w:val="abcdef"/></w:document>',
        )
        message = "word/document.xml writes colour literals ['abcdef']; name tokens"
        self.assertRefused(message)
        self.assertRefused(message, literal=["word/styles.xml=ABCDEF"])

    def test_a_literal_nothing_writes(self):
        self.assertRefused(
            "unused literal word/theme/thme1.xml=838486",
            literal=["word/theme/thme1.xml=838486"],
        )

    def test_a_modified_date_not_at_midnight_utc(self):
        core = PARTS["docProps__core.xml"].replace("T00:00:00Z", "T00:00:01Z")
        self.write("src/docProps__core.xml", core)
        self.assertRefused(
            "docProps/core.xml: dcterms:modified is 2026-01-02T00:00:01Z, not "
            "DATET00:00:00Z"
        )

    def test_tracking_outside_a_styles_run_properties(self):
        tracked = '<w:spacing w:val="{--wide}"/>'
        for inner in (
            f'<w:pPr>{tracked}</w:pPr><w:rPr><w:sz w:val="40"/></w:rPr>',
            (
                '<w:rPr><w:sz w:val="40"/><w:rPrChange w:id="1" w:author="A">'
                f"<w:rPr>{tracked}</w:rPr></w:rPrChange></w:rPr>"
            ),
        ):
            with self.subTest(inner=inner):
                self.styles(
                    f'<w:style w:type="paragraph" w:styleId="Normal">{inner}</w:style>'
                )
                self.assertRefused(
                    "word/styles.xml: Normal: {--wide} is in a w:spacing outside the "
                    "w:rPr of a style or its w:tblStylePr"
                )

    def test_a_style_inheriting_tracking(self):
        def style(style_id, based="", inner=""):
            return (
                f'<w:style w:type="paragraph" w:styleId="{style_id}">'
                + (f'<w:basedOn w:val="{based}"/>' if based else "")
                + f"<w:rPr>{inner}</w:rPr></w:style>"
            )

        title = style("Title", inner='<w:spacing w:val="{--wide}"/><w:sz w:val="40"/>')
        # Taking Title's size, setting the same one, setting spacing of its own, or
        # based on no style at all, each builds.
        self.styles(
            title,
            style("Same", "Title"),
            style("Restated", "Title", '<w:sz w:val="40"/>'),
            style("Own", "Title", '<w:spacing w:val="3"/><w:sz w:val="30"/>'),
            style("Orphan", "Gone", '<w:sz w:val="30"/>'),
        )
        self.assertIn(
            '<w:spacing w:val="20"/>', self.part(self.built(), "word/styles.xml")
        )
        self.styles(title, style("Small", "Title", '<w:sz w:val="30"/>'))
        self.assertRefused(
            "word/styles.xml: Small: it takes {--wide} from Title, worked out for sz "
            "40, but has sz 30, so needs the token itself"
        )

    def test_a_token_that_is_missing_or_of_the_wrong_kind(self):
        for token, message in (
            ("--gone", "--gone is not a design-system token"),
            ("--wide", "--wide is '0.05em', which is not a colour Word can take"),
        ):
            with self.subTest(token=token):
                self.name_colour(token)
                self.assertRefused(f"word/document.xml: {message}")
        self.write("src/word__document.xml", PARTS["word__document.xml"])
        self.write(
            "src/word__styles.xml",
            PARTS["word__styles.xml"].replace('"{--wide}"/><w:sz', '"{--ink}"/><w:sz'),
        )
        self.assertRefused(
            "word/styles.xml: Title: --ink is '#112233', not a length in em"
        )

    def test_a_colour_mix_that_cannot_be_resolved(self):
        for value, message in (
            ("color-mix(in srgb, #000000 150%, transparent)", "--t: 150.0% is not"),
            (
                "color-mix(#000000, #ffffff)",
                "--t mixes 2 colours in oklab, and only a mix in srgb",
            ),
            ("var(--gone,)", "--t is '', which is not a colour"),
            ("transparent", "--t is 'transparent', which is not a colour"),
        ):
            with self.subTest(value=value):
                self.write("design/tokens.css", f":root {{ --t: {value}; --wide: 0 }}")
                self.name_colour("--t")
                self.assertRefused(f"word/document.xml: {message}")

    def test_a_logo_without_a_view_box(self):
        self.write("design/logo.svg", LOGO.replace(' viewBox="0 0 8 2"', ""))
        self.assertRefused("the logo has no viewBox", logo="logo.svg")


class TableStyleTest(Template):
    """Tracking in a table style's conditional formatting, of 0.05em."""

    def tables(self, *styles):
        """styles.xml holding table STYLES, each written as (id, basedOn, inner)."""
        written = "".join(
            f'<w:style w:type="table" w:styleId="{style_id}">'
            + (f'<w:basedOn w:val="{based}"/>' if based else "")
            + f"{inner}</w:style>"
            for style_id, based, inner in styles
        )
        self.write(
            "src/word__styles.xml",
            f"<w:styles {W}><w:docDefaults><w:rPrDefault><w:rPr>"
            '<w:sz w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults>'
            f"{written}</w:styles>",
        )

    @staticmethod
    def conditional(kind, inner):
        return f'<w:tblStylePr w:type="{kind}"><w:rPr>{inner}</w:rPr></w:tblStylePr>'

    TRACKED = '<w:spacing w:val="{--wide}"/>'

    def test_a_type_takes_its_own_size_else_its_bases_else_the_style(self):
        self.tables(
            (
                "Grid",
                "",
                f'<w:rPr>{self.TRACKED}<w:sz w:val="24"/></w:rPr>'
                + self.conditional("firstRow", f'{self.TRACKED}<w:sz w:val="16"/>'),
            ),
            ("Table", "Grid", self.conditional("firstRow", self.TRACKED)),
            (
                "Plain",
                "",
                '<w:rPr><w:sz w:val="30"/></w:rPr>'
                + self.conditional("band1Horz", self.TRACKED),
            ),
        )
        styles = self.part(self.built(), "word/styles.xml")
        # Grid's and Table's first rows at sz 16, Grid's body at sz 24, Plain's bands
        # at its own sz 30.
        self.assertEqual(styles.count('<w:spacing w:val="8"/>'), 2)
        self.assertEqual(styles.count('<w:spacing w:val="12"/>'), 1)
        self.assertEqual(styles.count('<w:spacing w:val="15"/>'), 1)
        self.assertNotIn("{--wide}", styles)

    def test_a_cell_that_could_take_another_size(self):
        body = '<w:rPr><w:sz w:val="24"/></w:rPr>'
        for inner, message in (
            (
                body
                + self.conditional("firstRow", f'{self.TRACKED}<w:sz w:val="16"/>')
                + self.conditional("firstCol", '<w:sz w:val="18"/>'),
                (
                    "Grid: {--wide} in its firstRow formatting is worked out for sz "
                    "16, but its firstCol formatting, which can share a cell with it, "
                    "takes sz 18"
                ),
            ),
            (
                f'<w:rPr>{self.TRACKED}<w:sz w:val="24"/></w:rPr>'
                + self.conditional("firstRow", '<w:sz w:val="16"/>'),
                (
                    "Grid: {--wide} is worked out for sz 24, but its firstRow "
                    "formatting takes sz 16 and no spacing of its own"
                ),
            ),
        ):
            with self.subTest(message=message):
                self.tables(("Grid", "", inner))
                self.assertRefused(f"word/styles.xml: {message}")

    def test_a_table_style_whose_chain_loops(self):
        self.tables(
            (
                "Grid",
                "Loop",
                '<w:rPr><w:sz w:val="24"/></w:rPr>'
                + self.conditional("firstRow", self.TRACKED),
            ),
            ("Loop", "Grid", ""),
        )
        self.assertIn(
            '<w:spacing w:val="12"/>', self.part(self.built(), "word/styles.xml")
        )

    def test_a_derived_table_style_with_another_size(self):
        grid = (
            "Grid",
            "",
            '<w:rPr><w:sz w:val="24"/></w:rPr>'
            + self.conditional("firstRow", f'{self.TRACKED}<w:sz w:val="16"/>'),
        )
        self.tables(grid, ("Table", "Grid", ""))
        self.assertIn(
            '<w:spacing w:val="8"/>', self.part(self.built(), "word/styles.xml")
        )
        for derived, message in (
            (
                self.conditional("firstRow", '<w:sz w:val="18"/>'),
                (
                    "Table: it takes {--wide} from Grid's firstRow formatting, worked "
                    "out for sz 16, but has sz 18, so needs the token itself"
                ),
            ),
            (
                self.conditional("firstCol", '<w:sz w:val="18"/>'),
                (
                    "Table: {--wide} in its firstRow formatting is worked out for sz "
                    "16, but its firstCol formatting, which can share a cell with it, "
                    "takes sz 18"
                ),
            ),
        ):
            with self.subTest(message=message):
                self.tables(grid, ("Table", "Grid", derived))
                self.assertRefused(f"word/styles.xml: {message}")


def face(family, windows=(900, 300)):
    """A TrueType face of FAMILY whose single line is 1.2 em.

    Save where WINDOWS, its Windows ascent and descent in thousandths of an em, give
    another.
    """
    return font(
        {
            b"head": struct.pack(">18xH", 1000),
            b"hhea": struct.pack(">4x3h", 800, -200, 200),
            b"OS/2": struct.pack(">68x3h2H", 700, -300, 200, *windows),
            b"name": name_table((3, 1, 0x409, design_ttf.FAMILY, family)),
        }
    )


class LeadingTest(Template):
    """Lines from leading tokens, design/fonts holding a face of Sans."""

    def setUp(self):
        super().setUp()
        self.write("design/fonts/Sans-Regular.ttf", face("Sans"))
        self.write(
            "design/tokens.css",
            TOKENS + ":root { --leading: 1.5; --body: var(--leading); --tight: 1.25 }",
        )

    def defaults(self, line, *styles):
        """styles.xml whose defaults take Sans and the paragraph spacing LINE."""
        self.write(
            "src/word__styles.xml",
            f"<w:styles {W}><w:docDefaults><w:rPrDefault><w:rPr>"
            '<w:rFonts w:ascii="Sans"/><w:sz w:val="22"/></w:rPr></w:rPrDefault>'
            f"<w:pPrDefault><w:pPr>{line}</w:pPr></w:pPrDefault></w:docDefaults>"
            f"{''.join(styles)}</w:styles>",
        )

    def test_a_multiple_line(self):
        self.defaults(
            '<w:spacing w:after="120" w:line="{--body}"/>',
            '<w:style w:type="paragraph" w:styleId="Tight"><w:pPr>'
            '<w:spacing w:line="{--tight}" w:lineRule="auto"/></w:pPr></w:style>',
            '<w:style w:type="table" w:styleId="Grid"><w:tblStylePr w:type="firstRow">'
            '<w:pPr><w:spacing w:line="{--leading}"/></w:pPr></w:tblStylePr></w:style>',
            # A character style takes no line, whatever its face.
            '<w:style w:type="character" w:styleId="Code"><w:rPr>'
            '<w:rFonts w:ascii="Mono"/></w:rPr></w:style>',
        )
        styles = self.part(self.built(fonts="fonts"), "word/styles.xml")
        # 1.5 and 1.25 em over Sans's 1.2 em line, in 240ths.
        self.assertIn('<w:spacing w:after="120" w:line="300"/>', styles)
        self.assertIn('<w:spacing w:line="250" w:lineRule="auto"/>', styles)
        self.assertIn(
            '<w:tblStylePr w:type="firstRow"><w:pPr><w:spacing w:line="300"/>', styles
        )

    def test_an_exact_line(self):
        self.styles(
            '<w:style w:type="paragraph" w:styleId="Caption"><w:pPr>'
            '<w:spacing w:line="{--leading}" w:lineRule="exact"/></w:pPr>'
            '<w:rPr><w:sz w:val="24"/></w:rPr></w:style>'
        )
        # 1.5 of a 12 pt size, in twips, with no face read.
        self.assertIn(
            '<w:spacing w:line="360" w:lineRule="exact"/>',
            self.part(self.built(), "word/styles.xml"),
        )

    def test_a_face_whose_tables_disagree(self):
        self.write("design/fonts/Sans-Bold.ttf", face("Sans", windows=(900, 400)))
        self.defaults('<w:spacing w:line="{--leading}"/>')
        self.assertRefused(
            "word/styles.xml: w:pPrDefault: Sans's fonts give single lines of [1.2, "
            "1.3] em, where a multiple needs one",
            fonts="fonts",
        )

    def test_a_token_in_another_spacing_attribute(self):
        self.defaults('<w:spacing w:before="{--leading}" w:line="{--leading}"/>')
        self.assertRefused(
            "word/styles.xml: --leading is '1.5', which is not a colour Word can take",
            fonts="fonts",
        )

    def test_a_style_inheriting_a_line_for_another_face_or_rule(self):
        for kind, inner, has in (
            ("paragraph", '<w:rPr><w:rFonts w:ascii="Serif"/></w:rPr>', "Serif"),
            ("table", '<w:rPr><w:rFonts w:ascii="Serif"/></w:rPr>', "Serif"),
            ("paragraph", '<w:pPr><w:spacing w:lineRule="exact"/></w:pPr>', "sz 22"),
        ):
            with self.subTest(kind=kind, inner=inner):
                self.defaults(
                    '<w:spacing w:line="{--leading}"/>',
                    f'<w:style w:type="{kind}" w:styleId="S">{inner}</w:style>',
                )
                self.assertRefused(
                    "word/styles.xml: S: it takes {--leading} from w:pPrDefault, "
                    f"worked out for Sans, but has {has}, so needs the token itself",
                    fonts="fonts",
                )

    def test_a_cell_that_could_take_another_face(self):
        self.defaults(
            "",
            '<w:style w:type="table" w:styleId="Grid"><w:pPr>'
            '<w:spacing w:line="{--leading}"/></w:pPr><w:tblStylePr w:type="firstRow">'
            '<w:rPr><w:rFonts w:ascii="Serif"/></w:rPr></w:tblStylePr></w:style>',
        )
        self.assertRefused(
            "word/styles.xml: Grid: {--leading} is worked out for Sans, but its "
            "firstRow formatting takes Serif and no spacing of its own",
            fonts="fonts",
        )


class SettingsTest(Template):
    """The template source, read as the text written."""

    def settings(self, text):
        return dotx.settings(self.write("House.dotx.yml", text))

    def test_a_key_of_a_list_takes_one_value(self):
        self.assertEqual(self.build(tokens="tokens.css"), self.build())

    def test_a_null_or_an_empty_list_is_absent(self):
        self.assertEqual(self.build(logo=None, literal=[]), self.build())

    def test_reads_each_key(self):
        self.assertEqual(
            self.settings(
                "design-system: design\n"
                "tokens: [a.css, b.css]\n"
                "source: [src/base, src/2024]\n"
                "logo: logo.svg\n"
                "fonts: fonts\n"
                "literal: [word/document.xml=abcdef]\n"
                "lang: cs-CZ\n"
                "title: Faktura\n"
                "check-fonts: fonts/check\n"
                "pandoc: false\n"
                "glyphs: true\n"
                "fields: false\n"
            ),
            dotx.Settings(
                design_system=pathlib.Path("design"),
                tokens=["a.css", "b.css"],
                source=[pathlib.Path("src/base"), pathlib.Path("src/2024")],
                logo="logo.svg",
                fonts="fonts",
                lang="cs-CZ",
                title="Faktura",
                literal=[("word/document.xml", "ABCDEF")],
            ),
        )

    def test_defaults(self):
        self.assertEqual(
            self.settings("design-system: design\ntokens: a.css\nsource: word\n"),
            dotx.Settings(
                design_system=pathlib.Path("design"),
                tokens=["a.css"],
                source=[pathlib.Path("word")],
                logo=None,
                fonts=None,
                lang=None,
                title=None,
                literal=[],
            ),
        )

    def test_refuses_a_malformed_source(self):
        required = "design-system: design\ntokens: a.css\nsource: src\n"
        for text, message in (
            ("- design\n", "not a YAML mapping"),
            ("tokens: a.css\nsource: src\n", "no design-system"),
            ("design-system: design\nsource: src\n", "no tokens"),
            ("design-system: design\ntokens: []\nsource: src\n", "no tokens"),
            ("design-system: design\ntokens: a.css\n", "no source"),
            ("design-system: design\ntokens: a.css\nsource: []\n", "no source"),
            (required + "colour: red\n", "colour: no such key"),
            (required + "logo: [a.svg]\n", "logo: ['a.svg'] is not text"),
            (required + "fonts: {a: b}\n", "fonts: {'a': 'b'} is not text"),
            (required + "source: [src, ~]\n", "source: None is not text"),
            (required + "source: [[src]]\n", "source: ['src'] is not text"),
            (required + "pandoc: no\n", "pandoc: no, not one of true, false"),
            (required + "glyphs: 1\n", "glyphs: 1, not one of true, false"),
            (required + "fields: 1\n", "fields: 1, not one of true, false"),
            (
                required + "literal: word/document.xml\n",
                "literal: 'word/document.xml' is not PART=RRGGBB",
            ),
        ):
            with self.subTest(text):
                with self.assertRaises(dotx.BuildError) as refusal:
                    self.settings(text)
                self.assertEqual(
                    str(refusal.exception), f"{self.root / 'House.dotx.yml'}: {message}"
                )

    def test_takes_one_template_source(self):
        for arguments in ([], ["a.dotx.yml", "b.dotx.yml"], ["--source", "src"]):
            with self.subTest(arguments):
                command_line.usage_error(self, dotx.arguments, "build-dotx", *arguments)


def archive(members):
    """A tar holding MEMBERS, each name mapped to its bytes, as build-dotx writes."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(f"./{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def members(data):
    """Each file in the tar DATA, by name, mapped to its bytes."""
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        return {
            member.name: tar.extractfile(member).read()
            for member in tar
            if member.isfile()
        }


class Runner(Template, consumer.ConsumerTestCase):
    USAGE = (
        b"Usage: build-dotx [NAME] > TAR\n"
        b"       build-dotx --extract DIR [--add] < TAR\n"
    )

    def setUp(self):
        super().setUp()
        self.settings("")
        self.make["DOTX_SOURCES"] = "src/*.dotx.yml"

    def run_runner(self, *arguments, data=b"", **env):
        return subprocess.run(
            ["lib/design-tools/bin/build-dotx", *arguments],
            cwd=self.root,
            env={**os.environ, **self.make, **env},
            input=data,
            capture_output=True,
            check=False,
            timeout=WAIT_S,
        )


class RunnerTest(Runner):
    SOURCE = "design-system: design\ntokens: [tokens.css]\nsource: [src/word]\n"

    def setUp(self):
        super().setUp()
        self.nest_source()
        self.write("src/House.dotx.yml", self.SOURCE)
        self.write("design/logo.svg", LOGO)
        self.write("src/Letter.dotx.yml", self.SOURCE + "logo: logo.svg\n")

    def test_writes_every_template_as_a_tar(self):
        result = self.run_runner()
        self.assertEqual(
            (result.returncode, result.stderr),
            (
                0,
                (
                    b"build-dotx: building src/House.dotx.yml\n"
                    b"build-dotx: building src/Letter.dotx.yml\n"
                ),
            ),
        )
        self.assertEqual(
            members(result.stdout),
            {
                "./House.dotx": self.build(layers=("src/word",)),
                "./Letter.dotx": self.build(layers=("src/word",), logo="logo.svg"),
            },
        )

    def test_writes_the_named_template(self):
        result = self.run_runner("Letter")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(members(result.stdout)), ["./Letter.dotx"])

    def test_takes_each_word_globbed(self):
        (self.root / "src" / "Letter.dotx.yml").rename(self.root / "Letter.dotx.yml")
        result = self.run_runner(DOTX_SOURCES="Letter.dotx.yml src/*.dotx.yml")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            list(members(result.stdout)), ["./House.dotx", "./Letter.dotx"]
        )

    def test_refuses_a_template_writing_nothing(self):
        self.write(
            "src/word/word__document.xml",
            f'<w:document {W}><w:color w:val="abcdef"/></w:document>',
        )
        result = self.run_runner()
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (
                1,
                b"",
                (
                    b"build-dotx: building src/House.dotx.yml\n"
                    b"build-dotx: word/document.xml writes colour literals "
                    b"['abcdef']; name tokens\n"
                ),
            ),
        )

    def test_refuses_what_names_no_template(self):
        for env, args, message in (
            (
                {},
                ["Gone"],
                b"build-dotx: no template source Gone.dotx.yml in DOTX_SOURCES",
            ),
            (
                {"DOTX_SOURCES": "src/*.dotx.yml templates/*.dotx.yml"},
                [],
                b"no match: templates/*.dotx.yml",
            ),
            (
                {"DOTX_SOURCES": ""},
                [],
                b"build-dotx: DOTX_SOURCES names no template source",
            ),
            (
                {"DOTX_SOURCES": "src/House.yml"},
                [],
                b"build-dotx: src/House.yml is not a template source, NAME.dotx.yml",
            ),
        ):
            with self.subTest(env=env, args=args):
                result = self.run_runner(*args, **env)
                self.assertEqual(
                    (result.returncode, result.stdout), (1, b""), result.stderr
                )
                self.assertTrue(
                    result.stderr.endswith(message + b"\n"),
                    result.stderr,
                )

    def test_refuses_a_run_with_no_dotx_sources(self):
        env = {**os.environ, **self.make}
        del env["DOTX_SOURCES"]
        result = subprocess.run(
            ["lib/design-tools/bin/build-dotx"],
            cwd=self.root,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            timeout=WAIT_S,
        )
        self.assertEqual((result.returncode, result.stdout), (1, b""))
        self.assertIn(b"DOTX_SOURCES: unbound variable", result.stderr)

    def test_refuses_two_sources_of_one_name(self):
        self.write("alt/House.dotx.yml", self.SOURCE)
        result = self.run_runner(DOTX_SOURCES="src/*.dotx.yml alt/*.dotx.yml")
        self.assertEqual((result.returncode, result.stdout), (1, b""))
        self.assertTrue(
            result.stderr.endswith(
                b"build-dotx: two template sources build House.dotx\n"
            ),
            result.stderr,
        )

    def test_refuses_a_malformed_command_line(self):
        for args in (
            ["House", "Letter"],
            ["--help"],
            ["--extract"],
            ["--extract", ""],
            ["--extract", "dist", "dist"],
            ["--extract", "dist", "--keep-dotx"],
            ["--extract", "dist", "--add", "--add"],
        ):
            with self.subTest(args):
                result = self.run_runner(*args)
                self.assertEqual(
                    (result.returncode, result.stdout, result.stderr),
                    (2, b"", self.USAGE),
                )


# What ExtractTest's folder holds beside the templates, as make docx leaves it.
KEPT = {"Guide.docx": b"guide", "README.md": b"readme"}


class ExtractTest(Runner):
    """--extract, run on the host, into the folder make docx shares by default."""

    def setUp(self):
        super().setUp()
        for name, data in KEPT.items():
            self.write(f"dist/{name}", data)
        self.write("dist/House.dotx", b"old house")
        self.write("dist/Old.dotx", b"old")

    def tree(self):
        return {path.name: path.read_bytes() for path in (self.root / "dist").iterdir()}

    def test_replaces_every_template_and_nothing_else(self):
        result = self.run_runner(
            "--extract", "dist", data=archive({"House.dotx": b"new house"})
        )
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (0, b"", b"build-dotx: unpacked into dist\n"),
        )
        self.assertEqual(self.tree(), {**KEPT, "House.dotx": b"new house"})

    def test_adds_removing_nothing_where_asked(self):
        result = self.run_runner(
            "--extract", "dist", "--add", data=archive({"House.dotx": b"new house"})
        )
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (0, b"", b"build-dotx: unpacked into dist\n"),
        )
        self.assertEqual(
            self.tree(), {**KEPT, "House.dotx": b"new house", "Old.dotx": b"old"}
        )

    def test_refuses_a_file_it_does_not_own(self):
        result = self.run_runner(
            "--extract", "dist", data=archive({"Guide.docx": b"new guide"})
        )
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (
                1,
                b"",
                (
                    b"build-dotx: Guide.docx matches none of *.dotx; dist is left as "
                    b"it was\n"
                ),
            ),
        )
        self.assertEqual(
            self.tree(), {**KEPT, "House.dotx": b"old house", "Old.dotx": b"old"}
        )
