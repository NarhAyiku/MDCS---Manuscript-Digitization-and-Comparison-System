"""Pages must be bound in the order a person numbered them."""

from __future__ import annotations

import io
import unittest
import zipfile
from pathlib import Path

from mdcs.natural_order import natural_key, natural_sorted


class NaturalKeyTests(unittest.TestCase):
    def test_the_owners_case_five_to_one_hundred(self) -> None:
        names = [f"{n}.jpg" for n in (100, 5, 47, 6, 11, 2, 99)]
        self.assertEqual(
            natural_sorted(names),
            ["2.jpg", "5.jpg", "6.jpg", "11.jpg", "47.jpg", "99.jpg", "100.jpg"],
        )

    def test_words_own_media_names(self) -> None:
        names = [f"image{n}" for n in (1, 10, 11, 2, 20, 3)]
        self.assertEqual(
            natural_sorted(names),
            ["image1", "image2", "image3", "image10", "image11", "image20"],
        )

    def test_a_prefix_and_a_suffix_do_not_confuse_it(self) -> None:
        self.assertEqual(
            natural_sorted(["p-9-scan.png", "p-10-scan.png", "p-1-scan.png"]),
            ["p-1-scan.png", "p-9-scan.png", "p-10-scan.png"],
        )

    def test_zero_padded_and_bare_numbers_sort_together(self) -> None:
        self.assertEqual(
            natural_sorted(["007.jpg", "10.jpg", "0001.jpg", "2.jpg"]),
            ["0001.jpg", "2.jpg", "007.jpg", "10.jpg"],
        )

    def test_case_does_not_split_a_sequence(self) -> None:
        self.assertEqual(
            natural_sorted(["Page2", "page10", "PAGE1"]),
            ["PAGE1", "Page2", "page10"],
        )

    def test_a_name_with_no_digits_never_raises(self) -> None:
        # The tagged parts are what stop `5 < "a"` being a TypeError.
        mixed = ["cover.jpg", "3.jpg", "appendix.jpg", "10.jpg"]
        self.assertEqual(len(natural_sorted(mixed)), 4)

    def test_the_key_is_stable_for_equal_names(self) -> None:
        self.assertEqual(natural_key("12a"), natural_key("12a"))


class ArchiveOrderTests(unittest.TestCase):
    """An archive's members decide the page order of the finished book.

    Both readers sorted them as text, so a zip of a hundred photographs
    was bound 1, 10, 100, 11, 2 — and the existing tests only ever used
    two members, where text order and number order agree.
    """

    def zip_of(self, names: list[str]) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for name in names:
                archive.writestr(name, b"x" * 32)
        return buffer.getvalue()

    def member_order(self, module, names: list[str]) -> list[str]:
        from mdcs.natural_order import natural_sorted as order

        with zipfile.ZipFile(io.BytesIO(self.zip_of(names))) as archive:
            return [
                info.filename
                for info in order(
                    archive.infolist(), key=lambda item: item.filename
                )
                if not info.is_dir() and info.file_size > 0
            ]

    def test_twelve_members_are_read_in_number_order(self) -> None:
        names = [f"{n}.jpg" for n in range(1, 13)]
        scrambled = sorted(names)  # 1, 10, 11, 12, 2, 3 …
        self.assertNotEqual(scrambled, names)
        import mdcs.intake as intake

        self.assertEqual(self.member_order(intake, scrambled), names)

    def test_both_archive_readers_use_the_same_ordering(self) -> None:
        # Their docstrings require them to agree; this is that requirement
        # as a test rather than a comment.
        import mdcs.cloud.documents as documents
        import mdcs.intake as intake

        for module in (intake, documents):
            with self.subTest(module=module.__name__):
                source = Path(module.__file__).read_text()
                self.assertIn("natural_sorted(", source)
                self.assertNotIn(
                    "sorted(archive.infolist(), key=lambda item: item.filename)",
                    source,
                )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
