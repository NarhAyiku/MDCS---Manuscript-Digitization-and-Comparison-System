"""Turning whatever a person uploads into page images.

A book arrives in whatever shape the person who photographed it had to
hand: an iPhone's HEIC, an Android's JPEG, a flatbed scanner's multi-page
TIFF, a PDF somebody was already given, a screenshot, an old GIF. None of
that is the uploader's problem to solve, and none of it should be the
person's problem either. This module is the single door every uploaded file
passes through, and its job is to answer one question: *what pages are in
this file?*

The rules it works by:

- **Decide from the bytes, not the name.** A file called `scan.jpg` that is
  really a PDF, or `IMG_0031` with no extension at all, is read for what it
  actually is. An extension is a hint a person typed; the first bytes of a
  file are what it is.
- **One upload can be many pages.** A PDF of a whole book, or a multi-page
  TIFF from a sheet-feed scanner, expands into one image per page, in page
  order. Before this existed, both were refused outright.
- **Never advertise a list.** Nothing here, and nothing in the interface
  above it, tells a person which formats are allowed. They upload what they
  have. The only message they should ever see about a format is when a file
  genuinely cannot be read as pages — and then it says what to do next.

The module never imports Streamlit and never touches the project store: it
maps bytes to page images and nothing else.
"""

from __future__ import annotations

import hashlib
import io
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

#: PDF pages are rendered at about 300 DPI, matching the scanned-reference
#: reader. Below roughly 200 DPI small print starts to cost accuracy; above
#: 300 the extra pixels are discarded by the reading pipeline anyway.
PDF_RENDER_SCALE = 300 / 72

#: A guard against a pathological document, not a product limit. A
#: thousand-page book is ordinary here, and a multi-volume scan can be
#: several times that; a hundred thousand pages is a malformed file or an
#: attack, and expanding it would exhaust the disk before anyone noticed.
MAX_PAGES_PER_FILE = 10_000

#: The longest edge a rendered PDF page may have. A book page at 300 DPI is
#: well inside this; a poster-sized or malformed page would otherwise render
#: to hundreds of megapixels and exhaust memory one page at a time.
MAX_RENDERED_EDGE = 4_500


@dataclass(frozen=True)
class PageImage:
    """One page taken out of an uploaded file, with its identity.

    ``digest`` is what the project store deduplicates on. For a single
    photograph it is the hash of the uploaded file, so uploading the same
    photograph twice is still recognised. For a page taken out of a
    multi-page file it also covers the file's own hash and the page's
    position, because **two pages of a book can legitimately be identical**
    — two blank leaves render to the same pixels — and dropping the second
    one would silently lose a sheet. Re-uploading the whole file still
    deduplicates, because the file hash and the positions repeat exactly.
    """

    name: str
    data: bytes
    digest: str


def _single(name: str, data: bytes) -> PageImage:
    return PageImage(name, data, hashlib.sha256(data).hexdigest())


def _positioned(
    name: str, data: bytes, *, source_digest: str, index: int
) -> PageImage:
    identity = hashlib.sha256()
    identity.update(source_digest.encode("ascii"))
    identity.update(f":{index}:".encode("ascii"))
    identity.update(data)
    return PageImage(name, data, identity.hexdigest())


class UnreadableUpload(ValueError):
    """Raised when a file cannot be turned into page images.

    The message is written for the person who uploaded the file: it says
    what MDCS made of the file and what to do about it, never which formats
    a list somewhere permits.
    """


def looks_like_pdf(data: bytes) -> bool:
    """True when the bytes begin a PDF, whatever the file is called."""
    return data.lstrip()[:5].startswith(b"%PDF-")


def _page_name(source_name: str, index: int, total: int) -> str:
    """Name one extracted page after the file it came from.

    A page keeps its origin in its name, so a reviewer looking at page 412
    can still tell which upload it arrived in.
    """
    if total <= 1:
        return source_name
    stem = Path(source_name).stem or source_name
    width = max(3, len(str(total)))
    return f"{stem} · page {index:0{width}d}.png"


def _encode_png(image) -> bytes:
    from PIL import ImageOps

    upright = ImageOps.exif_transpose(image)
    if upright.mode not in ("RGB", "L"):
        upright = upright.convert("RGB")
    buffer = io.BytesIO()
    upright.save(buffer, format="PNG", optimize=False)
    return buffer.getvalue()


def _pdf_pages(source_name: str, data: bytes) -> Iterator[PageImage]:
    """Render every page of a PDF, in page order."""
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise UnreadableUpload(
            "This is a PDF, but the PDF reader is not installed on this "
            "server. Upload the pages as photographs instead."
        ) from exc

    try:
        document = pdfium.PdfDocument(data)
    except Exception as exc:
        raise UnreadableUpload(
            "This PDF could not be opened. If it is password protected, "
            "remove the password and upload it again."
        ) from exc

    source_digest = hashlib.sha256(data).hexdigest()
    try:
        total = len(document)
        if total == 0:
            raise UnreadableUpload("This PDF has no pages in it.")
        if total > MAX_PAGES_PER_FILE:
            raise UnreadableUpload(
                f"This PDF reports {total:,} pages, which is beyond what one "
                "upload can hold. Split it into smaller files."
            )
        for index in range(total):
            page = document[index]
            try:
                bitmap = page.render(scale=_page_scale(page))
                image = bitmap.to_pil()
            except Exception as exc:
                raise UnreadableUpload(
                    f"Page {index + 1} of this PDF could not be rendered. "
                    "The file may be damaged."
                ) from exc
            try:
                yield _positioned(
                    _page_name(source_name, index + 1, total),
                    _encode_png(image),
                    source_digest=source_digest,
                    index=index + 1,
                )
            finally:
                image.close()
    finally:
        document.close()


