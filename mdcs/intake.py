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
- **One upload can be many pages.** A PDF of a whole book, a multi-page
  TIFF from a sheet-feed scanner, or a Word file, EPUB or zip somebody put
  their photographs into, expands into one image per page, in order.
- **A frame is a page only where a frame means a sheet.** A scanner writes
  one frame per sheet of paper. A phone with two lenses writes a second
  frame that is the other lens; a Photoshop file's frames are its layers;
  an animation's are its motion. Only the scanner's kind become pages.
- **A raw file still holds a photograph.** Nothing installed here can
  develop a CR2, NEF, ARW or DNG, but each carries a full-size JPEG of the
  same picture, and that picture is the page.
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

from mdcs.natural_order import natural_sorted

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

#: Frames are separate sheets of paper only in the formats a document
#: scanner writes. Everywhere else a frame means something else entirely:
#: the second image in a phone's dual-camera JPEG is the other lens, a
#: Photoshop file's frames are its layers, a GIF's are an animation, an
#: icon file's are its sizes. Treating those as pages puts sheets in a book
#: that were never in the book — and, in a paid pipeline, pays to read them.
SHEET_PER_FRAME_FORMATS = frozenset({"TIFF", "DCX"})

#: The smallest image inside a document or archive that might be a page
#: photograph. A Word file holding photographs of a book also holds the
#: bullets, rules and logos Word itself put there; a page photographed by
#: any phone made this century is thousands of pixels across.
MIN_CONTAINER_IMAGE_EDGE = 400

#: Ceilings for reading a zip-shaped upload. An archive can claim to hold
#: terabytes in a few kilobytes, so what one upload may cost is bounded
#: before a single member is decoded.
MAX_CONTAINER_MEMBERS = 5_000
MAX_CONTAINER_BYTES = 4 * 1024 * 1024 * 1024
MAX_CONTAINER_MEMBER_BYTES = 512 * 1024 * 1024

#: A photograph buried in a camera's raw file has to be big enough to be
#: the picture rather than the thumbnail the camera also stores for its
#: index screen.
MIN_EMBEDDED_PHOTOGRAPH_BYTES = 24 * 1024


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
    return data[:1024].lstrip()[:5].startswith(b"%PDF-")


def looks_like_zip(data: bytes) -> bool:
    """True when the bytes begin a zip archive.

    Which is more files than the word suggests: a Word, PowerPoint or Excel
    file, an OpenDocument file, an EPUB and a plain ``.zip`` are all zip
    archives, and people send photographs of a book inside all of them.
    """
    return data[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")


def looks_like_svg(data: bytes) -> bool:
    """True when the bytes are a drawing described in text, not pixels."""
    head = data[:2048].lstrip()
    if head[:4] == b"<svg":
        return True
    return head[:5] in (b"<?xml", b"<!DOC") and b"<svg" in data[:8192]


def page_frames(image) -> int:
    """How many frames of an opened image are separate sheets of paper.

    Shared with the cloud worker so that a file counted in one process and
    rendered in another cannot disagree about how many pages it holds.

    A camera's raw file is a TIFF too, and its extra frames are previews and
    thumbnails of the one photograph rather than further sheets — but they
    are frames a raw decoder is meant to develop, and none is installed
    here. So the last frame is decoded before its count is believed: a
    scanner's multi-page TIFF passes, and a raw file counts as the single
    photograph it is.
    """
    if (getattr(image, "format", "") or "").upper() not in SHEET_PER_FRAME_FORMATS:
        return 1
    try:
        frames = max(1, int(getattr(image, "n_frames", 1)))
    except Exception:
        return 1
    if frames <= 1:
        return 1
    try:
        image.seek(frames - 1)
        image.load()
    except Exception:
        return 1
    finally:
        try:
            image.seek(0)
        except Exception:
            pass
    return frames


def embedded_photograph(data: bytes) -> bytes | None:
    """The largest ordinary photograph buried inside a file nothing can open.

    A camera's raw file — CR2, CR3, NEF, ARW, RAF, ORF, RW2, or a real DNG —
    is a container whose sensor data no library installed here can develop.
    It very nearly always carries a full-size JPEG of the same picture,
    written for the camera's own screen, and that JPEG *is* the photograph
    the person took. Finding it is the difference between telling somebody
    to go and re-export their pictures and simply reading the page.

    Returns ``None`` when there is no such picture, which is the honest
    answer for a file that was never an image at all.
    """
    best: bytes | None = None
    start = data.find(b"\xff\xd8\xff")
    while start != -1:
        end = data.find(b"\xff\xd9", start + 3)
        if end == -1:
            break
        candidate = data[start : end + 2]
        if best is None or len(candidate) > len(best):
            best = candidate
        start = data.find(b"\xff\xd8\xff", end + 2)
    if best is None or len(best) < MIN_EMBEDDED_PHOTOGRAPH_BYTES:
        return None
    return best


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


def encode_page_png(image) -> bytes:
    """Encode one page image the way every MDCS page is encoded.

    Shared with the cloud worker, which renders a single page out of a
    document instead of expanding the whole file. Orientation and mode
    handling have to be identical in both paths, or the same photograph
    would read differently depending on which pipeline opened it.
    """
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
                    encode_page_png(image),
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
            encode_page_png(frame),
            source_digest=source_digest,
            index=index,
        )


