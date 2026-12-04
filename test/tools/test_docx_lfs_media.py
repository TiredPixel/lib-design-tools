"""tools/docx-lfs-media, which tools/docx-render runs on each document it renders."""

import command_line
import temp_tree
import tools_loader
from docx_fixture import LFS, LOGO, zipped

lfs_media = tools_loader.load("docx-lfs-media")

DOCUMENT = {"word/document.xml": "<w:document/>"}


class TestMain(temp_tree.TempTreeTestCase):
    def check(self, parts, *arguments):
        path = self.write("Guide.docx", zipped(parts))
        return command_line.run_main(
            lfs_media.main, *arguments, str(path), "docs/Guide.md"
        )

    def test_passes_a_docx_whose_images_are_the_files_themselves(self):
        for case, content in {
            "png": LOGO,
            "empty": b"",
            "shorter than a pointer": b"version https://git-lfs",
        }.items():
            with self.subTest(case):
                parts = {**DOCUMENT, "word/media/a.png": content}
                self.assertEqual(self.check(parts), (0, ""))

    def test_passes_a_docx_with_no_images(self):
        self.assertEqual(self.check(DOCUMENT), (0, ""))

    def test_reads_only_word_media(self):
        self.assertEqual(self.check({**DOCUMENT, "word/a.png": LFS}), (0, ""))

    def test_refuses_each_image_that_is_a_pointer(self):
        parts = {
            **DOCUMENT,
            "word/media/rId20.png": LOGO,
            "word/media/rId21.png": LFS,
            "word/media/rId22.png": LFS,
        }
        self.assertEqual(
            self.check(parts),
            (
                1,
                "".join(
                    f"docx-lfs-media: docs/Guide.md: word/media/{entry}.png is a "
                    "git-lfs pointer, not the image; run git lfs pull in the "
                    "repository that owns it\n"
                    for entry in ("rId21", "rId22")
                ),
            ),
        )

    def test_reports_under_the_name_given(self):
        parts = {**DOCUMENT, "word/media/a.png": LFS}
        message = (
            "docx-render: docs/Guide.md: word/media/a.png is a git-lfs pointer, "
            "not the image; run git lfs pull in the repository that owns it\n"
        )
        self.assertEqual(self.check(parts, "--prog=docx-render", "--"), (1, message))

    def test_no_source_is_a_usage_error(self):
        self.assertIn(
            "required: SOURCE",
            command_line.usage_error(self, lfs_media.main, "docx-lfs-media", "a.docx"),
        )