def _page_scale(page) -> float:
    """Render at 300 DPI, unless the page is so large that would explode.

    Page size comes from the PDF itself and can be anything — a poster, or a
    malformed box of absurd dimensions. Clamping the scale keeps one page's
    bitmap bounded no matter what the file claims.
    """
    try:
        width, height = page.get_size()
        longest = max(float(width), float(height))
    except Exception:
        return PDF_RENDER_SCALE
    if longest <= 0:
        return PDF_RENDER_SCALE
    return min(PDF_RENDER_SCALE, MAX_RENDERED_EDGE / longest)


def _frames(
    source_name: str, image, total: int, source_digest: str
) -> Iterator[PageImage]:
    """Yield every frame of a multi-page image, in order.

    A sheet-feed scanner writes a whole book into one TIFF. Each frame is a
    physical sheet and becomes its own page.
    """
    from PIL import ImageSequence

    for index, frame in enumerate(ImageSequence.Iterator(image), start=1):
        yield _positioned(
            _page_name(source_name, index, total),
            _encode_png(frame),
            source_digest=source_digest,
            index=index,
        )


def expand_upload(source_name: str, data: bytes) -> list[PageImage]:
    """Return every page inside one uploaded file, in order.

    A single photograph comes back unchanged — byte for byte, so a file
    uploaded twice is still recognised as the same file. A PDF or a
    multi-page scan comes back as one image per page.

    Raises :class:`UnreadableUpload` when the file holds no pages at all.
    """
    if not data:
        raise UnreadableUpload("This file is empty.")

    if looks_like_pdf(data):
        return list(_pdf_pages(source_name, data))

    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise UnreadableUpload(
            "Image support is not installed on this server."
        ) from exc

    # Registering the HEIF/AVIF opener is what lets an iPhone photograph and
    # a modern Android screenshot open at all. It is idempotent.
    try:
        from pillow_heif import register_heif_opener

        register_heif_opener()
    except ImportError:
        pass

    # Pillow only warns about a decompression bomb by default. A picture
    # whose header claims billions of pixels is refused here rather than
    # allowed to allocate its way through the server's memory.
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
    except Image.DecompressionBombError as exc:
        raise UnreadableUpload(
            f"{Path(source_name).name or 'This file'} claims to be far "
            "larger than any page photograph. It was not opened."
        ) from exc
    except Image.DecompressionBombWarning as exc:
        raise UnreadableUpload(
            f"{Path(source_name).name or 'This file'} claims to be far "
            "larger than any page photograph. It was not opened."
        ) from exc
    except Exception as exc:
        raise UnreadableUpload(_unreadable_message(source_name, data)) from exc

    try:
        frames = int(getattr(image, "n_frames", 1))
        if frames <= 1:
            # The overwhelming majority: one photograph, one page. The bytes
            # are handed on untouched so the existing duplicate check, which
            # hashes the uploaded file, keeps working exactly as before.
            return [_single(source_name, data)]
        if frames > MAX_PAGES_PER_FILE:
            raise UnreadableUpload(
                f"This file reports {frames:,} pages, which is beyond what "
                "one upload can hold. Split it into smaller files."
            )
        return list(
            _frames(
                source_name,
                image,
                frames,
                hashlib.sha256(data).hexdigest(),
            )
        )
    finally:
        image.close()


def count_pages(source_name: str, data: bytes) -> int:
    """How many pages this file holds, without rendering any of them.

    Used to size a run before it starts, so a single uploaded PDF of a whole
    book is planned as the book it is rather than as one file. Only headers
    are read. Anything that cannot be inspected counts as one page: an
    estimate must never be the thing that stops an upload, and a file that
    genuinely cannot be read is reported at import time instead.
    """
    if not data:
        return 0
    if looks_like_pdf(data):
        try:
            import pypdfium2 as pdfium

            document = pdfium.PdfDocument(data)
        except Exception:
            return 1
        try:
            return max(1, len(document))
        finally:
            document.close()
    try:
        from PIL import Image

        try:
            from pillow_heif import register_heif_opener

            register_heif_opener()
        except ImportError:
            pass

        with Image.open(io.BytesIO(data)) as image:
            return max(1, int(getattr(image, "n_frames", 1)))
    except Exception:
        return 1


def _unreadable_message(source_name: str, data: bytes) -> str:
    """Say what this file appears to be and what to do about it.

    The person is told what MDCS made of *their* file. They are never shown
    a list of formats to choose from — that would make an ordinary upload
    feel like a compliance exercise.
    """
    name = Path(source_name).name or "This file"

    if data[:2] == b"PK" and data[2:4] in (b"\x03\x04", b"\x05\x06"):
        return (
            f"{name} is a zip archive or an Office document, not pages. "
            "Unzip it and upload the page images inside."
        )
    if data[:4] in (b"\x1a\x45\xdf\xa3",) or data[4:8] in (b"ftyp",):
        return (
            f"{name} looks like a video. Take still photographs of the "
            "pages, or export frames from the video, and upload those."
        )
    if _looks_like_text(data):
        return (
            f"{name} looks like text rather than pictures of pages. The "
            "E-Book Studio builds a book from photographs; a document that "
            "is already text does not need to be read."
        )
    return (
        f"{name} could not be opened as pages. If it came from a camera in "
        "a raw format, export it as an ordinary photo and upload that."
    )


def _looks_like_text(data: bytes) -> bool:
    sample = data[:512]
    if not sample:
        return False
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError:
        return False
    printable = sum(
        1 for byte in sample if 32 <= byte < 127 or byte in (9, 10, 13)
    )
    return printable / len(sample) > 0.9
