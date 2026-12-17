"""tools/glyph-check, on fonts built in each test."""

import command_line
import temp_tree
import tools_loader
from ttf_fixture import cmap_table, font, format_12

glyph_check = tools_loader.load("glyph-check")

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


class GlyphCheckTest(temp_tree.TempTreeTestCase):
    def face(self, name: str, codes: str) -> None:
        cmap = cmap_table((3, 10, format_12(*((ord(c), ord(c), 1) for c in codes))))
        self.write(f"fonts/{name}", font({b"cmap": cmap}))

    def run_main(self, *files: str) -> tuple[int, str]:
        return command_line.run_main(
            glyph_check.main,
            "--fonts",
            str(self.root / "fonts"),
            *(str(self.root / file) for file in files),
        )

    def test_passes_where_every_face_maps_every_character(self):
        self.face("A.ttf", "éÉ")
        self.write("a.md", "é‍\n")
        self.assertEqual(self.run_main("a.md"), (0, ""))

    def test_fails_on_a_character_only_its_upper_case_lacks(self):
        self.face("A.ttf", "é")
        self.face("B.ttf", "éÉ")
        self.write("a.md", "é")
        status, output = self.run_main("a.md")
        self.assertEqual(status, 1)
        self.assertEqual(
            output,
            "glyph-check: U+00C9 LATIN CAPITAL LETTER E WITH ACUTE: lacking in A.ttf\n",
        )

    def test_reads_only_the_text_of_a_word_parts_runs(self):
        self.face("A.ttf", "")
        self.write(
            "document.xml",
            f'<w:document {W}><w:body w:x="c"><w:p><w:r><w:t>b</w:t>'
            "<w:instrText>d</w:instrText></w:r></w:p></w:body></w:document>",
        )
        status, output = self.run_main("document.xml")
        self.assertEqual(status, 1)
        self.assertEqual(
            output,
            "glyph-check: U+0042 LATIN CAPITAL LETTER B: lacking in A.ttf\n"
            "glyph-check: U+0062 LATIN SMALL LETTER B: lacking in A.ttf\n",
        )

    def test_refuses_a_fonts_directory_holding_no_face(self):
        (self.root / "fonts").mkdir()
        self.write("a.md", "a")
        output = command_line.usage_error(
            self,
            glyph_check.main,
            "glyph-check",
            "--fonts",
            str(self.root / "fonts"),
            str(self.root / "a.md"),
        )
        self.assertIn("holds no .ttf", output)

    def test_counts_what_smart_and_digit_groups_make_of_markdown(self):
        """As tools/docx-render's --smart and --nbsp-digit-groups write it."""
        self.face("A.ttf", "\"'-. 0")
        self.write("a.md", "\"'--- ...\n0 0' 0\"")
        status, output = self.run_main("a.md")
        self.assertEqual(status, 1)
        self.assertEqual(
            output,
            "glyph-check: U+00A0 NO-BREAK SPACE: lacking in A.ttf\n"
            "glyph-check: U+2013 EN DASH: lacking in A.ttf\n"
            "glyph-check: U+2014 EM DASH: lacking in A.ttf\n"
            "glyph-check: U+2018 LEFT SINGLE QUOTATION MARK: lacking in A.ttf\n"
            "glyph-check: U+2019 RIGHT SINGLE QUOTATION MARK: lacking in A.ttf\n"
            "glyph-check: U+201C LEFT DOUBLE QUOTATION MARK: lacking in A.ttf\n"
            "glyph-check: U+201D RIGHT DOUBLE QUOTATION MARK: lacking in A.ttf\n"
            "glyph-check: U+2026 HORIZONTAL ELLIPSIS: lacking in A.ttf\n"
            "glyph-check: U+2032 PRIME: lacking in A.ttf\n"
            "glyph-check: U+2033 DOUBLE PRIME: lacking in A.ttf\n",
        )

    def test_counts_what_they_make_of_a_document_s_sidecar(self):
        """Whose category, title and subtitle the document shows converted alike."""
        self.face("A.ttf", "\"'-. 0")
        self.write("a.md", "")
        self.write("a.yml", "\"'--- ...\n0 0' 0\"")
        status, output = self.run_main("a.yml")
        self.assertEqual(status, 1)
        self.assertEqual(
            output,
            "glyph-check: U+00A0 NO-BREAK SPACE: lacking in A.ttf\n"
            "glyph-check: U+2013 EN DASH: lacking in A.ttf\n"
            "glyph-check: U+2014 EM DASH: lacking in A.ttf\n"
            "glyph-check: U+2018 LEFT SINGLE QUOTATION MARK: lacking in A.ttf\n"
            "glyph-check: U+2019 RIGHT SINGLE QUOTATION MARK: lacking in A.ttf\n"
            "glyph-check: U+201C LEFT DOUBLE QUOTATION MARK: lacking in A.ttf\n"
            "glyph-check: U+201D RIGHT DOUBLE QUOTATION MARK: lacking in A.ttf\n"
            "glyph-check: U+2026 HORIZONTAL ELLIPSIS: lacking in A.ttf\n"
            "glyph-check: U+2032 PRIME: lacking in A.ttf\n"
            "glyph-check: U+2033 DOUBLE PRIME: lacking in A.ttf\n",
        )

    def test_counts_no_mark_a_sidecar_escapes_but_a_double_quote(self):
        """Which a double-quoted YAML value escapes alike."""
        self.face("A.ttf", "tT:\\\"'-. ")
        self.write("a.md", "")
        self.write("a.yml", "t: \\-- -\\- \\... \\' \\\"")
        status, output = self.run_main("a.yml")
        self.assertEqual(status, 1)
        self.assertEqual(
            output,
            "glyph-check: U+201C LEFT DOUBLE QUOTATION MARK: lacking in A.ttf\n"
            "glyph-check: U+201D RIGHT DOUBLE QUOTATION MARK: lacking in A.ttf\n",
        )

    def test_counts_a_double_prime_a_sidecar_s_value_escapes(self):
        self.face("A.ttf", 'tT: "5\\\u201c\u201d')
        self.write("a.md", "")
        self.write("a.yml", 't: "5\\""')
        self.assertEqual(
            self.run_main("a.yml"),
            (1, "glyph-check: U+2033 DOUBLE PRIME: lacking in A.ttf\n"),
        )

    def test_counts_a_prime_a_sidecar_s_single_quoted_value_makes_of_two_marks(self):
        self.face("A.ttf", "talTAL: '510\u2018\u2019\u2033")
        self.write("a.md", "")
        self.write("a.yml", "t: '5''10 tall'")
        self.assertEqual(
            self.run_main("a.yml"),
            (1, "glyph-check: U+2032 PRIME: lacking in A.ttf\n"),
        )

    def test_counts_a_double_prime_of_two_single_marks_or_before_an_x(self):
        self.face("A.ttf", "15'\"xX\u2018\u2019\u201c\u201d\u2032")
        for case, typed in {
            "two single marks": "5''",
            "an x": '1"x1',
            "an upper-case x": '1"X1',
        }.items():
            with self.subTest(case):
                self.write("a.md", typed)
                self.assertEqual(
                    self.run_main("a.md"),
                    (1, "glyph-check: U+2033 DOUBLE PRIME: lacking in A.ttf\n"),
                )

    def test_counts_no_prime_where_a_letter_follows_the_mark(self):
        self.face("A.ttf", "1905'\"sSxXyY\u2018\u2019\u201c\u201d")
        for case, typed in {
            "an apostrophe": "1990's",
            "a word in x": '5"xy',
            "a word in an upper-case x": '5"Xy',
        }.items():
            with self.subTest(case):
                self.write("a.md", typed)
                self.assertEqual(self.run_main("a.md"), (0, ""))

    def test_reads_any_other_file_as_written(self):
        self.face("A.ttf", "\"'-. 0")
        self.write("a.yml", "\"'--- ...\n0 0' 0\"")
        self.assertEqual(self.run_main("a.yml"), (0, ""))

    def test_counts_what_character_references_stand_for(self):
        """As pandoc and a browser read them."""
        for name in ("a.md", "a.html"):
            with self.subTest(name):
                self.face("A.ttf", "&#;0123456789ABCDEFXabcdefnbspxNBSP")
                self.write(name, "&nbsp;&#8211;&#xA0;")
                status, output = self.run_main(name)
                self.assertEqual(status, 1)
                self.assertEqual(
                    output,
                    "glyph-check: U+00A0 NO-BREAK SPACE: lacking in A.ttf\n"
                    "glyph-check: U+2013 EN DASH: lacking in A.ttf\n",
                )

    def test_reads_a_reference_elsewhere_as_written(self):
        self.face("A.ttf", "&;nbspNBSP")
        self.write("a.yml", "&nbsp;")
        self.assertEqual(self.run_main("a.yml"), (0, ""))
