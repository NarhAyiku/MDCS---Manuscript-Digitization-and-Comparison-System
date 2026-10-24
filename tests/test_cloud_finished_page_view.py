"""The finished page beside its photograph, in the viewer itself (EL-160).

What the owner asked for, in their words: "as it's seen on the page, we
should see on the side where the book has been copied and written down in
the application — the italics, how (i)–(iv) fit under the paragraph, the
page numbering, the titles — so the book looks good even on the website
before we decide to print it out." And: "the dropdown should be automatic"
— the page being looked at is the page being judged.

So under a finished book whose book-ready PDF is in hand, the right-hand
side of the viewer is the page as the exporter set it, rendered from that
PDF, with its fidelity score beneath and "Correct this page" opening the
editor below the picture. The fidelity section keeps its one-line summary
and turns its flagged pages into buttons that move the viewer; its own
dropdown and side-by-side are gone.

These tests drive the page with ``AppTest`` over the two cloud fakes, as
``tests/test_cloud_prepared_on_completion.py`` does, and the PDF is a real
one built by the exporter from two read sheets. Nothing here talks to a
provider, a database, a bucket or Modal.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_cloud_prepared_on_completion import a_read_book  # noqa: E402
from test_cloud_publication_gate import GateCase  # noqa: E402

from mdcs import fidelity  # noqa: E402
from mdcs.cloud import ingest, progress_view, store_adapter  # noqa: E402
from mdcs.pages import cloud_pipeline  # noqa: E402

FINISHED_CAPTION = "The finished page"


def finished_images(app: AppTest) -> list:
    """The images the viewer drew from the PDF, by their caption."""
    return [
        image
        for image in app.get("image")
        if image.proto.imgs and image.proto.imgs[0].caption == FINISHED_CAPTION
    ]


def plain_text_boxes(app: AppTest, book_id: str, sheet: int) -> list:
    """The read-only text box the viewer shows when there is no finished page."""
    return [
        box for box in app.text_area if box.key == f"cloud_page_text_{book_id}_{sheet}"
    ]


def editor_boxes(app: AppTest) -> list:
    return [box for box in app.text_area if str(box.key).startswith("cloud_block_")]


def captions(app: AppTest) -> str:
    return " ".join(caption.value for caption in app.caption)


class FinishedPageViewCase(GateCase):
    """A configured deployment with the workers stubbed, as PageTests has."""

    def setUp(self) -> None:
        super().setUp()
        self.spawned: list[str] = []
        self.extra = [
            patch.object(ingest, "modal_configured", lambda: True),
            patch.object(
                ingest,
                "start_preparation",
                lambda book_id: (self.spawned.append(book_id), "modal")[1],
            ),
        ]
        for patcher in self.extra:
            patcher.start()

    def tearDown(self) -> None:
        for patcher in reversed(self.extra):
            patcher.stop()
        super().tearDown()

    def a_prepared_book(self, pages: int = 2) -> str:
        book_id = a_read_book(self.database, self.store, pages=pages)
        store_adapter.prepare_and_store(book_id)
        self.assertEqual(sorted(self.database.page_fidelity(book_id)), list(range(1, pages + 1)))
        return book_id


class FinishedPageTests(FinishedPageViewCase):
    def test_the_finished_page_is_shown_instead_of_the_text(self) -> None:
        book_id = self.a_prepared_book()
        with patch.object(fidelity, "render_pdf_page", wraps=fidelity.render_pdf_page) as render:
            app = self.open(book_id)
        # One rendering, of the sheet on screen; the neighbours are not
        # rendered ahead, because a rendering is done on the draw and would
        # add its cost to every page turn.
        self.assertEqual(render.call_count, 1)
        # The sheet on screen is sheet 1, which the exporter set after the
        # front matter; the worker's score row says which PDF page that is.
        self.assertEqual(
            render.call_args.args[1],
            self.database.page_fidelity(book_id)[1]["pdf_page"],
        )
        shown = finished_images(app)
        self.assertEqual(len(shown), 1)
        # Rendered bytes, served by Streamlit's media store — not a signed
        # URL to the bucket, which is what the photograph beside it is.
        url = shown[0].proto.imgs[0].url
        self.assertIn("/media/", url, url)
        self.assertFalse(url.startswith("https://storage.invalid/"), url)
        photographs = [
            image
            for image in app.get("image")
            if image.proto.imgs and image.proto.imgs[0].url.startswith("https://storage.invalid/")
        ]
        self.assertEqual(len(photographs), 1)
        self.assertEqual(plain_text_boxes(app, book_id, 1), [])
        # The score the worker wrote, beneath the picture.
        self.assertIn("of 100", captions(app))
        self.assertIn(
            f"cloud_page_edit_{book_id}_1", [button.key for button in app.button]
        )

    def test_correcting_opens_the_editor_below_the_picture(self) -> None:
        book_id = self.a_prepared_book()
        app = self.open(book_id)
        app.button(key=f"cloud_page_edit_{book_id}_1").click().run()
        self.assertEqual(list(app.exception), [])
        # The picture stays; the editor's boxes appear with it.
        self.assertEqual(len(finished_images(app)), 1)
        self.assertTrue(editor_boxes(app))
        self.assertEqual(plain_text_boxes(app, book_id, 1), [])

    def test_a_sheet_the_pdf_does_not_have_shows_the_text_and_says_why(self) -> None:
        book_id = self.a_prepared_book()
        # Take sheet 2 out of the stored page map, as a repeat set aside or a
        # page with no reading would be: the PDF has no page for it.
        record = self.database.prepared_record(book_id)
        self.assertTrue(record and record.get("map_key"))
        held = json.loads(self.store.get_bytes(record["map_key"]))
        held["pdf_pages"].pop(f"{book_id}-p00002")
        self.store.put(record["map_key"], json.dumps(held).encode("utf-8"))

        app = self.open(book_id)
        self.assertEqual(len(finished_images(app)), 1)
        app.button(key=f"cloud_page_forward_{book_id}").click().run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(finished_images(app), [])
        self.assertEqual(len(plain_text_boxes(app, book_id, 2)), 1)
        self.assertIn("not in the finished book", captions(app))

    def test_a_book_without_prepared_files_shows_the_text_and_the_promise(self) -> None:
        book_id = a_read_book(self.database, self.store)
        with patch.object(fidelity, "render_pdf_page") as render:
            app = self.open(book_id)
        render.assert_not_called()
        self.assertEqual(finished_images(app), [])
        self.assertEqual(len(plain_text_boxes(app, book_id, 1)), 1)
        self.assertIn("once the book-ready files are prepared", captions(app))

    def test_a_book_still_reading_is_the_strip_it_was(self) -> None:
        book_id = self.a_book(status="reading")
        with patch.object(fidelity, "render_pdf_page") as render:
            app = self.open(book_id)
        render.assert_not_called()
        self.assertEqual(finished_images(app), [])
        self.assertNotIn("book-ready files are prepared", captions(app))
        self.assertNotIn("not in the finished book", captions(app))

    def test_one_rendering_serves_every_draw(self) -> None:
        book_id = self.a_prepared_book()
        with patch.object(fidelity, "render_pdf_page", wraps=fidelity.render_pdf_page) as render:
            app = self.open(book_id)
            app.run()
            app.run()
            self.assertEqual(render.call_count, 1)
            # Turn forward and back: the second page is rendered once, the
            # first is served from the session.
            app.button(key=f"cloud_page_forward_{book_id}").click().run()
            app.button(key=f"cloud_page_back_{book_id}").click().run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(render.call_count, 2)
        # One renderer and one cache, in the viewer; the page keeps none.
        self.assertFalse(hasattr(cloud_pipeline, "_finished_page_png"))
        self.assertTrue(callable(progress_view.finished_page_png))


class FidelitySummaryTests(FinishedPageViewCase):
    def test_the_section_has_no_dropdown_and_its_flagged_page_turns_the_viewer(self) -> None:
        book_id = self.a_prepared_book()
        # Whatever the tiny photographs scored: sheet 1 is fine, sheet 2 is
        # below the line.
        self.database.pages[(book_id, 1)]["fidelity"]["score"] = 95
        self.database.pages[(book_id, 2)]["fidelity"]["score"] = 40
        app = self.open(book_id)
        self.assertEqual(
            [box for box in app.selectbox if box.key == "cloud_fidelity_page"], []
        )
        self.assertIn("1 below", captions(app))
        self.assertEqual(app.session_state[f"cloud_page_choice_{book_id}"], 1)
        app.button(key=f"cloud_fidelity_go_{book_id}_2").click().run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.session_state[f"cloud_page_choice_{book_id}"], 2)
        self.assertIn("2 of 2", " ".join(m.value for m in app.markdown))
        # The viewer's score line is sheet 2's.
        self.assertIn("40 of 100", captions(app))

    def test_a_clean_book_offers_no_jump_buttons(self) -> None:
        book_id = self.a_prepared_book()
        for number in (1, 2):
            self.database.pages[(book_id, number)]["fidelity"]["score"] = 95
        app = self.open(book_id)
        self.assertEqual(
            [b for b in app.button if str(b.key).startswith("cloud_fidelity_go_")], []
        )


class StaleAfterCorrectionTests(FinishedPageViewCase):
    def test_the_old_page_stays_with_a_caption_until_the_new_copy_arrives(self) -> None:
        book_id = self.a_prepared_book()
        app = self.open(book_id)
        self.assertEqual(len(finished_images(app)), 1)
        self.assertNotIn("prepared before your correction", captions(app))

        app.button(key=f"cloud_page_edit_{book_id}_1").click().run()
        box = editor_boxes(app)[0]
        box.set_value("Corrected wording for the first sheet.")
        app.button(key=f"cloud_page_save_{book_id}_1").click().run()
        self.assertEqual(list(app.exception), [])

        # The correction dropped the session's prepared files and asked the
        # workers for one rebuild; the viewer goes on showing the page from
        # the copy it had, and says which copy that is.
        self.assertEqual(self.spawned, [book_id])
        self.assertNotIn(cloud_pipeline._PREPARED_BOOK, app.session_state)
        self.assertEqual(len(finished_images(app)), 1)
        self.assertIn("prepared before your correction", captions(app))
        self.assertIn("being prepared", " ".join(info.value for info in app.info))

    def a_fresh_browser_on_a_book_corrected_elsewhere(self) -> tuple[str, AppTest]:
        book_id = self.a_prepared_book()
        app = AppTest.from_function(
            __import__("test_cloud_pipeline_page").page_script, default_timeout=60
        )
        app.session_state["cloud_open_book_id"] = book_id
        # Make the stored record stale before the first draw, as a correction
        # saved in another browser would.
        from test_cloud_prepared_on_completion import correct

        correct(self.database, book_id)
        return book_id, app

    def test_without_the_old_copy_in_the_session_it_is_fetched_once_and_shown_stale(
        self,
    ) -> None:
        # EL-182: a browser that never held the PDF fetches the workers' last
        # copy once — the PDF and its map, not the Word file — and shows the
        # finished page with the line saying which copy it is, instead of
        # the text and the promise.
        book_id, app = self.a_fresh_browser_on_a_book_corrected_elsewhere()
        with patch.object(
            store_adapter, "stored_prepared_files", wraps=store_adapter.stored_prepared_files
        ) as fetched, patch.object(
            fidelity, "render_pdf_page", wraps=fidelity.render_pdf_page
        ) as render:
            app.run()
            self.assertEqual(list(app.exception), [])
            self.assertEqual(fetched.call_count, 1)
            self.assertIsNone(fetched.call_args.args[0].get("docx_key"))
            self.assertEqual(render.call_count, 1)
            self.assertEqual(len(finished_images(app)), 1)
            self.assertEqual(plain_text_boxes(app, book_id, 1), [])
            self.assertIn("prepared before your correction", captions(app))
            self.assertNotIn("once the book-ready files are prepared", captions(app))
            # The worker's score is still under the picture.
            self.assertIn("of 100", captions(app))
            # The session is not offered the stale files to download, and the
            # workers were asked for the rebuild as before.
            self.assertNotIn(cloud_pipeline._PREPARED_BOOK, app.session_state)
            self.assertEqual(self.spawned, [book_id])
            app.run()
            self.assertEqual(list(app.exception), [])
        # Fetched once for the session, rendered once for the sheet.
        self.assertEqual(fetched.call_count, 1)
        self.assertEqual(render.call_count, 1)
        self.assertEqual(len(finished_images(app)), 1)

    def test_a_stale_copy_gone_from_the_bucket_shows_the_text_and_is_not_asked_for_again(
        self,
    ) -> None:
        book_id, app = self.a_fresh_browser_on_a_book_corrected_elsewhere()
        record = self.database.prepared_record(book_id)
        self.store.contents.pop(record["pdf_key"])
        with patch.object(
            store_adapter, "stored_prepared_files", wraps=store_adapter.stored_prepared_files
        ) as fetched, patch.object(fidelity, "render_pdf_page") as render:
            app.run()
            self.assertEqual(list(app.exception), [])
            app.run()
            self.assertEqual(list(app.exception), [])
        render.assert_not_called()
        self.assertEqual(fetched.call_count, 1)
        self.assertEqual(finished_images(app), [])
        self.assertEqual(len(plain_text_boxes(app, book_id, 1)), 1)
        self.assertIn("once the book-ready files are prepared", captions(app))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
