"""A cloud book takes its name from its own title page (EL-145).

What the owner asked for: the files download under the book's actual
name, read from the photographs, so nobody has to rename them and risk
getting a part wrong. Three things are checked here against the fakes:
a blank title is replaced by the title page's name without being asked;
a typed title is kept and the title page's name offered beside it, one
click to adopt; and the Word and PDF files carry the name in their own
properties.
"""

from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_cloud_publication_gate import GateCase  # noqa: E402

from mdcs.cloud import db as cloud_db  # noqa: E402
from mdcs.cloud import store_adapter, tasks  # noqa: E402
from mdcs.layout import BoundingBox, LayoutBlock, LayoutDocument  # noqa: E402
from mdcs.vlm import VLM_PROMPT_VERSION  # noqa: E402
from mdcs.pages import cloud_pipeline  # noqa: E402

DISPLAY_TITLE = "Gyandoh & Griffiths’ Sourcebook of the Constitutional Law of Ghana"
FULL_NAME = f"{DISPLAY_TITLE} — Second Edition — Volume Two, Part II"
EDITORS = "Kofi Kumado and S. O. Gyandoh Jr."


def _block(identifier: str, order: int, text: str, height: float, *, kind="page_header", role="title") -> LayoutBlock:
    return LayoutBlock(
        id=identifier,
        kind=kind,
        order=order,
        text=text,
        role=role,
        bounding_box=BoundingBox(x=0.3, y=0.1 + order * 0.1, width=0.4, height=height),
    )


def title_page_document(page_id: str) -> LayoutDocument:
    """Sheet 1 of the real Part II book, shortened: every line was filed
    as ``page_header title``; the box heights tell them apart."""
    return LayoutDocument(
        page_id=page_id,
        source_sha256="0" * 64,
        extraction_id=f"extraction-{page_id}",
        provider="openai",
        model="gpt-5.6-terra",
        created_at="2026-08-30T00:00:00+00:00",
        prompt_version=VLM_PROMPT_VERSION,
        blocks=[
            _block("t", 0, "GYANDOH & GRIFFITHS’\nSOURCEBOOK OF THE\nCONSTITUTIONAL LAW OF GHANA", 0.075),
            _block("e", 1, "Second Edition", 0.018),
            _block("v", 2, "Volume Two (Part II)", 0.018),
            _block("c", 3, "Edited by\nKofi Kumado and S. O. Gyandoh Jr.", 0.036),
            _block("k", 4, "This book may be cited as\n2 G & G 739 (2d)", 0.035),
            _block("p", 5, "BLACK MASK LTD, 2010", 0.019),
        ],
    )


class NamedBookCase(GateCase):
    def setUp(self) -> None:
        super().setUp()
        self.tasks_patch = patch.object(tasks, "db", self.database)
        self.tasks_patch.start()

    def tearDown(self) -> None:
        self.tasks_patch.stop()
        super().tearDown()

    def a_titled_book(self, *, typed: str = "", status: str = "complete") -> str:
        """A read book whose first sheet is the Part II title page."""
        book_id = self.database.create_book(title=typed)
        self.database.create_page_stubs(
            book_id,
            [
                cloud_db.PageStub(page_number=n, source_key="k", source_index=n - 1)
                for n in (1, 2, 3)
            ],
        )
        documents = {
            1: title_page_document(f"{book_id}-p00001"),
            2: LayoutDocument(
                page_id=f"{book_id}-p00002",
                source_sha256="0" * 64,
                extraction_id="extraction-2",
                provider="openai",
                model="gpt-5.6-terra",
                created_at="2026-08-30T00:00:00+00:00",
                prompt_version=VLM_PROMPT_VERSION,
                blocks=[LayoutBlock(id="b2", kind="body_paragraph", order=0, text="The text of the book begins here and runs on.")],
            ),
            3: LayoutDocument(
                page_id=f"{book_id}-p00003",
                source_sha256="0" * 64,
                extraction_id="extraction-3",
                provider="openai",
                model="gpt-5.6-terra",
                created_at="2026-08-30T00:00:00+00:00",
                prompt_version=VLM_PROMPT_VERSION,
                blocks=[LayoutBlock(id="b3", kind="body_paragraph", order=0, text="It carries on to the end of the sheet.")],
            ),
        }
        for n, document in documents.items():
            text = "\n".join(block.text for block in document.blocks)
            self.database.write_page_result(
                book_id=book_id,
                page_number=n,
                text=text,
                document=document.model_dump(mode="json"),
                provider="openai",
                model="gpt-5.6-terra",
                word_count=len(text.split()),
                unclear_count=0,
            )
        self.database.set_book_status(book_id, status, total_pages=3)
        return book_id

    def title_of(self, book_id: str) -> str:
        return str(self.database.get_book(book_id)["title"])


