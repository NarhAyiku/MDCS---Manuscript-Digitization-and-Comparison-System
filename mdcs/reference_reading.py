"""Read a scanned reference document (an outside PDF or photo) into text.

The Compare & Review page accepts outside documents — usually scanned PDFs
or photos of the published or complete copy — whose pages are pictures
rather than selectable text.  This module turns such a document into
reference text by rendering each page to an image and reading it with the
same accurate AI reader used for manuscript pages, falling back to local
Tesseract OCR for a page only when the AI reading fails.  It never imports
Streamlit; callers provide an optional progress callback.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from mdcs.core import preprocess_image, run_tesseract_ocr
from mdcs.layout import ACCURATE_AI_PROVIDERS, layout_to_plain_text
from mdcs.vlm import VLMError, process_manuscript_vlm

ProgressCallback = Callable[[float, str | None], None]

_RENDER_SCALE = 300 / 72  # render PDF pages at ~300 DPI for reading
_AI_ATTEMPTS_PER_PAGE = 3
_RETRY_DELAY_SECONDS = 8.0


def _describe_vlm_error(exc: VLMError) -> str:
    """The wrapped message plus the underlying cause, which names the
    actual API failure (auth, quota, network) instead of the generic text."""
    parts = [str(exc) or exc.__class__.__name__]
    cause = exc.__cause__
    while cause is not None:
        detail = str(cause).strip()
        parts.append(f"{cause.__class__.__name__}: {detail}" if detail
                     else cause.__class__.__name__)
        cause = cause.__cause__
    return " — ".join(parts)


@dataclass
class ReferencePageReading:
    page_number: int
    provider: str  # an accurate AI provider or "local_tesseract"
    text: str
    warning: str | None = None
    source_name: str | None = None  # upload the page came from


@dataclass
class ReferenceReadingResult:
    text: str = ""
    pages: list[ReferencePageReading] = field(default_factory=list)
    failures: list[tuple[int, str]] = field(default_factory=list)

    @property
    def fallback_pages(self) -> list[int]:
        return [
            page.page_number
            for page in self.pages
            if page.provider not in ACCURATE_AI_PROVIDERS
        ]

    def text_for_source(self, source_name: str) -> str:
        """The combined text of the pages that came from one upload."""
        return "\n\n".join(
            page.text.strip()
            for page in self.pages
            if page.source_name == source_name and page.text.strip()
        ).strip()

    def provenance(self, source_name: str) -> dict[str, Any]:
        return {
            "source_name": source_name,
            "page_count": len(self.pages),
            "pages": [
                {
                    "page_number": page.page_number,
                    "provider": page.provider,
                    "warning": page.warning,
                    "source_name": page.source_name,
                }
                for page in self.pages
            ],
            "failures": [
                {"page_number": number, "message": message}
                for number, message in self.failures
            ],
        }


def is_pdf(data: bytes) -> bool:
    return data.lstrip()[:5].startswith(b"%PDF-")


def scanned_document_page_count(filename: str, data: bytes) -> int:
    """Pages an AI reading of this document would cover (1 for a photo)."""
    if Path(filename).suffix.lower() == ".pdf" or is_pdf(data):
        return pdf_page_count(data)
    return 1


def pdf_page_count(data: bytes) -> int:
    """Number of pages in a PDF, or raise ValueError if it cannot be opened."""
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
    except Exception as exc:
        raise ValueError("The PDF could not be opened.") from exc
    try:
        return len(document)
    finally:
        document.close()


def rasterize_pdf(data: bytes, work_dir: Path) -> list[Path]:
    """Render every PDF page to a PNG inside ``work_dir``, in page order."""
    _clear_work_dir(work_dir)
    return _render_pdf_pages(data, work_dir, start=1)


def _render_pdf_pages(data: bytes, work_dir: Path, *, start: int) -> list[Path]:
    """Render PDF pages to PNGs numbered from ``start`` without clearing."""
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
    except Exception as exc:
        raise ValueError("The PDF could not be opened.") from exc
    image_paths: list[Path] = []
    try:
        for index in range(len(document)):
            page = document[index]
            bitmap = page.render(scale=_RENDER_SCALE)
            image = bitmap.to_pil()
            destination = work_dir / f"page_{start + index:03d}.png"
            image.save(destination)
            image_paths.append(destination)
    except Exception as exc:
        raise ValueError(
            f"Page {len(image_paths) + 1} of the PDF could not be rendered."
        ) from exc
    finally:
        document.close()
    return image_paths


def _clear_work_dir(work_dir: Path) -> None:
    work_dir.mkdir(parents=True, exist_ok=True)
    for stale in work_dir.glob("page_*"):
        if stale.is_file():
            stale.unlink()


def read_scanned_document(
    filename: str,
    data: bytes,
    *,
    work_dir: Path,
    language: str = "eng",
    progress: ProgressCallback | None = None,
) -> ReferenceReadingResult:
    """Read one scanned outside document (PDF or single photo) into text."""
    return read_scanned_documents(
        [(filename, data)],
        work_dir=work_dir,
        language=language,
        progress=progress,
    )


def read_scanned_documents(
    files: list[tuple[str, bytes]],
    *,
    work_dir: Path,
    language: str = "eng",
    progress: ProgressCallback | None = None,
) -> ReferenceReadingResult:
    """Read scanned outside documents (PDFs or photos) into one text.

    The files are read in the order given and their pages are numbered
    continuously, so several PDFs of the same book behave like one long
    document.  Each page is first read with the accurate AI reader.  If that
    fails the page falls back to local Tesseract OCR and carries a warning,
    so one unreadable page never loses the rest of the document.
    """

    def report(fraction: float, text: str | None = None) -> None:
        if progress is not None:
            progress(fraction, text)

    report(0.0, "Preparing the document pages…")
    _clear_work_dir(work_dir)
    image_paths: list[tuple[str, Path]] = []
    for filename, data in files:
        start = len(image_paths) + 1
        if Path(filename).suffix.lower() == ".pdf" or is_pdf(data):
            rendered = _render_pdf_pages(data, work_dir, start=start)
            image_paths.extend((filename, path) for path in rendered)
        else:
            suffix = Path(filename).suffix.lower() or ".png"
            single_page = work_dir / f"page_{start:03d}{suffix}"
            single_page.write_bytes(data)
            image_paths.append((filename, single_page))

    result = ReferenceReadingResult()
    total = len(image_paths)
    for page_number, (source_name, image_path) in enumerate(
        image_paths, start=1
    ):
        report(
            (page_number - 1) / total,
            f"Reading page {page_number} of {total} "
            f"({source_name}) with the accurate AI reader…",
        )
        online_result = None
        ai_message = ""
        for attempt in range(1, _AI_ATTEMPTS_PER_PAGE + 1):
            try:
                online_result = process_manuscript_vlm(
                    image_path,
                    page_id=f"reference-{page_number}",
                    high_accuracy=True,
                    verify_crops=False,
                )
                break
            except VLMError as exc:
                ai_message = _describe_vlm_error(exc)
                if attempt < _AI_ATTEMPTS_PER_PAGE:
                    report(
                        (page_number - 0.7) / total,
                        f"Page {page_number}: the AI reading failed "
                        f"(attempt {attempt}); trying again…",
                    )
                    time.sleep(_RETRY_DELAY_SECONDS * attempt)
        if online_result is not None:
            result.pages.append(
                ReferencePageReading(
                    page_number=page_number,
                    provider=online_result.provider,
                    text=layout_to_plain_text(online_result.document),
                    source_name=source_name,
                )
            )
            report(page_number / total)
            continue
        report(
            (page_number - 0.5) / total,
            f"AI reading failed on page {page_number}; "
            "trying the rough local reader…",
        )
        try:
            processed_path = (
                work_dir / f"page_{page_number:03d}_processed.png"
            )
            # PDF pages are already rendered at ~300 DPI; no further upscaling.
            preprocess_image(image_path, processed_path, scale=1.0)
            local_result = run_tesseract_ocr(
                processed_path,
                language=language,
                page_segmentation_mode=3,
            )
            result.pages.append(
                ReferencePageReading(
                    page_number=page_number,
                    provider="local_tesseract",
                    text=local_result.text,
                    warning=(
                        "The accurate AI reading failed for this page; a rough "
                        f"local reading was used instead. ({ai_message})"
                    ),
                    source_name=source_name,
                )
            )
        except Exception as exc:
            message = str(exc) or exc.__class__.__name__
            result.failures.append(
                (page_number, f"{ai_message}; local fallback: {message}")
            )
        report(page_number / total)

    result.text = "\n\n".join(
        page.text.strip() for page in result.pages if page.text.strip()
    ).strip()
    return result
