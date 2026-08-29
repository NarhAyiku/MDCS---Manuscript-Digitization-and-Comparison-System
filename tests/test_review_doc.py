import io
import zipfile

import pytest

from mdcs.review_doc import (
    ReviewPageSource,
    align_pages,
    compilation_docx_bytes,
    dedupe_pages,
    page_similarity,
    paired_sheets_docx_bytes,
    side_by_side_docx_bytes,
    side_by_side_text,
    unmatched_references,
)


def _source(number: int, text: str, image_path=None) -> ReviewPageSource:
    return ReviewPageSource(
        number=number,
        label=f"Page {number}",
        text=text,
        image_path=image_path,
    )


def test_page_similarity_orders_related_texts_above_unrelated() -> None:
    base = "the golden stool is the principal symbol of office"
    related = "The Golden Stool is the principal symbol of an Asante ruler."
    unrelated = "completely different words about another topic entirely"
    assert page_similarity(base, related) > page_similarity(base, unrelated)


def test_align_pages_matches_out_of_order_pages() -> None:
    # Manuscript photographs are often uploaded out of order: page 1 here
    # matches the END of the reference document, page 3 its beginning.
    manuscript = [
        _source(1, "chapter three political organization of the kingdom"),
        _source(2, "chapter two kinship and family structures in asante"),
        _source(3, "chapter one cosmology and religion of the akan people"),
    ]
    reference = [
        _source(1, "table of contents and acknowledgements"),
        _source(2, "chapter one cosmology and religion of the akan people"),
        _source(3, "chapter two kinship and family structures in asante"),
        _source(4, "chapter three political organization of the kingdom"),
        _source(5, "catalogue of regalia items"),
    ]
    pairs = align_pages(manuscript, reference)
    assert [pair.reference.number for pair in pairs] == [4, 3, 2]
    assert all(pair.similarity > 0.9 for pair in pairs)
    leftover = unmatched_references(pairs, reference)
    assert [page.number for page in leftover] == [1, 5]


def test_align_pages_without_reference_yields_unmatched_pairs() -> None:
    manuscript = [_source(1, "some text")]
    pairs = align_pages(manuscript, [])
    assert len(pairs) == 1
    assert pairs[0].reference is None
    assert pairs[0].similarity == 0.0


def test_align_pages_allows_reference_page_reuse() -> None:
    manuscript = [
        _source(1, "the king's regalia in gold and silver"),
        _source(2, "the king's regalia in gold and silver continued"),
    ]
    reference = [_source(1, "the king's regalia in gold and silver")]
    pairs = align_pages(manuscript, reference)
    assert [pair.reference.number for pair in pairs] == [1, 1]


@pytest.fixture
def page_image(tmp_path):
    PIL = pytest.importorskip("PIL.Image")
    path = tmp_path / "page.png"
    PIL.new("RGB", (40, 60), color=(200, 200, 180)).save(path)
    return path


def test_side_by_side_docx_contains_both_sources(page_image) -> None:
    manuscript = [_source(1, "manuscript wording here", page_image)]
    reference = [_source(1, "published wording here", page_image)]
    pairs = align_pages(manuscript, reference)
    payload = side_by_side_docx_bytes(
        pairs,
        title="Side-by-side review",
        appendix=[_source(2, "unmatched reference page text")],
    )
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        body = archive.read("word/document.xml").decode("utf-8")
        media = [name for name in archive.namelist() if "media" in name]
    assert "manuscript wording here" in body
    assert "published wording here" in body
    assert "unmatched reference page text" in body
    assert media, "page images should be embedded"


def test_paired_sheets_docx_gives_each_source_its_own_sheet(page_image) -> None:
    manuscript = [_source(1, "manuscript wording here", page_image)]
    reference = [_source(1, "published wording here", page_image)]
    pairs = align_pages(manuscript, reference)
    payload = paired_sheets_docx_bytes(
        pairs,
        title="Page-by-page review",
        appendix=[_source(2, "unmatched reference page text")],
    )
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        body = archive.read("word/document.xml").decode("utf-8")
        media = [name for name in archive.namelist() if "media" in name]
    assert "MANUSCRIPT — YOUR TRANSCRIPTION" in body
    assert "PUBLISHED BOOK — IMPORTED TEXT" in body
    assert "manuscript wording here" in body
    assert "published wording here" in body
    assert "unmatched reference page text" in body
    # Distinct banner shading marks the two sources apart.
    assert 'w:fill="464836"' in body
    assert 'w:fill="7A5C2E"' in body
    # One page break before each sheet: manuscript, reference, appendix.
    assert body.count('w:type="page"') >= 3
    assert media, "page images should be embedded"


