"""The storage boundary between the two MDCS products.

Filtering batch lists in the UI keeps the two products looking separate.
These tests cover the layer underneath: that the store itself refuses to let
one product open or delete the other's batch, and that each product keeps
its own open batch. UI filtering can be forgotten in one place; a guard in
the store cannot.
"""

from __future__ import annotations

import tempfile
import unittest

from mdcs.core import (
    PRODUCT_EBOOK,
    PRODUCT_MANUSCRIPT,
    ProjectDataError,
    ProjectStore,
    batch_product,
    safe_batch_description,
)

BOOK_KIND = "complete_book"


class ProductSeparationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.store = ProjectStore(self.directory.name)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_a_batch_belongs_to_exactly_one_product(self) -> None:
        self.assertEqual(batch_product({}), PRODUCT_MANUSCRIPT)
        self.assertEqual(
            batch_product({"kind": "scattered"}), PRODUCT_MANUSCRIPT
        )
        self.assertEqual(
            batch_product({"kind": BOOK_KIND}), PRODUCT_EBOOK
        )

    def test_each_product_lists_only_its_own_batches(self) -> None:
        book = self.store.create_batch("A book", kind=BOOK_KIND)
        scattered = self.store.create_batch("Loose sheets", kind="scattered")

        manuscript_ids = {
            batch["id"]
            for batch in self.store.batches_for_product(PRODUCT_MANUSCRIPT)
        }
        ebook_ids = {
            batch["id"]
            for batch in self.store.batches_for_product(PRODUCT_EBOOK)
        }
        self.assertEqual(ebook_ids, {book["id"]})
        self.assertIn(scattered["id"], manuscript_ids)
        self.assertNotIn(book["id"], manuscript_ids)
        self.assertFalse(manuscript_ids & ebook_ids)

    def test_one_product_cannot_open_the_others_batch(self) -> None:
        book = self.store.create_batch("A book", kind=BOOK_KIND)
        with self.assertRaises(ProjectDataError):
            self.store.select_batch_for_product(
                PRODUCT_MANUSCRIPT, book["id"]
            )
        with self.assertRaises(ProjectDataError):
            self.store.select_batch_for_product(PRODUCT_EBOOK, "batch-0001")
        with self.assertRaises(ValueError):
            self.store.select_batch_for_product("something-else", book["id"])
        with self.assertRaises(KeyError):
            self.store.select_batch_for_product(PRODUCT_EBOOK, "batch-9999")

    def test_one_product_cannot_delete_the_others_batch(self) -> None:
        book = self.store.create_batch("A book", kind=BOOK_KIND)
        with self.assertRaises(ProjectDataError):
            self.store.delete_batch(book["id"], product=PRODUCT_MANUSCRIPT)
        self.assertIn(
            book["id"], {batch["id"] for batch in self.store.batches()}
        )
        # Its own product may delete it, and nothing is erased.
        summary = self.store.delete_batch(book["id"], product=PRODUCT_EBOOK)
        self.assertEqual(summary["batch"]["id"], book["id"])
        self.assertNotIn(
            book["id"], {batch["id"] for batch in self.store.batches()}
        )

    def test_opening_one_products_batch_leaves_the_others_alone(self) -> None:
        second = self.store.create_batch("Second manuscript")
        self.store.select_batch_for_product(PRODUCT_MANUSCRIPT, second["id"])
        book = self.store.create_batch("A book", kind=BOOK_KIND)
        self.store.select_batch_for_product(PRODUCT_EBOOK, book["id"])

        self.assertEqual(
            self.store.active_batch_id_for_product(PRODUCT_MANUSCRIPT),
            second["id"],
        )
        self.assertEqual(
            self.store.active_batch_id_for_product(PRODUCT_EBOOK),
            book["id"],
        )

    def test_deleting_the_open_batch_moves_only_its_own_pointer(self) -> None:
        second = self.store.create_batch("Second manuscript")
        self.store.select_batch_for_product(PRODUCT_MANUSCRIPT, second["id"])
        book = self.store.create_batch("A book", kind=BOOK_KIND)
        self.store.select_batch_for_product(PRODUCT_EBOOK, book["id"])

        self.store.delete_batch(book["id"], product=PRODUCT_EBOOK)
        self.assertEqual(
            self.store.active_batch_id_for_product(PRODUCT_MANUSCRIPT),
            second["id"],
        )
        self.assertIsNone(
            self.store.active_batch_id_for_product(PRODUCT_EBOOK)
        )

    def test_a_pointer_to_a_missing_batch_is_dropped_not_fatal(self) -> None:
        """A hand-edited or older manifest must still load."""
        manifest = self.store.load_manifest()
        manifest["active_batch_by_product"] = {
            PRODUCT_MANUSCRIPT: "batch-9999",
            PRODUCT_EBOOK: "batch-0001",  # exists, but is a manuscript batch
            "not-a-product": "batch-0001",
        }
        self.store._save_manifest(manifest)
        reloaded = self.store.load_manifest()
        self.assertEqual(reloaded["active_batch_by_product"], {})
        # Falls back to the product's first batch rather than failing.
        self.assertEqual(
            self.store.active_batch_id_for_product(PRODUCT_MANUSCRIPT),
            "batch-0001",
        )
        self.assertIsNone(
            self.store.active_batch_id_for_product(PRODUCT_EBOOK)
        )


class BatchDescriptionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.store = ProjectStore(self.directory.name)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_a_description_keeps_its_prose_and_drops_control_characters(
        self,
    ) -> None:
        self.assertEqual(
            safe_batch_description("  Twi hymnal, 1932 — pp. 1-214.  "),
            "Twi hymnal, 1932 — pp. 1-214.",
        )
        self.assertEqual(safe_batch_description("a\x00b"), "ab")
        self.assertEqual(safe_batch_description("a\n\n\n\n\nb"), "a\n\nb")
        self.assertEqual(len(safe_batch_description("x" * 900)), 400)

    def test_a_description_survives_a_save_and_reload(self) -> None:
        batch = self.store.create_batch(
            "Hymnal", description="Twi hymnal, 1932 printing."
        )
        self.assertEqual(batch["description"], "Twi hymnal, 1932 printing.")
        reloaded = next(
            item
            for item in self.store.batches()
            if item["id"] == batch["id"]
        )
        self.assertEqual(
            reloaded["description"], "Twi hymnal, 1932 printing."
        )

    def test_a_batch_can_be_renamed_and_redescribed(self) -> None:
        batch = self.store.create_batch("Working name")
        updated = self.store.update_batch(
            batch["id"],
            name="Kwabena's hymnal",
            description="Cover to page 214, photographed 12 August.",
        )
        self.assertEqual(updated["name"], "Kwabena's hymnal")
        self.assertEqual(
            updated["description"],
            "Cover to page 214, photographed 12 August.",
        )
        # An empty description clears it; a blank name is refused.
        cleared = self.store.update_batch(batch["id"], description="   ")
        self.assertNotIn("description", cleared)
        with self.assertRaises(ProjectDataError):
            self.store.update_batch(batch["id"], name="   ")
        with self.assertRaises(KeyError):
            self.store.update_batch("batch-9999", name="x")

    def test_editing_a_batch_never_changes_which_product_owns_it(
        self,
    ) -> None:
        book = self.store.create_batch("A book", kind=BOOK_KIND)
        self.store.update_batch(book["id"], name="Renamed", description="x")
        reloaded = next(
            item for item in self.store.batches() if item["id"] == book["id"]
        )
        self.assertEqual(batch_product(reloaded), PRODUCT_EBOOK)

    def test_an_invalid_stored_description_is_reported_not_silently_kept(
        self,
    ) -> None:
        manifest = self.store.load_manifest()
        manifest["batches"][0]["description"] = 12
        with self.assertRaises(ProjectDataError):
            self.store._save_manifest(manifest)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
