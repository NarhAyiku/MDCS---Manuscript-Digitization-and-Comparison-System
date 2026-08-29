"""Per-page side-by-side review documents (Word and plain text).

The Compare & Review page shows one combined diff for a whole batch, which
is hard to work through when the two sources differ heavily. This module
builds an editable review document instead: one sheet per manuscript page,
with the cleaned page photograph and its transcription on the left and the
best-matching page of the outside reference document (image and text) on
the right. A reviewer can then read, compare, and edit page by page.

Matching is automatic: each manuscript page is paired with the reference
page whose text is most similar, and pairings never move backwards through
the reference document, because both sources are in reading order.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Sequence


_WORD_RE = re.compile(r"\w+(?:['’\-]\w+)*", re.UNICODE)
_EMBED_MAX_WIDTH = 1300  # pixels; keeps the Word file small but readable


@dataclass(frozen=True)
class ReviewPageSource:
    """One page of either source: a label, an optional image, and its text."""

    number: int
    label: str
    text: str
    image_path: Path | None = None


@dataclass(frozen=True)
class ReviewPair:
    manuscript: ReviewPageSource
    reference: ReviewPageSource | None
    similarity: float


def _tokens(text: str) -> list[str]:
    return [word.lower() for word in _WORD_RE.findall(text)]


def page_similarity(first: str, second: str) -> float:
    return SequenceMatcher(None, _tokens(first), _tokens(second)).ratio()


def align_pages(
    manuscript_pages: Sequence[ReviewPageSource],
    reference_pages: Sequence[ReviewPageSource],
) -> list[ReviewPair]:
    """Pair each manuscript page with its most similar reference page.

    Manuscript photographs are routinely uploaded out of order, so every
    page is matched independently: each one simply gets the reference page
    whose text is most similar, and several manuscript pages may share a
    reference page. The similarity score is carried on the pair so a low-
    confidence match is visible to the reviewer.
    """

    pairs: list[ReviewPair] = []
    for manuscript in manuscript_pages:
        best_reference: ReviewPageSource | None = None
        best_score = 0.0
        for reference in reference_pages:
            score = page_similarity(manuscript.text, reference.text)
            if score > best_score or best_reference is None:
                best_reference, best_score = reference, score
        pairs.append(
            ReviewPair(
                manuscript=manuscript,
                reference=best_reference,
                similarity=best_score if best_reference is not None else 0.0,
            )
        )
    return pairs


def image_sharpness(path: Path | None) -> float:
    """How crisp a page photograph is (higher = sharper).

    Uses the variance of the Laplacian, a standard focus measure. Returns
    0.0 when the image cannot be read, so a missing photo never wins a
    duplicate contest against a readable one.
    """
    if path is None or not path.exists():
        return 0.0
    try:
        import cv2
    except ImportError:
        return 0.0
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        return 0.0
    return float(cv2.Laplacian(image, cv2.CV_64F).var())


DUPLICATE_SIMILARITY = 0.9
# Pages with less text than this cannot be judged duplicates: two unread or
# barely-read pages look identical without being the same physical page.
MIN_DUPLICATE_TOKENS = 25


@dataclass(frozen=True)
class DuplicateSetAside:
    duplicate: ReviewPageSource
    kept: ReviewPageSource

    @property
    def note(self) -> str:
        return (
            f"Set aside: “{self.duplicate.label}” is a duplicate photo of "
            f"“{self.kept.label}” (the clearer copy was kept)."
        )


def dedupe_pages(
    pages: Sequence[ReviewPageSource],
    *,
    threshold: float = DUPLICATE_SIMILARITY,
) -> tuple[list[ReviewPageSource], list[DuplicateSetAside]]:
    """Collapse duplicate photographs of the same page to the clearest one.

    Pages whose text is near-identical (similarity >= ``threshold``) are
    treated as photos of the same physical page. The copy with the sharpest
    photograph is kept; the rest are set aside and reported, never silently
    dropped.
    """
    groups: list[list[ReviewPageSource]] = []
    ungroupable: list[ReviewPageSource] = []
    for page in pages:
        if len(_tokens(page.text)) < MIN_DUPLICATE_TOKENS:
            ungroupable.append(page)
            continue
        for group in groups:
            if page_similarity(page.text, group[0].text) >= threshold:
                group.append(page)
                break
        else:
            groups.append([page])
    groups.extend([page] for page in ungroupable)

    kept_pages: list[ReviewPageSource] = []
    set_aside: list[DuplicateSetAside] = []
    for group in groups:
        best = max(group, key=lambda page: image_sharpness(page.image_path))
        kept_pages.append(best)
        set_aside.extend(
            DuplicateSetAside(duplicate=page, kept=best)
            for page in group
            if page is not best
        )
    kept_pages.sort(key=lambda page: page.number)
    return kept_pages, set_aside


def unmatched_references(
    pairs: Sequence[ReviewPair],
    reference_pages: Sequence[ReviewPageSource],
) -> list[ReviewPageSource]:
    used = {pair.reference.number for pair in pairs if pair.reference}
    return [page for page in reference_pages if page.number not in used]


def _embeddable_image(path: Path) -> io.BytesIO | None:
    """Downscale a page photograph so the Word file stays a sensible size."""
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(path) as image:
            image = image.convert("RGB")
            if image.width > _EMBED_MAX_WIDTH:
                height = round(image.height * _EMBED_MAX_WIDTH / image.width)
                image = image.resize((_EMBED_MAX_WIDTH, height))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=78)
            buffer.seek(0)
            return buffer
    except OSError:
        return None


def _fill_cell(cell, source: ReviewPageSource | None, *, heading: str) -> None:
    from docx.shared import Inches, Pt, RGBColor

    title = cell.paragraphs[0]
    run = title.add_run(heading)
    run.bold = True
    run.font.size = Pt(10)
    run.font.color.rgb = RGBColor(70, 72, 54)

    if source is None:
        cell.add_paragraph("No matching page.")
        return

    label_run = cell.add_paragraph().add_run(source.label)
    label_run.italic = True
    label_run.font.size = Pt(9)

    if source.image_path is not None and source.image_path.exists():
        buffer = _embeddable_image(source.image_path)
        if buffer is not None:
            cell.add_paragraph().add_run().add_picture(
                buffer, width=Inches(4.9)
            )

    text = source.text.strip()
    if not text:
        cell.add_paragraph("(No text was read for this page.)")
        return
    for paragraph in text.splitlines():
        cell.add_paragraph(paragraph if paragraph.strip() else "")


def _shade_cell(cell, hex_color: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear")
    shading.set(qn("w:fill"), hex_color)
    cell._tc.get_or_add_tcPr().append(shading)


def _banner(document, text: str, fill_hex: str) -> None:
    """A full-width shaded band naming which source the sheet holds."""
    from docx.shared import Pt, RGBColor

    table = document.add_table(rows=1, cols=1)
    cell = table.rows[0].cells[0]
    _shade_cell(cell, fill_hex)
    paragraph = cell.paragraphs[0]
    run = paragraph.add_run(text)
    run.bold = True
    run.font.size = Pt(14)
    run.font.color.rgb = RGBColor(255, 255, 255)


def _sheet(
    document,
    source: ReviewPageSource,
    *,
    banner_text: str,
    fill_hex: str,
    note: str | None = None,
    image_width_inches: float = 5.6,
) -> None:
    from docx.shared import Inches, Pt

    _banner(document, banner_text, fill_hex)
    label = document.add_paragraph()
    label_run = label.add_run(source.label)
    label_run.italic = True
    label_run.font.size = Pt(9)
    if note:
        note_run = document.add_paragraph().add_run(note)
        note_run.font.size = Pt(9)

    if source.image_path is not None and source.image_path.exists():
        buffer = _embeddable_image(source.image_path)
        if buffer is not None:
            document.add_paragraph().add_run().add_picture(
                buffer, width=Inches(image_width_inches)
            )

    text = source.text.strip()
    if not text:
        document.add_paragraph("(No text was read for this page.)")
        return
    for paragraph in text.splitlines():
        document.add_paragraph(paragraph if paragraph.strip() else "")


MANUSCRIPT_FILL = "464836"  # dark olive — matches the app's brand color
REFERENCE_FILL = "7A5C2E"  # warm brown, unmistakably different


def paired_sheets_docx_bytes(
    pairs: Sequence[ReviewPair],
    *,
    title: str,
    appendix: Sequence[ReviewPageSource] = (),
    notes: Sequence[str] = (),
    left_heading: str = "MANUSCRIPT — YOUR TRANSCRIPTION",
    right_heading: str = "PUBLISHED BOOK — IMPORTED TEXT",
) -> bytes:
    """One clean sheet per source: transcription page, then its book match.

    Every manuscript page gets a full page of its own (photograph plus the
    current text, including all saved corrections), immediately followed by
    a full page holding the matching reference page. The shaded banner at
    the top of each sheet says which source it is, so a reader always knows
    what they are editing.
    """
    try:
        from docx import Document
        from docx.enum.text import WD_BREAK
        from docx.shared import Inches, Pt, RGBColor
    except ImportError as exc:  # pragma: no cover - handled by readiness UI
        raise RuntimeError("Word export support is not installed.") from exc

    document = Document()
    document.core_properties.title = title
    section = document.sections[0]
    for margin in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
        setattr(section, margin, Inches(0.7))

    normal = document.styles["Normal"]
    normal.font.name = "Arial Unicode MS"
    normal.font.size = Pt(11)
    normal.font.color.rgb = RGBColor(32, 34, 30)

    heading = document.add_heading(title, level=0)
    heading.runs[0].font.name = "Arial Unicode MS"
    heading.runs[0].font.color.rgb = RGBColor(70, 72, 54)
    document.add_paragraph(
        "Each manuscript page has its own sheet, followed by a sheet with "
        "the closest matching page of the imported document. The dark "
        "olive banner marks your transcription; the brown banner marks "
        "the imported text. Edit directly in this file."
    )
    for note in notes:
        note_run = document.add_paragraph(style="List Bullet").add_run(note)
        note_run.font.size = Pt(9)

    def page_break() -> None:
        document.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    for pair in pairs:
        page_break()
        _sheet(
            document,
            pair.manuscript,
            banner_text=left_heading,
            fill_hex=MANUSCRIPT_FILL,
        )
        page_break()
        if pair.reference is not None:
            _sheet(
                document,
                pair.reference,
                banner_text=right_heading,
                fill_hex=REFERENCE_FILL,
                note=(
                    f"Closest match for “{pair.manuscript.label}” "
                    f"(text similarity {pair.similarity:.0%})."
                ),
            )
        else:
            _banner(document, right_heading, REFERENCE_FILL)
            document.add_paragraph(
                f"No matching page was found for “{pair.manuscript.label}”."
            )

    for index, source in enumerate(appendix):
        page_break()
        if index == 0:
            appendix_heading = document.add_heading(
                "Imported pages without a manuscript match", level=1
            )
            appendix_heading.runs[0].font.name = "Arial Unicode MS"
        _sheet(
            document,
            source,
            banner_text=right_heading,
            fill_hex=REFERENCE_FILL,
        )

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def side_by_side_docx_bytes(
    pairs: Sequence[ReviewPair],
    *,
    title: str,
    appendix: Sequence[ReviewPageSource] = (),
    left_heading: str = "MANUSCRIPT",
    right_heading: str = "PUBLISHED BOOK",
) -> bytes:
    """Build the editable side-by-side review document."""
    try:
        from docx import Document
        from docx.enum.section import WD_ORIENT
        from docx.enum.text import WD_BREAK
        from docx.shared import Inches, Pt, RGBColor
    except ImportError as exc:  # pragma: no cover - handled by readiness UI
        raise RuntimeError("Word export support is not installed.") from exc

    document = Document()
    document.core_properties.title = title
    section = document.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = (
        max(section.page_width, section.page_height),
        min(section.page_width, section.page_height),
    )
    for margin in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
        setattr(section, margin, Inches(0.5))

    normal = document.styles["Normal"]
    normal.font.name = "Arial Unicode MS"
    normal.font.size = Pt(10)
    normal.font.color.rgb = RGBColor(32, 34, 30)

    heading = document.add_heading(title, level=0)
    heading.runs[0].font.name = "Arial Unicode MS"
    heading.runs[0].font.color.rgb = RGBColor(70, 72, 54)
    document.add_paragraph(
        "Each sheet shows one manuscript page beside the closest matching "
        "page of the reference document. Edit the text directly in this file."
    )

    for index, pair in enumerate(pairs):
        if index:
            document.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        match_note = (
            f"Closest reference page: {pair.reference.number} "
            f"(text similarity {pair.similarity:.0%})"
            if pair.reference is not None
            else "No reference page available."
        )
        sub = document.add_heading(
            f"Sheet {index + 1} · {pair.manuscript.label}", level=1
        )
        sub.runs[0].font.name = "Arial Unicode MS"
        document.add_paragraph(match_note)

        table = document.add_table(rows=1, cols=2)
        table.autofit = False
        for cell, width in zip(table.rows[0].cells, (Inches(5.35), Inches(5.35))):
            cell.width = width
        _fill_cell(table.rows[0].cells[0], pair.manuscript, heading=left_heading)
        _fill_cell(table.rows[0].cells[1], pair.reference, heading=right_heading)

    for index, source in enumerate(appendix):
        document.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        if index == 0:
            appendix_heading = document.add_heading(
                f"{right_heading} — pages without a manuscript match", level=1
            )
            appendix_heading.runs[0].font.name = "Arial Unicode MS"
        table = document.add_table(rows=1, cols=1)
        _fill_cell(table.rows[0].cells[0], source, heading=right_heading)

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


COMPILATION_MATCH_THRESHOLD = 0.2


def _header_cell(cell, text: str, fill_hex: str) -> None:
    from docx.shared import Pt, RGBColor

    _shade_cell(cell, fill_hex)
    run = cell.paragraphs[0].add_run(text)
    run.bold = True
    run.font.size = Pt(10)
    run.font.color.rgb = RGBColor(255, 255, 255)


def _text_cell(cell, text: str) -> None:
    body = text.strip()
    if not body:
        cell.paragraphs[0].add_run("(No text was read for this page.)")
        return
    first = True
    for paragraph in body.splitlines():
        target = cell.paragraphs[0] if first else cell.add_paragraph()
        first = False
        if paragraph.strip():
            target.add_run(paragraph)


def compilation_docx_bytes(
    pairs: Sequence[ReviewPair],
    reference_pages: Sequence[ReviewPageSource],
    *,
    title: str,
    match_threshold: float = COMPILATION_MATCH_THRESHOLD,
    notes: Sequence[str] = (),
    left_heading: str = "MANUSCRIPT — YOUR TRANSCRIPTION",
    right_heading: str = "PUBLISHED BOOK — IMPORTED TEXT",
) -> bytes:
    """A text-only working copy for compiling the complete book.

    The imported document's page order is the spine: every reference page
    appears in order, and wherever a manuscript page matches it well
    enough, the two texts sit side by side so the preferred wording can be
    copied straight into the final book. Manuscript pages that matched
    nothing are collected at the end so they can still be placed by hand.
    """
    try:
        from docx import Document
        from docx.shared import Inches, Pt, RGBColor
    except ImportError as exc:  # pragma: no cover - handled by readiness UI
        raise RuntimeError("Word export support is not installed.") from exc

    document = Document()
    document.core_properties.title = title
    section = document.sections[0]
    for margin in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
        setattr(section, margin, Inches(0.7))
    normal = document.styles["Normal"]
    normal.font.name = "Arial Unicode MS"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor(32, 34, 30)

    heading = document.add_heading(title, level=0)
    heading.runs[0].font.name = "Arial Unicode MS"
    heading.runs[0].font.color.rgb = RGBColor(70, 72, 54)
    document.add_paragraph(
        "This working copy follows the imported document's page order. "
        "Where a transcription page matches, both texts sit side by side — "
        "compare them and copy the wording you want into your final book. "
        "Transcription pages that matched no imported page are listed at "
        "the end."
    )
    for note in notes:
        note_run = document.add_paragraph(style="List Bullet").add_run(note)
        note_run.font.size = Pt(9)

    matches: dict[int, list[ReviewPair]] = {}
    placed: set[int] = set()
    for pair in pairs:
        if pair.reference is not None and pair.similarity >= match_threshold:
            matches.setdefault(pair.reference.number, []).append(pair)
            placed.add(pair.manuscript.number)

    column = Inches(3.55)
    for reference in reference_pages:
        sub = document.add_heading(reference.label, level=1)
        sub.runs[0].font.name = "Arial Unicode MS"
        page_matches = matches.get(reference.number, [])
        if not page_matches:
            table = document.add_table(rows=2, cols=1)
            _header_cell(
                table.rows[0].cells[0],
                f"{right_heading} — no matching transcription page yet",
                REFERENCE_FILL,
            )
            _text_cell(table.rows[1].cells[0], reference.text)
            continue
        for index, pair in enumerate(page_matches):
            table = document.add_table(rows=2, cols=2)
            for row in table.rows:
                for cell in row.cells:
                    cell.width = column
            _header_cell(
                table.rows[0].cells[0],
                f"{left_heading} — {pair.manuscript.label} "
                f"({pair.similarity:.0%} match)",
                MANUSCRIPT_FILL,
            )
            _header_cell(table.rows[0].cells[1], right_heading, REFERENCE_FILL)
            _text_cell(table.rows[1].cells[0], pair.manuscript.text)
            _text_cell(
                table.rows[1].cells[1],
                reference.text
                if index == 0
                else "(Same imported page as above.)",
            )

    leftovers = [
        pair.manuscript
        for pair in pairs
        if pair.manuscript.number not in placed
    ]
    if leftovers:
        sub = document.add_heading(
            "Transcription pages not yet placed in the imported document",
            level=1,
        )
        sub.runs[0].font.name = "Arial Unicode MS"
        document.add_paragraph(
            "These pages had no close match — the imported document may "
            "not include them. Place them by hand where they belong."
        )
        for source in leftovers:
            table = document.add_table(rows=2, cols=1)
            _header_cell(
                table.rows[0].cells[0],
                f"{left_heading} — {source.label}",
                MANUSCRIPT_FILL,
            )
            _text_cell(table.rows[1].cells[0], source.text)

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def side_by_side_text(
    pairs: Sequence[ReviewPair],
    *,
    title: str,
    appendix: Sequence[ReviewPageSource] = (),
    left_heading: str = "MANUSCRIPT",
    right_heading: str = "PUBLISHED BOOK",
) -> str:
    """A plain-text twin of the Word document, for quick reading anywhere."""
    rule = "=" * 72
    lines: list[str] = [rule, title, rule, ""]
    for index, pair in enumerate(pairs, start=1):
        lines.append(f"SHEET {index} · {pair.manuscript.label}")
        lines.append("-" * 72)
        lines.append(f"[{left_heading}]")
        lines.append(pair.manuscript.text.strip() or "(No text read.)")
        lines.append("")
        if pair.reference is not None:
            lines.append(
                f"[{right_heading} — page {pair.reference.number}, "
                f"similarity {pair.similarity:.0%}]"
            )
            lines.append(pair.reference.text.strip() or "(No text read.)")
        else:
            lines.append(f"[{right_heading}] (no matching page)")
        lines.extend(["", rule, ""])
    if appendix:
        lines.append(f"{right_heading} — PAGES WITHOUT A MANUSCRIPT MATCH")
        lines.extend(["", rule, ""])
        for source in appendix:
            lines.append(f"[{right_heading} — {source.label}]")
            lines.append(source.text.strip() or "(No text read.)")
            lines.extend(["", rule, ""])
    return "\n".join(lines).strip() + "\n"