def _photo(tmp_path, name: str, *, sharp: bool):
    from PIL import Image

    image = Image.new("L", (80, 80), color=128)
    if sharp:
        for x in range(0, 80, 4):
            for y in range(80):
                image.putpixel((x, y), 255 if (x + y) % 8 else 0)
    path = tmp_path / name
    image.save(path)
    return path


def test_dedupe_pages_keeps_sharpest_copy_and_reports_the_rest(tmp_path) -> None:
    pytest.importorskip("cv2")
    pytest.importorskip("PIL.Image")
    blurry = _photo(tmp_path, "blurry.png", sharp=False)
    crisp = _photo(tmp_path, "crisp.png", sharp=True)
    duplicate_text = (
        "the golden stool is the principal symbol of office of an asante "
        "ruler and it is often described as the soul of the nation because "
        "tradition holds that it descended from the sky onto the knees of "
        "the first king"
    )
    pages = [
        _source(
            1,
            "a completely different first page discussing the historical "
            "setting of the kingdom its trade routes markets and the many "
            "diplomatic missions received from european nations over time",
        ),
        ReviewPageSource(2, "Page 2", duplicate_text, blurry),
        ReviewPageSource(3, "Page 3", duplicate_text, crisp),
    ]
    kept, set_aside = dedupe_pages(pages)
    assert [page.number for page in kept] == [1, 3]
    assert len(set_aside) == 1
    assert set_aside[0].duplicate.number == 2
    assert set_aside[0].kept.number == 3
    assert "duplicate photo" in set_aside[0].note


def test_dedupe_pages_never_groups_unread_or_tiny_pages() -> None:
    # Unread pages all have empty text; empty text must not make them
    # "duplicates" of each other.
    pages = [
        _source(1, ""),
        _source(2, ""),
        _source(3, "9/"),
        _source(4, "9/"),
    ]
    kept, set_aside = dedupe_pages(pages)
    assert [page.number for page in kept] == [1, 2, 3, 4]
    assert set_aside == []


def test_dedupe_pages_without_duplicates_changes_nothing() -> None:
    pages = [
        _source(1, "first page about cosmology and religion"),
        _source(2, "second page about political organization"),
    ]
    kept, set_aside = dedupe_pages(pages)
    assert kept == pages
    assert set_aside == []


def test_compilation_docx_follows_book_order_and_lists_leftovers() -> None:
    manuscript = [
        _source(1, "the golden stool is the principal symbol of office"),
        _source(2, "totally unrelated wording that matches nothing at all"),
    ]
    reference = [
        _source(1, "opening page of the imported published book text"),
        _source(2, "the golden stool is the principal symbol of office"),
    ]
    pairs = align_pages(manuscript, reference)
    payload = compilation_docx_bytes(
        pairs,
        reference,
        title="Book compilation draft",
        notes=["Set aside: one duplicate photo."],
    )
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        body = archive.read("word/document.xml").decode("utf-8")
    assert "Book compilation draft" in body
    assert "opening page of the imported published book text" in body
    assert "no matching transcription page yet" in body
    assert "the golden stool is the principal symbol of office" in body
    assert "not yet placed" in body
    assert "totally unrelated wording that matches nothing at all" in body
    assert "Set aside: one duplicate photo." in body


def test_side_by_side_text_lists_every_sheet() -> None:
    manuscript = [_source(1, "first page text"), _source(2, "second page text")]
    reference = [_source(1, "first page text")]
    pairs = align_pages(manuscript, reference)
    rendered = side_by_side_text(
        pairs,
        title="Side-by-side review",
        appendix=[_source(9, "appendix page")],
    )
    assert "SHEET 1" in rendered
    assert "SHEET 2" in rendered
    assert "first page text" in rendered
    assert "appendix page" in rendered