class BlankTitleTests(NamedBookCase):
    def test_a_blank_title_is_replaced_when_the_book_finishes(self) -> None:
        book_id = self.a_titled_book(status="reading")
        self.assertEqual(self.title_of(book_id), "Untitled book")
        self.assertEqual(tasks.finish_book(book_id), "complete")
        self.assertEqual(self.title_of(book_id), FULL_NAME)
        self.assertEqual(self.database.detected_title(book_id), FULL_NAME)

    def test_a_book_finished_before_this_existed_names_itself_on_opening(self) -> None:
        book_id = self.a_titled_book()
        app = self.open(book_id)
        self.assertEqual(self.title_of(book_id), FULL_NAME)
        self.assertIn(FULL_NAME, " ".join(m.value for m in app.markdown))
        # Nothing to offer: the book already has its own name.
        self.assertNotIn(
            cloud_pipeline.USE_DETECTED_NAME, [button.label for button in app.button]
        )

    def test_the_files_download_under_the_books_own_name(self) -> None:
        book_id = self.a_titled_book()
        app = self.open(book_id)
        self.assertEqual(
            self.names_offered(lambda: self.prepare(app)),
            [f"{FULL_NAME}-draft.docx", f"{FULL_NAME}-draft.pdf"],
        )
        self.assertEqual(
            self.names_offered(lambda: self.sign_off(app, book_id)),
            [f"{FULL_NAME}.docx", f"{FULL_NAME}.pdf"],
        )


class TypedTitleTests(NamedBookCase):
    def test_a_typed_title_is_kept_and_the_books_own_name_offered(self) -> None:
        book_id = self.a_titled_book(typed="Kasa Bi")
        self.assertEqual(tasks.finish_book(book_id), "complete")
        self.assertEqual(self.title_of(book_id), "Kasa Bi")
        self.assertEqual(self.database.detected_title(book_id), FULL_NAME)

        app = self.open(book_id)
        self.assertIn(FULL_NAME, " ".join(box.value for box in app.info))
        self.assertEqual(
            self.names_offered(lambda: self.prepare(app)),
            ["Kasa Bi-draft.docx", "Kasa Bi-draft.pdf"],
        )
        # One click adopts the name; the next download is called by it.
        app.button(key=f"cloud_use_detected_name_{book_id}").click().run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(self.title_of(book_id), FULL_NAME)
        self.assertEqual(app.info, [] if not hasattr(app, "info") else list(app.info))
        self.assertEqual(
            self.names_offered(lambda: self.prepare(app)),
            [f"{FULL_NAME}-draft.docx", f"{FULL_NAME}-draft.pdf"],
        )

    def test_a_book_with_no_title_page_keeps_the_typed_name_quietly(self) -> None:
        book_id = self.a_book()  # "Kasa Bi", body paragraphs only
        app = self.open(book_id)
        self.assertEqual(self.title_of(book_id), "Kasa Bi")
        self.assertEqual(self.database.detected_title(book_id), "")
        self.assertNotIn(
            cloud_pipeline.USE_DETECTED_NAME, [button.label for button in app.button]
        )


class ExportTitleTests(NamedBookCase):
    def test_export_title_rules(self) -> None:
        book_id = self.a_titled_book(typed="Kasa Bi")
        with store_adapter.load_cloud_book(book_id) as store:
            draft = store_adapter.book_draft(store)
            self.assertEqual(store_adapter.export_title(store, draft), "Kasa Bi")
            store.book_title = "Untitled book"
            self.assertEqual(store_adapter.export_title(store, draft), FULL_NAME)
            store.book_title = FULL_NAME
            self.assertEqual(store_adapter.export_title(store, draft), FULL_NAME)
        # Inside the files the printed title governs whatever was typed.
        self.assertEqual(draft.display_title, DISPLAY_TITLE)
        self.assertEqual(draft.author, EDITORS)

    def test_word_and_pdf_properties_carry_the_identity(self) -> None:
        import fitz
        from docx import Document

        book_id = self.a_titled_book()
        files = store_adapter.cloud_book_exports(book_id)
        self.assertEqual(files.title, FULL_NAME)
        properties = Document(io.BytesIO(files.docx)).core_properties
        self.assertEqual(properties.title, DISPLAY_TITLE)
        self.assertEqual(properties.author, EDITORS)
        self.assertEqual(properties.subject, FULL_NAME)
        with fitz.open(stream=files.pdf, filetype="pdf") as pdf:
            self.assertEqual(pdf.metadata["title"], DISPLAY_TITLE)
            self.assertEqual(pdf.metadata["author"], EDITORS)
            self.assertIn(FULL_NAME, pdf.metadata["subject"])


if __name__ == "__main__":
    unittest.main()
