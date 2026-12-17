"""tools/fonts-check, on fonts directories built for each case."""

import command_line
import font_sums
import temp_tree
import tools_loader

fonts_check = tools_loader.load("fonts-check")

FILES = {"A-OFL.txt": b"licence\n", "A-Regular.ttf": b"\x00\x01\x00\x00regular"}


class FontsCheckTest(temp_tree.TempTreeTestCase):
    def fonts(self, name: str) -> str:
        """Directory NAME, holding FILES and their SHA256SUMS."""
        for file, content in FILES.items():
            self.write(f"{name}/{file}", content)
        self.write(f"{name}/SHA256SUMS", font_sums.sums(FILES))
        return str(self.root / name)

    def test_passes_where_each_directory_matches(self):
        self.assertEqual(
            command_line.run_main(fonts_check.main, self.fonts("a"), self.fonts("b")),
            (0, ""),
        )

    def test_names_each_problem_with_its_directory(self):
        a = self.fonts("a")
        b = self.fonts("b")
        self.write("b/A-Regular.ttf", "version https://git-lfs.github.com/spec/v1\n")
        self.write("b/A-Bold.ttf", b"\x00\x01\x00\x00bold")
        status, output = command_line.run_main(fonts_check.main, a, b)
        self.assertEqual(status, 1)
        self.assertEqual(
            output,
            f"fonts-check: {b}: A-Regular.ttf: FAILED\n"
            f"fonts-check: {b}: A-Bold.ttf: not in SHA256SUMS\n",
        )

    def test_refuses_no_directory(self):
        command_line.usage_error(self, fonts_check.main, "fonts-check")
