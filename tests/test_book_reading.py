"""Tests for the on-device, resumable book (reference) reading."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from mdcs.book_reading import (
    book_read_progress,
    clear_book_files,
    list_book_uploads,
    load_book_manifest,
    prepare_book_pages,
    read_book,
    save_book_uploads,
)
from mdcs.core import ProjectStore


def _png_bytes(color: str = "white") -> bytes:
    import io

    buffer = io.BytesIO()
    Image.new("RGB", (60, 40), color).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture()
def store(tmp_path: Path) -> ProjectStore:
    return ProjectStore(tmp_path / "project")


def _reader_returning(text: str):
    def reader(image_path, work_dir, language):
        return f"{text} {image_path.stem}", "local_apple_vision"

    return reader


def test_uploads_are_saved_on_disk_and_listed_in_name_order(store):
    save_book_uploads(
        store,
        [("b_second.png", _png_bytes()), ("a_first.png", _png_bytes())],
    )
    names = [path.name for path in list_book_uploads(store)]
    assert names == ["a_first.png", "b_second.png"]
    # Saving a new set replaces the old one entirely.
    save_book_uploads(store, [("only.png", _png_bytes())])
    assert [path.name for path in list_book_uploads(store)] == ["only.png"]


def test_read_book_combines_text_files_and_pages_in_name_order(store):
    save_book_uploads(
        store,
        [
            ("a_intro.txt", "Opening words.".encode("utf-8")),
            ("b_page.png", _png_bytes()),
            ("c_page.png", _png_bytes("gray")),
        ],
    )
    outcome = read_book(store, page_reader=_reader_returning("Read"))
    assert outcome.total_pages == 2
    assert outcome.read_now == 2
    assert outcome.failures == []
    assert store.load_reference() == (
        "Opening words.\n\nRead page_001\n\nRead page_002"
    )
    provenance = store.load_reference_provenance()
    assert [entry["page_number"] for entry in provenance["pages"]] == [1, 2]
    assert provenance["pages"][0]["provider"] == "local_apple_vision"
    assert provenance["pages"][0]["source_name"] == "b_page.png"


def test_interrupted_read_resumes_without_rereading_finished_pages(store):
    save_book_uploads(
        store,
        [("a.png", _png_bytes()), ("b.png", _png_bytes("gray"))],
    )

    def failing_reader(image_path, work_dir, language):
        if image_path.stem == "page_002":
            raise RuntimeError("engine crashed")
        return "First page text", "local_apple_vision"

    first = read_book(store, page_reader=failing_reader)
    assert first.read_now == 1
    assert first.failures and first.failures[0][0] == 2
    assert book_read_progress(store) == {"total": 2, "done": 1}
    # The finished page's text is already on disk.
    assert "First page text" in store.load_reference()

    calls: list[str] = []

    def second_reader(image_path, work_dir, language):
        calls.append(image_path.stem)
        return "Second page text", "local_apple_vision"

    second = read_book(store, page_reader=second_reader)
    assert calls == ["page_002"]  # page 1 was not re-read
    assert second.already_read == 1
    assert second.read_now == 1
    assert book_read_progress(store) == {"total": 2, "done": 2}
    assert store.load_reference() == "First page text\n\nSecond page text"


def test_changed_uploads_start_a_fresh_reading(store):
    save_book_uploads(store, [("a.png", _png_bytes())])
    read_book(store, page_reader=_reader_returning("Old"))
    assert book_read_progress(store) == {"total": 1, "done": 1}

    save_book_uploads(
        store, [("a.png", _png_bytes()), ("b.png", _png_bytes("gray"))]
    )
    manifest = prepare_book_pages(store)
    assert manifest["page_count"] == 2
    # The old page text no longer counts toward the new manifest.
    assert book_read_progress(store) == {"total": 2, "done": 0}


def test_unchanged_uploads_keep_the_manifest_and_pages(store):
    save_book_uploads(store, [("a.png", _png_bytes())])
    first = prepare_book_pages(store)
    second = prepare_book_pages(store)
    assert first["fingerprint"] == second["fingerprint"]
    assert load_book_manifest(store) is not None


def test_clear_book_files_removes_everything(store):
    save_book_uploads(store, [("a.png", _png_bytes())])
    read_book(store, page_reader=_reader_returning("Text"))
    clear_book_files(store)
    assert list_book_uploads(store) == []
    assert load_book_manifest(store) is None
    assert book_read_progress(store) is None


def test_read_book_without_uploads_raises(store):
    with pytest.raises(ValueError):
        read_book(store)