def _open_image(data: bytes):
    """Open one image the way every MDCS upload is opened.

    The HEIF/AVIF opener registration is what lets an iPhone photograph and
    a modern Android screenshot open at all, and it is idempotent, so it is
    done here rather than remembered somewhere.

    Pillow only warns about a decompression bomb by default. A picture whose
    header claims billions of pixels is refused rather than allowed to
    allocate its way through the server's memory.
    """
    from PIL import Image

    try:
        from pillow_heif import register_heif_opener

        register_heif_opener()
    except ImportError:
        pass

    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        return Image.open(io.BytesIO(data))


def _container_members(
    data: bytes, source_name: str = "This file"
) -> Iterator[tuple[str, bytes]]:
    """Yield the members of a zip-shaped upload that could hold pages.

    In archive-name order, because that is the only order the archive has
    and because Word writes its media as ``image1``, ``image2``, and so on
    in the order they were put into the document.

    A member is kept when it is a PDF, or an image large enough to be a
    photograph of a page. Everything else — the XML that describes the
    document, the fonts, the bullets and rules and logos that Word supplies
    itself — is passed over silently: naming them would turn one upload into
    a page of complaints about files the person never chose.
    """
    import zipfile

    label = Path(source_name).name or "This file"
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except Exception as exc:
        raise UnreadableUpload(
            f"{label} looks like an archive and could not be opened. If it "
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
                f"{label} holds {len(entries):,} files, which is beyond what "
                "one upload can hold. Split it into smaller files."
            )
        if sum(info.file_size for info in entries) > MAX_CONTAINER_BYTES:
            raise UnreadableUpload(
                f"{label} expands to more than one upload can hold. Split it "
                "into smaller files."
            )
        for info in entries:
            if info.file_size > MAX_CONTAINER_MEMBER_BYTES:
                continue
            try:
                member = archive.read(info)
            except Exception:
                continue
            if not member:
                continue
            if member_holds_pages(member):
                yield info.filename, member


def member_holds_pages(member: bytes) -> bool:
    """Whether one file inside a document or archive could be book pages.

    Shared with the cloud worker, which walks the same archive from disk:
    the two must agree on which members are pages, or a book would be
    planned with one set and read with another.
    """
    if looks_like_pdf(member):
        return True
    try:
        with _open_image(member) as image:
            return max(image.size) >= MIN_CONTAINER_IMAGE_EDGE
    except Exception:
        return False


def _container_pages(source_name: str, data: bytes) -> list[PageImage]:
    """Every page inside a Word file, an EPUB, or a plain zip of photographs."""
    stem = Path(source_name).stem or source_name
    source_digest = hashlib.sha256(data).hexdigest()
    pages: list[PageImage] = []
    for member_name, member in _container_members(data, source_name):
        label = f"{stem} \u00b7 {Path(member_name).name}"
        try:
            inner = _pages_from_file(label, member)
        except UnreadableUpload:
            # A member that looked like a page and then would not open is
            # one file among many. The rest of the archive still imports.
            continue
        for page in inner:
            if len(pages) >= MAX_PAGES_PER_FILE:
                raise UnreadableUpload(
                    f"{Path(source_name).name or 'This file'} holds more "
                    f"than {MAX_PAGES_PER_FILE:,} pages. Split it into "
                    "separate uploads."
                )
            # Identity is re-derived from the archive and the page's place in
            # it, so uploading the same archive twice deduplicates exactly
            # and two identical photographs inside it stay two pages.
            pages.append(
                _positioned(
                    page.name,
                    page.data,
                    source_digest=source_digest,
                    index=len(pages) + 1,
                )
            )
    if not pages:
        raise UnreadableUpload(
            f"{Path(source_name).name or 'This file'} is an archive or a "
            "document, and there were no pictures of pages inside it. If the "
            "pages are in there as text rather than photographs, they do not "
            "need to be read."
        )
    return pages


