"""Counting and rendering pages of a document that is already on disk.

``mdcs.intake`` answers the same two questions for bytes held in memory,
which is right for a Streamlit upload and wrong for this pipeline: the whole
reason a file goes to a bucket is that nothing should ever hold all of it.
So this module works from a path, and never renders more than the one page
it was asked for.

**Counting** is done with PyMuPDF, which reads a PDF's page tree without
touching a page's content stream — a thousand-page book is inspected in
milliseconds. **Rendering** is done one page at a time, so a worker's memory
is one page's bitmap regardless of how large the document is.

PyMuPDF is optional. Where it is absent, both operations fall back to
``pypdfium2``, which MDCS already depends on and which can do the same two
things. That is not only a convenience: PyMuPDF is AGPL-licensed, and a
deployment that cannot take that licence can simply not install it and lose
nothing but a little speed.
"""

from __future__ import annotations

import io
import os
import tempfile
from pathlib import Path
from typing import Any

from mdcs.intake import (
    MAX_CONTAINER_BYTES,
    MAX_CONTAINER_MEMBER_BYTES,
    MAX_CONTAINER_MEMBERS,
    MAX_PAGES_PER_FILE,
    MAX_RENDERED_EDGE,
    PDF_RENDER_SCALE,
    UnreadableUpload,
    embedded_photograph,
    encode_page_png,
    looks_like_pdf,
    looks_like_zip,
    member_holds_pages,
    page_frames,
)
from mdcs.natural_order import natural_sorted

#: Enough bytes to recognise a format from its header. Deliberately tiny:
#: identification must not become a reason to read a file.
_HEADER_BYTES = 1024

#: A non-PDF page image is read whole, because an image file *is* one page.
#: This ceiling is a guard against a malformed or hostile object claiming to
#: be a photograph, not a limit on how large a photograph may be.
MAX_IMAGE_OBJECT_BYTES = 512 * 1024 * 1024


def _header(path: Path) -> bytes:
    with open(path, "rb") as handle:
        return handle.read(_HEADER_BYTES)


def is_zip_file(path: Path | str) -> bool:
    """True when this file's own bytes begin a zip archive.

    Which a Word, PowerPoint, OpenDocument or EPUB file also is: people
    send photographs of a book inside all of them, and the pipeline reads
    the pictures out rather than refusing the container.
    """
    return looks_like_zip(_header(Path(path)))


def _zip_members(path: Path) -> list[str]:
    """The names of the members of this archive that hold pages, in order.

    The same order, and the same test, as ``mdcs.intake``: a book planned
    from an archive in one process is rendered from it in another, and the
    two cannot be allowed to disagree about which files inside it are pages.
    """
    import zipfile

    try:
        archive = zipfile.ZipFile(path)
    except Exception as exc:
        raise UnreadableUpload(
            "This file looks like an archive but could not be opened. If it "
            "is password protected, remove the password and upload it again."
        ) from exc

    with archive:
        # Numeric order, not textual: a zip of `1.jpg`…`100.jpg` sorts as
        # 1, 10, 100, 11, 2 as text, and Word's own `image1`…`image10` does
        # the same past nine. The page order of the finished book is
        # decided right here.
        entries = [
            info
            for info in natural_sorted(
                archive.infolist(), key=lambda item: item.filename
            )
            if not info.is_dir() and info.file_size > 0
        ]
        if len(entries) > MAX_CONTAINER_MEMBERS:
            raise UnreadableUpload(
                f"This archive holds {len(entries):,} files, which is beyond "
                "what one upload can hold. Split it into smaller files."
            )
        if sum(info.file_size for info in entries) > MAX_CONTAINER_BYTES:
            raise UnreadableUpload(
                "This archive expands to more than one upload can hold. "
                "Split it into smaller files."
            )
        kept = []
        for info in entries:
            if info.file_size > MAX_CONTAINER_MEMBER_BYTES:
                continue
            try:
                member = archive.read(info)
            except Exception:
                continue
            if member and member_holds_pages(member):
                kept.append(info.filename)
        return kept


