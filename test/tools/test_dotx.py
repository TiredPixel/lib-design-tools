"""tools/dotx.py and bin/build-dotx, on a template and design system built per test."""

import io
import subprocess
import zipfile

import command_line
import consumer
import dotx
import temp_tree
from child import WAIT_S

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


class Template(temp_tree.TempTreeTestCase):
    def setUp(self):
        super().setUp()
        for name, text in PARTS.items():
            self.write(f"src/{name}", text)
        self.write("design/tokens.css", TOKENS)

    def build(self, *arguments):
        """The template built from src/ and design/tokens.css, ARGUMENTS added."""
        return dotx.build(
            dotx.arguments(
                [
                    "--source",
                    str(self.root / "src"),
                    "--design-system",
                    str(self.root / "design"),
                    "--tokens",
                    "tokens.css",
                    *arguments,
                ]
            )
        )

    def built(self, *arguments):
        return zipfile.ZipFile(io.BytesIO(self.build(*arguments)))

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

    def assertRefused(self, message, *arguments):
        with self.assertRaises(dotx.BuildError) as refusal:
            self.build(*arguments)
        self.assertIn(message, str(refusal.exception))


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
        archive = self.built("--tokens", "more.css")
        self.assertIn('w:val="445566"', self.part(archive, "word/document.xml"))

    def colour_of(self, css, token="--t"):
        """The RRGGBB the built template writes for TOKEN, under the CSS given."""
        self.write("design/tokens.css", css)
        self.name_colour(token)
        self.write("src/word__styles.xml", f"<w:styles {W}/>")
        document = self.part(self.built(), "word/document.xml")
        return document.split('w:val="')[1].split('"')[0]

    def test_a_selector_that_always_matches_the_root(self):
        for selector in (".a, :root", "html:root", "*|*:root:root"):
            with self.subTest(selector=selector):
                self.assertEqual(
                    self.colour_of(f"{selector} {{ --t: #445566 }}"), "445566"
                )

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
            f"{'@layer a { ' * 5000}:root {{ --t: #445566 }}{' }' * 5000}",
        ):
            with self.subTest(css=css[:60]):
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
                    "--t is declared more than once with @layer", "--tokens", "more.css"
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
            ("<w:spacing  w:val = '{--wide}'/>", '<w:spacing w:val="20"/>'),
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

    def test_a_long_chain_of_tokens(self):
        # Longer than Python's default recursion limit, through var() and color-mix().
        links = 1200
        tokens = "".join(
            f"--a{i}: var(--a{i + 1});\n"
            f"--m{i}: color-mix(in srgb, var(--m{i + 1}) 100%, transparent);\n"
            for i in range(links)
        )
        self.write(
            "design/tokens.css",
            TOKENS.replace(
                "}", f"{tokens}--a{links}: var(--ink);\n--m{links}: var(--ink);\n}}"
            ),
        )
        self.write(
            "src/word__document.xml",
            f'<w:document {W}><w:color w:val="{{--a0}}"/><w:shd w:fill="{{--m0}}"/>'
            "</w:document>",
        )
        document = self.part(self.built(), "word/document.xml")
        self.assertIn('w:val="112233"', document)
        self.assertIn('w:fill="112233"', document)

    def test_a_token_nested_or_long_past_a_limit_the_template_does_not_name(self):
        depth = 5000
        self.write(
            "design/tokens.css",
            TOKENS.replace(
                "}",
                f"--deep: {'var(--gone, ' * depth}#000000{')' * depth};\n"
                f"--long: {'1' * 5000}em;\n}}",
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
        png = self.built("--logo", "logo.svg").read(dotx.LOGO_PNG)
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
        self.assertEqual(self.build("--source", str(self.root / "src/word")), expected)

    def test_an_exempt_literal_passes(self):
        self.write(
            "src/word__document.xml",
            f'<w:document {W}><w:color w:val="abcdef"/></w:document>',
        )
        self.built("--literal", "word/document.xml=ABCDEF")

    def test_embeds_the_logo_with_a_png_fallback(self):
        self.write("design/logo.svg", LOGO)
        archive = self.built("--logo", "logo.svg")
        self.assertEqual(archive.read(dotx.LOGO_SVG), LOGO.encode())
        png = archive.read(dotx.LOGO_PNG)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(png[16:24], (1600).to_bytes(4) + (400).to_bytes(4))


class RefusalTest(Template):
    def test_a_glossary_twin_in_src(self):
        self.write("src/word__glossary__styles.xml", PARTS["word__styles.xml"])
        self.assertRefused("word/glossary/styles.xml is built from word/styles.xml")

    def test_a_colour_literal(self):
        self.write(
            "src/word__document.xml",
            f'<w:document {W}><w:color w:val="abcdef"/></w:document>',
        )
        message = "word/document.xml writes colour literals ['abcdef']; name tokens"
        self.assertRefused(message)
        self.assertRefused(message, "--literal", "word/styles.xml=ABCDEF")

    def test_a_literal_nothing_writes(self):
        self.assertRefused(
            "unused --literal word/theme/thme1.xml=838486",
            "--literal",
            "word/theme/thme1.xml=838486",
        )

    def test_a_modified_date_not_at_midnight_utc(self):
        core = PARTS["docProps__core.xml"].replace("T00:00:00Z", "T00:00:01Z")
        self.write("src/docProps__core.xml", core)
        self.assertRefused(
            "docProps/core.xml: dcterms:modified is 2026-01-02T00:00:01Z, not "
            "DATET00:00:00Z"
        )

    def test_an_argument_that_is_not_part_and_colour(self):
        self.assertIn(
            "is not PART=RRGGBB",
            command_line.usage_error(
                self, dotx.arguments, "build-dotx", "--literal", "word/document.xml"
            ),
        )

    def test_tracking_in_a_style_without_a_size(self):
        def style(style_id, based=""):
            return (
                f'<w:style w:type="paragraph" w:styleId="{style_id}">{based}'
                '<w:rPr><w:spacing w:val="{--wide}"/></w:rPr></w:style>'
            )

        for based, message in (
            ("", "no size is set by it, a style it is based on or the document"),
            ('<w:basedOn w:val="Gone"/>', "its basedOn chain reaches Gone, which is"),
            ("<w:basedOn/>", "its basedOn chain reaches a basedOn with no w:val"),
            ('<w:basedOn w:val="Normal"/>', "its basedOn chain loops back to Normal"),
        ):
            with self.subTest(message=message):
                self.styles(style("Normal", based))
                self.assertRefused(f"word/styles.xml: Normal: {message}")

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

    def test_a_style_id_held_twice(self):
        # Even where neither style names a token, as either could be read for the id.
        self.write(
            "src/word__styles.xml",
            PARTS["word__styles.xml"].replace(
                "</w:styles>",
                '<w:style w:type="paragraph" w:styleId="Subtitle"/></w:styles>',
            ),
        )
        self.assertRefused(
            "word/styles.xml: Subtitle: styleId is held by more than one style"
        )

    def test_a_token_that_is_missing_looping_or_of_the_wrong_kind(self):
        self.write(
            "design/tokens.css",
            TOKENS.replace(
                "}",
                "--ping: var(--pong);\n"
                "--pong: color-mix(in srgb, var(--ping) 50%, transparent);\n}",
            ),
        )
        for token, message in (
            ("--gone", "--gone is not a design-system token"),
            ("--ping", "--ping is defined through itself: --ping -> --pong -> --ping"),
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
            (
                "color-mix(in nowhere, #000000, transparent)",
                "--t is 'color-mix(in nowhere, #000000, transparent)', which is not",
            ),
            ("var(--gone,)", "--t is '', which is not a colour"),
            ("transparent", "--t is 'transparent', which is not a colour"),
        ):
            with self.subTest(value=value):
                self.write("design/tokens.css", f":root {{ --t: {value}; --wide: 0 }}")
                self.name_colour("--t")
                self.assertRefused(f"word/document.xml: {message}")

    def test_a_logo_without_a_usable_view_box(self):
        for view_box, message in (
            (None, "the logo has no viewBox"),
            ("0 0 0 2", "the logo's viewBox has no width to scale its height by"),
            (f"0 0 8 {'2' * 400}", "the logo's viewBox is too large to scale"),
            ("0 0 8", "the logo's viewBox '0 0 8' is not four numbers"),
            (
                "0 0 nan 2",
                "the logo's viewBox: could not convert string to float: 'nan'",
            ),
            ("0 0 -8 2", "the logo's viewBox '0 0 -8 2' has a negative size"),
        ):
            with self.subTest(message=message):
                logo = LOGO.replace(' viewBox="0 0 8 2"', "")
                if view_box is not None:
                    logo = LOGO.replace("0 0 8 2", view_box)
                self.write("design/logo.svg", logo)
                self.assertRefused(message, "--logo", "logo.svg")


class UnreadableTest(Template):
    """Input refused with a message where Python's own error would stop the build."""

    def test_a_modified_date_that_does_not_exist(self):
        core = PARTS["docProps__core.xml"].replace("2026-01-02", "2026-02-30")
        self.write("src/docProps__core.xml", core)
        # Python words the range error differently from 3.14.
        self.assertRefused("docProps/core.xml: dcterms:modified: day ")

    def test_a_modified_date_missing(self):
        core = PARTS["docProps__core.xml"].replace(
            "dcterms:modified", "dcterms:created"
        )
        self.write("src/docProps__core.xml", core)
        self.assertRefused(
            "docProps/core.xml: dcterms:modified is missing, not DATET00:00:00Z"
        )

    def test_a_modified_date_a_zip_cannot_date(self):
        for date in ("1979-12-31", "2108-01-01"):
            with self.subTest(date=date):
                core = PARTS["docProps__core.xml"].replace("2026-01-02", date)
                self.write("src/docProps__core.xml", core)
                self.assertRefused(
                    f"docProps/core.xml: dcterms:modified {date} is not from 1980 "
                    "to 2107"
                )

    def test_a_file_that_is_not_xml(self):
        self.write("src/notes.txt", "not a part\n")
        self.assertRefused("src/notes.txt: not XML")

    def test_a_file_that_is_not_utf_8(self):
        self.write("src/word__footer1.xml", b"<w:ftr>\xff</w:ftr>")
        self.assertRefused("src/word__footer1.xml: not UTF-8")

    def test_a_part_in_an_unknown_encoding(self):
        self.write(
            "src/word__footer1.xml", '<?xml version="1.0" encoding="bogus"?><a/>'
        )
        self.assertRefused("src/word__footer1.xml: not XML: unknown encoding")

    def test_a_file_that_cannot_be_read(self):
        self.write("src/word__media/image3.png", "png")
        self.assertRefused("src/word__media: Is a directory")

    def test_a_part_missing_from_src(self):
        for name, path in (
            ("word__numbering.xml", "word/numbering.xml"),
            ("docProps__core.xml", "docProps/core.xml"),
        ):
            with self.subTest(path=path):
                (self.root / "src" / name).rename(self.root / name)
                self.assertRefused(f"{path} is missing from ")
                (self.root / name).rename(self.root / "src" / name)

    def test_a_source_that_is_missing_or_no_directory(self):
        self.write("notes.txt", "not a part\n")
        for source, message in (
            ("gone", "gone: No such file or directory"),
            ("notes.txt", "notes.txt: Not a directory"),
        ):
            with self.subTest(source=source):
                self.assertRefused(message, "--source", str(self.root / source))

    def test_a_tokens_file_or_logo_missing(self):
        self.assertRefused(
            "design/gone.css: No such file or directory", "--tokens", "gone.css"
        )
        self.assertRefused(
            "design/gone.svg: No such file or directory", "--logo", "gone.svg"
        )

    def test_a_logo_that_is_not_xml(self):
        self.write("design/logo.svg", '<svg viewBox="0 0 8 2">')
        self.assertRefused("the logo is not XML", "--logo", "logo.svg")

    def test_a_logo_too_large_to_scale(self):
        for view_box in (f"0 0 8 1{'0' * 308}", f"0 0 0.{'0' * 323}5 2"):
            with self.subTest(view_box=view_box[:20]):
                self.write("design/logo.svg", LOGO.replace("0 0 8 2", view_box))
                self.assertRefused(
                    "the logo's viewBox is too large to scale", "--logo", "logo.svg"
                )

    def test_sizes_that_are_no_numbers(self):
        self.styles(
            '<w:style w:type="paragraph" w:styleId="Normal"><w:rPr>'
            '<w:spacing w:val="{--wide}"/><w:sz w:val="big"/></w:rPr></w:style>'
        )
        self.assertRefused(
            "word/styles.xml: Normal: w:sz 'big' is not a size in half-points"
        )
        self.write("design/tokens.css", TOKENS.replace("0.05em", "1" * 400 + "em"))
        self.write("src/word__styles.xml", PARTS["word__styles.xml"])
        self.assertRefused(
            "word/styles.xml: Title: --wide: cannot convert float infinity to integer"
        )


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
                    "sets sz 18"
                ),
            ),
            (
                f'<w:rPr>{self.TRACKED}<w:sz w:val="24"/></w:rPr>'
                + self.conditional("firstRow", '<w:sz w:val="16"/>'),
                (
                    "Grid: {--wide} is worked out for sz 24, but its firstRow "
                    "formatting sets another size and no spacing of its own"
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
                    "sets sz 18"
                ),
            ),
        ):
            with self.subTest(message=message):
                self.tables(grid, ("Table", "Grid", derived))
                self.assertRefused(f"word/styles.xml: {message}")

    def test_a_type_that_is_missing(self):
        for inner, message in (
            (
                f"<w:tblStylePr><w:rPr>{self.TRACKED}</w:rPr></w:tblStylePr>",
                "Grid: {--wide} is in a w:tblStylePr with no w:type",
            ),
            (
                (
                    f"<w:rPr>{self.TRACKED}</w:rPr>"
                    '<w:tblStylePr><w:rPr><w:sz w:val="16"/></w:rPr></w:tblStylePr>'
                ),
                "Grid: a w:tblStylePr has no w:type",
            ),
        ):
            with self.subTest(message=message):
                self.tables(("Grid", "", inner))
                self.assertRefused(f"word/styles.xml: {message}")


class RunnerTest(Template, consumer.ConsumerTestCase):
    RUNNERS = ("build-dotx",)

    def setUp(self):
        super().setUp()
        self.settings(
            "dotx_args() {\n"
            "    printf '%s\\0' --design-system design --tokens tokens.css\n"
            "}\n"
        )

    def run_runner(self, *arguments):
        return subprocess.run(
            ["bin/build-dotx", *arguments],
            cwd=self.root,
            capture_output=True,
            check=False,
            timeout=WAIT_S,
        )

    def test_writes_the_template_to_stdout(self):
        result = self.run_runner()
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(result.stdout, self.build())

    def test_refuses_a_template(self):
        self.write(
            "src/word__document.xml",
            f'<w:document {W}><w:color w:val="abcdef"/></w:document>',
        )
        result = self.run_runner()
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (
                1,
                b"",
                (
                    b"build-dotx: word/document.xml writes colour literals "
                    b"['abcdef']; name tokens\n"
                ),
            ),
        )

    def test_refuses_an_argument(self):
        result = self.run_runner("out.dotx")
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (2, b"", b"Usage: build-dotx > FILE\n"),
        )
