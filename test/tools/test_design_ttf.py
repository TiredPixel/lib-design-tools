"""tools/design_ttf.py, on fonts built in the test."""

import unittest

import design_ttf
from ttf_fixture import cmap_table, font, format_4, format_12, name_table


class TablesTest(unittest.TestCase):
    def test_gives_the_version_and_each_table_by_tag(self):
        data = font({b"head": b"\x01\x02", b"OS/2": b"\x03"})
        self.assertEqual(
            design_ttf.tables(data),
            (b"\x00\x01\x00\x00", {b"head": b"\x01\x02", b"OS/2": b"\x03"}),
        )


class NamesTest(unittest.TestCase):
    def test_reads_only_windows_unicode_bmp_us_english_records(self):
        data = font(
            {
                b"name": name_table(
                    (3, 1, 0x409, design_ttf.FAMILY, "A"),
                    (3, 1, 0x409, design_ttf.TYPOGRAPHIC_FAMILY, "T"),
                    (3, 1, 0x405, design_ttf.FAMILY, "Czech"),
                    (3, 10, 0x409, design_ttf.FAMILY, "Full repertoire"),
                    (1, 0, 0, design_ttf.FAMILY, "Mac"),
                )
            }
        )
        self.assertEqual(design_ttf.names(data), {1: "A", 16: "T"})


class CoverageTest(unittest.TestCase):
    def test_prefers_the_full_repertoire_subtable_and_skips_notdef(self):
        cmap = cmap_table(
            (3, 1, format_4((0x41, 0x41, 1 - 0x41, None))),
            (3, 10, format_12((0x42, 0x42, 1), (0x1F600, 0x1F601, 0))),
        )
        self.assertEqual(design_ttf.coverage(font({b"cmap": cmap})), {0x42, 0x1F601})

    def test_reads_the_bmp_subtable_by_delta_and_glyph_array(self):
        bmp = format_4(
            (0x41, 0x42, 1 - 0x41, None),
            (0xE9, 0xEA, 0, [3, 0]),
            (0xFFFF, 0xFFFF, 1, None),
        )
        data = font({b"cmap": cmap_table((3, 1, bmp))})
        self.assertEqual(design_ttf.coverage(data), {0x41, 0x42, 0xE9})