def _read_member(path: Path, name: str) -> bytes:
    import zipfile

    with zipfile.ZipFile(path) as archive:
        return archive.read(name)


def _member_page_counts(path: Path) -> list[tuple[str, int]]:
    """Each page-holding member of an archive with the pages it holds."""
    counts = []
    for name in _zip_members(path):
        try:
            member = _read_member(path, name)
        except Exception:
            continue
        counts.append((name, _count_pages_in_bytes(member)))
    return [entry for entry in counts if entry[1] > 0]


def _count_pages_in_bytes(data: bytes) -> int:
    from mdcs.intake import count_pages

    return count_pages("member", data)


def is_pdf_file(path: Path | str) -> bool:
    """True when this file's own bytes begin a PDF.

    The name is not consulted. A key in a bucket was chosen by this code,
    not by the person uploading, so it carries no information about the
    content at all — the bytes are the only evidence there is.
    """
    return looks_like_pdf(_header(Path(path)))


def _open_pdf(path: Path) -> tuple[Any, str]:
    """Open a PDF with whichever reader is installed.

    Returns the document and the name of the reader, because the two have
    different page accessors and the caller has to know which it holds.
    """
    for module_name in ("pymupdf", "fitz"):
        try:
            module = __import__(module_name)
        except ImportError:
            continue
        try:
            return module.open(str(path)), "pymupdf"
        except Exception as exc:
            raise UnreadableUpload(
                "This PDF could not be opened. If it is password "
                "protected, remove the password and upload it again."
            ) from exc
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise UnreadableUpload(
            "No PDF reader is installed on this server."
        ) from exc
    try:
        return pdfium.PdfDocument(str(path)), "pypdfium2"
    except Exception as exc:
        raise UnreadableUpload(
            "This PDF could not be opened. If it is password protected, "
            "remove the password and upload it again."
        ) from exc


def _close(document: Any) -> None:
    try:
        document.close()
    except Exception:  # pragma: no cover - a reader that needs no closing
        pass


def count_pages_in_file(path: Path | str) -> int:
    """How many pages this file holds, without rendering any of them.

    A file that cannot be inspected counts as one page, matching
    ``mdcs.intake.count_pages``: an unreadable file must be reported when
    it is read, by the code that can say why, and not turned into a silent
    zero here.
    """
    target = Path(path)
    if not target.is_file() or target.stat().st_size == 0:
        return 0
    if is_pdf_file(target):
        document, reader = _open_pdf(target)
        try:
            total = (
                int(document.page_count)
                if reader == "pymupdf"
                else len(document)
            )
        except Exception:
            return 1
        finally:
            _close(document)
        if total > MAX_PAGES_PER_FILE:
            raise UnreadableUpload(
                f"This PDF reports {total:,} pages, which is beyond what "
                "one upload can hold. Split it into smaller files."
            )
        return max(1, total)
    if is_zip_file(target):
        return sum(count for _, count in _member_page_counts(target))
    try:
        with _open_image_file(target) as image:
            return page_frames(image)
    except Exception:
        return 1


def _render_pdf_page(path: Path, index: int) -> bytes:
    document, reader = _open_pdf(path)
    try:
        total = (
            int(document.page_count) if reader == "pymupdf" else len(document)
        )
        if not 0 <= index < total:
            raise UnreadableUpload(
                f"This document has {total:,} pages; page {index + 1} was "
                "asked for."
            )
        if reader == "pymupdf":
            page = document.load_page(index)
            # Page size is whatever the file claims, and a malformed box can
            # claim to be metres across. The requested resolution is lowered
            # until the bitmap is bounded, so one page can never exhaust the
            # container's memory however absurd the document is.
            longest_points = max(float(page.rect.width), float(page.rect.height))
            dpi = 72 * PDF_RENDER_SCALE
            if longest_points > 0:
                dpi = min(dpi, MAX_RENDERED_EDGE * 72 / longest_points)
            pixmap = page.get_pixmap(dpi=max(36, int(dpi)))
            return bytes(pixmap.tobytes("png"))
        page = document[index]
        try:
            width, height = page.get_size()
            longest = max(float(width), float(height))
        except Exception:
            longest = 0.0
        scale = (
            min(PDF_RENDER_SCALE, MAX_RENDERED_EDGE / longest)
            if longest > 0
            else PDF_RENDER_SCALE
        )
        image = page.render(scale=scale).to_pil()
        try:
            return encode_page_png(image)
        finally:
            image.close()
    finally:
        _close(document)


