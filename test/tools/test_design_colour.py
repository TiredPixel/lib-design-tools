"""tools/design_colour.py, against reference values."""

import unittest

import design_colour


class ChannelsTest(unittest.TestCase):
    def test_reads_both_lengths_in_either_case(self):
        self.assertEqual(design_colour.channels("#12abEF"), (0x12, 0xAB, 0xEF))
        self.assertEqual(design_colour.channels("#fA0"), (0xFF, 0xAA, 0x00))

    def test_refuses_anything_but_an_opaque_hex(self):
        with self.assertRaisesRegex(ValueError, "not an opaque"):
            design_colour.channels("#12345678")


class ContrastTest(unittest.TestCase):
    def test_linear_on_both_sides_of_the_knee(self):
        self.assertAlmostEqual(design_colour.linear(10), 10 / 255 / 12.92)
        self.assertAlmostEqual(design_colour.linear(255), 1.0)

    def test_black_on_white_is_21_and_a_colour_on_itself_is_1(self):
        self.assertAlmostEqual(design_colour.contrast("#000000", "#FFFFFF"), 21)
        self.assertAlmostEqual(design_colour.contrast("#6B6557", "#6B6557"), 1)

    def test_a_known_pair(self):
        # #767676 on white is the conventional lightest grey text passing AA, at 4.54:1.
        self.assertAlmostEqual(
            design_colour.contrast("#767676", "#FFFFFF"), 4.54, places=2
        )


class CompositeTest(unittest.TestCase):
    def test_mixes_in_srgb(self):
        self.assertEqual(design_colour.composite("#FFFFFF", 50, "#000000"), "#808080")
        self.assertEqual(design_colour.composite("#123456", 100, "#000000"), "#123456")
        self.assertEqual(design_colour.composite("#123456", 0, "#ABCDEF"), "#ABCDEF")
        self.assertEqual(design_colour.composite("#fff", 25, "#000"), "#404040")

    def test_rounds_a_half_up(self):
        # 126.5, where rounding to even would give 126.
        self.assertEqual(design_colour.composite("#FDFDFD", 50, "#000000"), "#7F7F7F")
        # 162.5, which 14 * 0.01 + 164 * 0.99 in floats puts just below the half.
        self.assertEqual(design_colour.composite("#0E0E0E", 1, "#A4A4A4"), "#A3A3A3")

    def test_refuses_an_opacity_out_of_range(self):
        with self.assertRaisesRegex(ValueError, "not an opacity"):
            design_colour.composite("#FFFFFF", 100.5, "#000000")


class LabTest(unittest.TestCase):
    def assertLab(self, hex_colour, expected):
        for got, want in zip(design_colour.lab(hex_colour), expected, strict=True):
            self.assertAlmostEqual(got, want, places=2)

    def test_reference_values(self):
        self.assertLab("#000000", (0, 0, 0))
        self.assertLab("#FF0000", (53.24, 80.09, 67.20))
        self.assertLab("#0000FF", (32.30, 79.19, -107.86))

    def test_white_is_exactly_the_white_point(self):
        self.assertEqual(design_colour.lab("#FFFFFF"), (100, 0, 0))

    def test_delta_e(self):
        self.assertAlmostEqual(design_colour.delta_e("#000000", "#FFFFFF"), 100)
        self.assertEqual(design_colour.delta_e("#ABC", "#AABBCC"), 0)


class FlattenTest(unittest.TestCase):
    def test_returns_an_opaque_colour_as_itself(self):
        self.assertEqual(design_colour.flatten("#12abEF", "#000000"), "#12abEF")
        self.assertEqual(design_colour.flatten("#fA0", "#000000"), "#ffAA00")

    def test_composites_a_translucent_colour_over_the_ground(self):
        self.assertEqual(design_colour.flatten("#0008", "#FFFFFF"), "#777777")
        self.assertEqual(design_colour.flatten("#123456FF", "#FFFFFF"), "#123456")
        self.assertEqual(design_colour.flatten("#12345600", "#ABCDEF"), "#ABCDEF")

    def test_refuses_anything_but_a_hex_colour(self):
        with self.assertRaisesRegex(ValueError, "'#1234567' is not a #RGB"):
            design_colour.flatten("#1234567", "#FFFFFF")