def _image_pages(source_name: str, data: bytes) -> list[PageImage]:
    """Every page inside one picture file, whatever kind of picture it is."""
    from PIL import Image

    try:
        image = _open_image(data)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise UnreadableUpload(
            f"{Path(source_name).name or 'This file'} claims to be far "
            "larger than any page photograph. It was not opened."
        ) from exc
    except Exception as exc:
        # Nothing installed here can open the file. Before refusing it,
        # look for the photograph a camera's raw file carries inside it.
        rescued = embedded_photograph(data)
        if rescued is not None:
            return _rescued_page(source_name, data, rescued)
        raise UnreadableUpload(_unreadable_message(source_name, data)) from exc

    try:
        frames = page_frames(image)
        if frames <= 1:
            if not _decodes(image):
                rescued = embedded_photograph(data)
                if rescued is not None:
                    return _rescued_page(source_name, data, rescued)
                raise UnreadableUpload(_unreadable_message(source_name, data))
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


def _decodes(image) -> bool:
    """Whether this image's pixels can actually be produced, not just read.

    A camera's raw file is often a TIFF with a compression scheme no library
    here implements: it opens, reports a size, and only fails when something
    asks for the picture — which, without this check, would be the paid
    reading step, one page at a time, long after the upload was accepted.
    Only single-sheet files reach here, so this decodes one picture.
    """
    if (getattr(image, "format", "") or "").upper() not in ("TIFF", "DCX"):
        return True
    try:
        image.load()
    except Exception:
        return False
    return True


def _rescued_page(source_name: str, data: bytes, photograph: bytes) -> list[PageImage]:
    """One page, read out of a file whose own encoding could not be opened.

    The page is the photograph that was found; its identity stays that of
    the file the person uploaded, so uploading the same raw file twice is
    still recognised as the same file.
    """
    return [
        PageImage(source_name, photograph, hashlib.sha256(data).hexdigest())
    ]


def _pages_from_file(source_name: str, data: bytes) -> list[PageImage]:
    """Expand one file that is known not to be an archive."""
    if looks_like_pdf(data):
        return list(_pdf_pages(source_name, data))
    return _image_pages(source_name, data)


def expand_upload(source_name: str, data: bytes) -> list[PageImage]:
    """Return every page inside one uploaded file, in order.

    A single photograph comes back unchanged — byte for byte, so a file
    uploaded twice is still recognised as the same file. A PDF, a multi-page
    scan, a Word file or a zip of photographs comes back as one image per
    page.

    Raises :class:`UnreadableUpload` when the file holds no pages at all.
    """
    if not data:
        raise UnreadableUpload("This file is empty.")

    try:
        from PIL import Image  # noqa: F401
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise UnreadableUpload(
            "Image support is not installed on this server."
        ) from exc

    if looks_like_zip(data):
        return _container_pages(source_name, data)
    return _pages_from_file(source_name, data)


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
    if looks_like_zip(data):
        try:
            return max(
                0,
                sum(
                    count_pages(name, member)
                    for name, member in _container_members(data, source_name)
                ),
            )
        except Exception:
            return 0
    try:
        with _open_image(data) as image:
            return page_frames(image)
    except Exception:
        return 1


def _unreadable_message(source_name: str, data: bytes) -> str:
    """Say what this file appears to be and what to do about it.

    The person is told what MDCS made of *their* file. They are never shown
    a list of formats to choose from — that would make an ordinary upload
    feel like a compliance exercise.
    """
    name = Path(source_name).name or "This file"

    if looks_like_svg(data):
        return (
            f"{name} is a drawing described in text rather than a picture "
            "of a page. Open it and export it as a picture, then upload "
            "that."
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