def render_page(path: Path | str, index: int = 0) -> bytes:
    """Return one page of this file as PNG bytes.

    ``index`` is zero-based within the file. A photograph is a one-page
    file, so index 0 of a JPEG is the JPEG; a multi-frame TIFF from a
    sheet-feed scanner has one index per physical sheet.
    """
    target = Path(path)
    if not target.is_file():
        raise UnreadableUpload("The page file is missing.")
    if is_pdf_file(target):
        return _render_pdf_page(target, index)

    size = target.stat().st_size
    if size == 0:
        raise UnreadableUpload("The file is empty.")
    if is_zip_file(target):
        return _render_member_page(target, index)
    if size > MAX_IMAGE_OBJECT_BYTES:
        raise UnreadableUpload(
            "This file is too large to be read as a single page image."
        )
    try:
        with _open_image_file(target) as image:
            frames = page_frames(image)
            if not 0 <= index < frames:
                raise UnreadableUpload(
                    f"This file has {frames:,} page(s); page {index + 1} "
                    "was asked for."
                )
            if index:
                image.seek(index)
            return encode_page_png(image)
    except UnreadableUpload:
        raise
    except Exception as exc:
        # Nothing here can open the file. A camera's raw file carries an
        # ordinary photograph of the same picture inside it, and that is
        # the page; this is the one path that reads the whole file, and
        # only after every decoder has refused it.
        if index == 0 and size <= MAX_IMAGE_OBJECT_BYTES:
            rescued = embedded_photograph(target.read_bytes())
            if rescued is not None:
                return render_page_from_bytes(rescued)
        raise UnreadableUpload(
            "This file could not be read as a page image."
        ) from exc


def _open_image_file(target: Path):
    """Open a page image from disk, with the HEIF/AVIF opener registered."""
    from PIL import Image

    try:
        from pillow_heif import register_heif_opener

        register_heif_opener()
    except ImportError:
        pass

    return Image.open(target)


def _render_member_page(target: Path, index: int) -> bytes:
    """Render one page held inside an archive or an Office document.

    ``index`` is the page's place in the whole archive, counted across its
    members in the order ``mdcs.intake`` counted them, so the page numbers
    a book was planned with are the pages that come back here.
    """
    remaining = index
    for name, count in _member_page_counts(target):
        if remaining < count:
            member = _read_member(target, name)
            if looks_like_pdf(member):
                handle, temporary = tempfile.mkstemp(prefix="mdcs-member-")
                os.close(handle)
                spooled = Path(temporary)
                try:
                    spooled.write_bytes(member)
                    return _render_pdf_page(spooled, remaining)
                finally:
                    spooled.unlink(missing_ok=True)
            return render_page_from_bytes(member, remaining)
        remaining -= count
    raise UnreadableUpload(
        f"This archive does not hold a page {index + 1}."
    )


def render_page_from_bytes(data: bytes, index: int = 0) -> bytes:
    """The in-memory form of :func:`render_page`, for small sources."""
    from PIL import Image

    try:
        from pillow_heif import register_heif_opener

        register_heif_opener()
    except ImportError:
        pass

    with Image.open(io.BytesIO(data)) as image:
        if index:
            image.seek(index)
        return encode_page_png(image)


__all__ = [
    "MAX_IMAGE_OBJECT_BYTES",
    "count_pages_in_file",
    "is_pdf_file",
    "is_zip_file",
    "render_page",
    "render_page_from_bytes",
]
