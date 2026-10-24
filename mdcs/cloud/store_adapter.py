"""Reading a cloud-read book back as a ProjectStore, so it can be exported.

The pipeline in this package ends with rows: one per page, each holding the
structured reading in ``mdcs_pages.document``. Everything that turns pages
into a finished e-book — ``mdcs.complete_book``, ``mdcs.complete_book_export``
— reads a :class:`~mdcs.core.ProjectStore` instead. This module is the join
between them, and it exists so that a book read in the cloud can be
downloaded as Word or PDF without first being copied back onto a disk.

**It is an adapter, not a second store.** :class:`CloudBookStore` *is* a
``ProjectStore`` — it subclasses it and inherits every method — and it
overrides exactly three: the three that would otherwise go looking for a
page's structured reading in a file. Those serve the documents this class
loaded from the database, held in memory. Everything above them —
``layout_status``, ``effective_layout``, ``baseline_layout``, ``pages``,
``get_page`` — is the real, tested implementation, working unchanged against
readings that were never on this machine.

The manifest is written once, as an ordinary ``project.json``, into a
directory this class creates and owns. That is deliberate rather than
reluctant: it makes the object a genuine ``ProjectStore`` for the many
methods that build paths, at the cost of one small file. What is *not*
written is the page readings, which are the large part — a 731-page book is
one 350 KB manifest, and 731 documents that stay in memory.

**A page that could not be read is still a page.** The obvious query is
"every completed page", and using it would silently shorten the book: page
412 fails, page 413 becomes 412, and the finished e-book is one leaf short
with nothing to say so. So every page of the book is loaded in page order,
and the ones with no reading arrive as pages with no reading — which
``mdcs.complete_book`` already knows how to show as a visible gap. Pass
``include_unread=False`` to get the narrower behaviour deliberately.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, NamedTuple, Sequence

from mdcs.cloud import db, objects
from mdcs.core import (
    DEFAULT_BATCH_ID,
    EBOOK_BATCH_KIND,
    MANIFEST_VERSION,
    PRODUCT_EBOOK,
    ProjectStore,
    safe_display_name,
    utc_now,
)
from mdcs.complete_book import NOTICE_CHECK, NOTICE_HANDLED, NOTICE_RECORD, Notice
from mdcs.layout import LayoutDocument, keep_agreeing_lines, layout_to_plain_text

#: The one batch a cloud book becomes. ``batch_workspace()`` maps this id to
#: the store root itself, so the book's settings file lands beside the
#: manifest rather than in a nested folder that exists for one batch.
CLOUD_BATCH_ID = DEFAULT_BATCH_ID


class CloudBookError(RuntimeError):
    """Raised when a book cannot be assembled from its database rows."""


@dataclass(frozen=True)
class CloudBookFiles:
    """The finished editions produced from one assembled cloud book.

    Either edition may be ``None``, and that is the point. The two are built
    from the same assembled draft but by different machinery — Word names a
    font, PDF must embed one — so they do not fail together. Returning a pair
    and raising on the first failure meant a server with no Unicode font
    threw away a perfectly good Word file on its way to reporting that the
    PDF could not be drawn (EL-098). Whichever edition built is handed over;
    ``pdf_error`` and ``docx_error`` say why the other did not.
    """

    title: str
    docx: bytes | None = None
    pdf: bytes | None = None
    docx_error: str = ""
    pdf_error: str = ""
    #: Each included page's id and the zero-based PDF page it was set on,
    #: so a finished page can be found again beside its photograph.
    pdf_pages: dict[str, int] = field(default_factory=dict)

    @property
    def any_built(self) -> bool:
        return bool(self.docx) or bool(self.pdf)


class PageStop(NamedTuple):
    """One sheet of the finished book, as the viewer's arrows stop on it.

    The viewer under a finished book walks the book in the order the
    assembler put it in — front cover first, then the sheets as the printed
    numbers say — and needs, for each stop, only enough to name it and to
    say whether a person should look at it (EL-157). So this is ints,
    strings and flags, never the reading itself: a 1,100-sheet book is
    1,100 of these in session state, which is nothing, where 1,100 page
    documents would be the whole book held twice.

    ``page_number`` is the sheet — the row in the database and the number
    on the photograph. ``label`` is what the finished book prints on the
    sheet ("142", "xii"), or "" where it prints nothing (covers, the title
    page, blank leaves). The three counts and ``unread`` are the reasons
    "Next page to check" would stop here.
    """

    page_number: int
    label: str
    is_cover: bool
    unreadable: int
    warnings: int
    unread: bool

    @property
    def needs_a_look(self) -> bool:
        return bool(self.unreadable or self.warnings or self.unread)


#: The sheet number at the end of a cloud page's id (``<book id>-p00042``),
#: which is how :func:`_page_id` and the worker both name a page.
_SHEET_IN_PAGE_ID = re.compile(r"-p(\d+)$")


def _sheet_of(entry: Any) -> int | None:
    """The sheet (row) number an assembled entry came from, or ``None``."""
    found = _SHEET_IN_PAGE_ID.search(str(getattr(entry, "page_id", "") or ""))
    return int(found.group(1)) if found else None


def reading_order(draft: Any) -> list[PageStop]:
    """The finished book's sheets, in the order the finished book has them.

    Taken from the same assembled draft the exports and the review are
    built from, so the viewer walks exactly the book the person will
    download: a sheet the assembler set aside as a repeat photograph is
    not here, and the front cover it recognised comes first. Pure, like
    :func:`review_of`; ``book_review`` does the one expensive assembly and
    this is read off it for nothing.
    """
    stops: list[PageStop] = []
    for entry in draft.included_entries:
        sheet = _sheet_of(entry)
        if sheet is None:
            continue
        stops.append(
            PageStop(
                page_number=sheet,
                label=str(getattr(entry, "printed_label", "") or "").strip(),
                is_cover=bool(getattr(entry, "is_cover", False))
                and getattr(entry, "cover_side", None) != "back",
                unreadable=int(getattr(entry, "unreadable_spans", 0) or 0),
                warnings=len(getattr(entry, "warnings", ()) or ()),
                unread=not bool(getattr(entry, "has_reading", False)),
            )
        )
    return stops


@dataclass(frozen=True)
class ReviewSummary:
    """What the assembler found wrong, or doubtful, about one finished book.

    This exists because the pipeline page used to offer a finished book's
    Word and PDF files on the strength of its status alone. The assembler
    behind those files (``mdcs.complete_book.build_book_draft``) already
    worked out a great deal more — that two sheets were numbered out of
    order, that a sentence broke across sheets whose numbers could not be
    read so a photograph may be missing, that the photographed contents
    pages were set aside for a rebuilt table — and wrote it into
    ``draft.notices`` and each entry's ``warnings``. None of it reached the
    screen. On the owner's real book (UAT 2026-10-01) that was eleven
    notices and notes on 516 of 747 sheets, behind a button that said the
    edition was book-ready. This dataclass is the part of that work the
    page shows before it lets the files go.

    ``warned_pages`` is every sheet with a note, as (where, first words),
    so the page can say how many there are and name the first few. ``where``
    is the folio when the sheet has one and the photograph's name when it
    does not, because a sheet with no number is exactly the sheet a reader
    cannot find by number.
    """

    notices: list[str]
    warned_pages: list[tuple[str, str]]
    unreadable_places: int
    failed_pages: int
    generated_contents_pages: int
    #: The sheets in book order, for the viewer to walk (:class:`PageStop`).
    #: Carried on the review because the review is the one assembly the
    #: page keeps per version of the book; the order falls out of it free,
    #: and an order built any other way could disagree with the files.
    order: tuple[PageStop, ...] = ()
    #: Read pages whose reading is not the current reader's (EL-185): read
    #: before the reader recorded its version, or under an older one. Their
    #: finished pages set as that older reader read them — no italics, no
    #: alignment, no printed lines — so the files are a draft while any
    #: remain.
    pages_behind_reader: tuple[int, ...] = ()

    @property
    def draft_only(self) -> bool:
        """Whether the files can only ever be a draft as the book stands.

        A page with no reading is a gap in the book, and no amount of
        reading the notes closes it. Until it is read or retried the
        edition is a draft, and is named as one. So is a book with pages
        read by an older reader: a reading fix that never reached a page
        is a page the finished book still gets wrong (EL-185).
        """
        return self.failed_pages > 0 or bool(self.pages_behind_reader)

    @property
    def has_anything_to_say(self) -> bool:
        return bool(
            self.notices
            or self.warned_pages
            or self.unreadable_places
            or self.failed_pages
            or self.generated_contents_pages
        )

    # The notices by weight (``complete_book.Notice``). The page used to show
    # them in one list at one size, so the owner read "nothing is missing"
    # and "a photograph may be missing" as the same kind of news. A plain
    # string counts as something to check — nothing unclassified is tucked
    # away.
    @property
    def to_check(self) -> list[str]:
        return [n for n in self.notices if Notice.tier_of(n) == NOTICE_CHECK]

    @property
    def handled(self) -> list[str]:
        return [n for n in self.notices if Notice.tier_of(n) == NOTICE_HANDLED]

    @property
    def for_record(self) -> list[str]:
        return [n for n in self.notices if Notice.tier_of(n) == NOTICE_RECORD]


def _page_id(row: Mapping[str, Any], document: LayoutDocument | None) -> str:
    """The identity a page keeps across the pipeline and the store.

    A read page already has one: the worker put ``<book id>-p00042`` in the
    document, and reusing it means a page's reading, its row, and its store
    entry all answer to the same name. An unread page has no document, so
    the same name is composed from the row.
    """
    if document is not None and document.page_id:
        return str(document.page_id)
    return f"{row['book_id']}-p{int(row['page_number']):05d}"


def _document_from_row(
    row: Mapping[str, Any], column: str = "document"
) -> LayoutDocument | None:
    """Turn one row's ``document`` column into a validated LayoutDocument.

    The column is ``jsonb``. Drivers differ on whether that arrives as a
    parsed object or as text, so both are accepted. A row whose document
    cannot be validated is a defect worth stopping for rather than a page to
    quietly drop: the reading exists, and returning the book without it
    would present a shortened book as a complete one.

    ``column`` is ``"correction"`` for the person's corrected reading, which
    has the same shape and the same rules.
    """
    what = "reading" if column == "document" else "correction"
    value = row.get(column)
    if value in (None, "", {}):
        return None
    if isinstance(value, (str, bytes)):
        try:
            value = json.loads(value)
        except ValueError as exc:
            raise CloudBookError(
                f"Page {row.get('page_number')} holds a {what} that is not "
                "readable JSON."
            ) from exc
    if not isinstance(value, dict):
        raise CloudBookError(
            f"Page {row.get('page_number')} holds a {what} of an "
            f"unexpected shape ({type(value).__name__})."
        )
    try:
        document = LayoutDocument.model_validate(value)
    except ValueError as exc:
        raise CloudBookError(
            f"Page {row.get('page_number')} holds a {what} that does not "
            f"match the structured page format: {exc}"
        ) from exc
    # A block's printed lines are served only while they still add up to
    # its text, so the finished page is never set from lines a correction
    # rewrote away.
    return keep_agreeing_lines(document)


def _page_record(
    row: Mapping[str, Any],
    document: LayoutDocument | None,
    *,
    order: int,
    corrected: bool = False,
) -> dict[str, Any]:
    """One manifest page entry, shaped exactly as an imported page is.

    The field list mirrors ``ProjectStore.add_uploads`` deliberately. Any
    code downstream that reads a page dict must not be able to tell which of
    the two made it, or it will work on an imported book and fail on a cloud
    one for a reason nobody will find.
    """
    number = int(row["page_number"])
    name = str(row.get("source_name") or "").strip()
    now = utc_now()
    return {
        "id": _page_id(row, document),
        "batch_id": CLOUD_BATCH_ID,
        "order": order,
        "original_name": safe_display_name(name or f"Page {number}"),
        # No image file is copied here. The reading is what an e-book is
        # built from; ``download_page_images()`` fills this in for the
        # exports that also want the photograph.
        "image_file": "",
        # The store's identity for a page is its image digest, and
        # ``save_layout_extraction`` checks a document against it. Carrying
        # the document's own digest keeps that check meaningful rather than
        # inventing a value it would compare against itself.
        "sha256": document.source_sha256 if document is not None else "",
        "width": 0,
        "height": 0,
        # ``reviewed`` is what the local store sets when a correction is
        # saved, so a corrected cloud page reports itself the same way.
        "status": (
            "reviewed"
            if corrected
            else ("read" if document is not None else "uploaded")
        ),
        "ocr_confidence": None,
        "word_count": int(row.get("word_count") or 0),
        "low_confidence_count": int(row.get("unclear_count") or 0),
        "capture_quality_status": "not_assessed",
        "capture_warning_count": 0,
        "probable_clipped_edges": [],
        "reviewed": bool(corrected),
        "source_checked": False,
        "source_checked_fingerprint": None,
        "correction_stale": False,
        "last_error": (str(row.get("error")) or None) if row.get("error") else None,
        "created_at": now,
        "updated_at": now,
    }


class CloudBookStore(ProjectStore):
    """A ProjectStore whose page readings came from the pipeline database.

    Read-only by intent. Nothing here forbids a write — the inherited
    methods still work, and a caller who wants to save a correction into the
    temporary directory may — but nothing written is sent back to the
    database, and the directory is discarded with the object. Treat it as a
    view for exporting, not as a workspace. Corrections are made elsewhere
    (``mdcs.cloud.library``) and arrive here already saved, in the row's
    ``correction`` column; this class only serves them.
    """

    def __init__(
        self,
        *,
        title: str,
        rows: Sequence[Mapping[str, Any]],
        root: Path | str | None = None,
        include_unread: bool = True,
        added_keys: Iterable[str] = (),
    ) -> None:
        added = {str(key) for key in added_keys}
        self._owned_root = root is None
        resolved = (
            Path(tempfile.mkdtemp(prefix="mdcs-cloud-book-"))
            if root is None
            else Path(root)
        )
        super().__init__(resolved)

        self._documents: dict[str, LayoutDocument] = {}
        self._corrections: dict[str, LayoutDocument] = {}
        self._corrected_text: dict[str, str] = {}
        self._metadata: dict[str, dict[str, Any]] = {}
        pages: list[dict[str, Any]] = []
        order = 0
        for row in sorted(rows, key=lambda item: int(item["page_number"])):
            document = _document_from_row(row)
            if document is None and not include_unread:
                continue
            correction = (
                _document_from_row(row, "correction")
                if document is not None
                else None
            )
            order += 1
            record = _page_record(
                row, document, order=order, corrected=correction is not None
            )
            # A page from a file added to the finished book is placed by
            # its printed page number when the book is assembled (EL-142).
            # Set only when true, so every other page keeps exactly the
            # shape an imported page has.
            if str(row.get("source_key") or "") in added:
                record["added_later"] = True
            pages.append(record)
            if document is not None:
                # The document's own page_id is what the store now knows
                # this page by, so the two cannot drift apart.
                self._documents[record["id"]] = document.model_copy(
                    update={"page_id": record["id"]}
                )
                self._metadata[record["id"]] = {
                    "source": "cloud",
                    "provider": row.get("provider"),
                    "model": row.get("model"),
                    "completed_at": _as_text(row.get("completed_at")),
                    "attempts": row.get("attempts"),
                    "source_key": row.get("source_key"),
                    "source_index": row.get("source_index"),
                    "image_key": row.get("image_key"),
                    "corrected_at": _as_text(row.get("corrected_at")),
                }
            if correction is not None:
                self._corrections[record["id"]] = correction.model_copy(
                    update={"page_id": record["id"]}
                )
                self._corrected_text[record["id"]] = str(
                    row.get("corrected_text") or layout_to_plain_text(correction)
                )

        # ``safe_display_name`` caps the title at 180 characters; the older
        # cut at 80 here turned a book's full name — title, edition, volume
        # and part run to 104 characters on the real Sourcebook — into
        # "... Second Edit", which then no longer matched the detected name
        # it had been adopted from and lost the part (EL-145).
        clean_title = safe_display_name(title or db.UNTITLED_CLOUD_BOOK)
        #: What the owner called this book when they created it. It is the
        #: *last* word on the title, not the first: a title printed on the
        #: book's own title page is better evidence than a name typed into a
        #: form before the pages were seen. See :func:`book_draft`.
        self.book_title = clean_title
        # Built by hand and then put through the store's own normaliser, so
        # a mistake in this mapping fails here rather than somewhere that
        # cannot say what is wrong with it.
        manifest = self._normalize_manifest(
            {
                "schema_version": MANIFEST_VERSION,
                "title": clean_title,
                "created_at": utc_now(),
                "updated_at": utc_now(),
                "active_batch_id": CLOUD_BATCH_ID,
                "active_batch_by_product": {PRODUCT_EBOOK: CLOUD_BATCH_ID},
                "batches": [
                    {
                        "id": CLOUD_BATCH_ID,
                        "name": clean_title,
                        "kind": EBOOK_BATCH_KIND,
                        "created_at": utc_now(),
                        "description": "Read in the cloud.",
                    }
                ],
                "pages": pages,
            }
        )
        self._save_manifest(manifest)

    # -- the three overrides -------------------------------------------------

    def load_layout_extraction(self, page_id: str) -> LayoutDocument | None:
        """Serve the reading from memory instead of from a file."""
        return self._documents.get(page_id)

    def load_layout_correction(self, page_id: str) -> LayoutDocument | None:
        """The person's corrected reading, when the row carries one.

        Served from memory like the reading, and for the same reason. Where
        there is none the answer is ``None``, said explicitly so the
        inherited ``effective_layout`` and ``layout_status`` do not consult
        a directory that is always empty.
        """
        return self._corrections.get(page_id)

    def corrected_text(self, page_id: str) -> str | None:
        """The correction's plain text, for the code paths that want text.

        ``build_book_draft`` treats a ``human_review`` document as a
        correction and asks for its plain text by this name; the local
        store answers from a file it wrote when the correction was saved.
        The row carries the same text, so this answers from the row.
        """
        return self._corrected_text.get(page_id)

    def layout_extraction_metadata(self, page_id: str) -> dict[str, Any]:
        return dict(self._metadata.get(page_id, {}))

    # -- optional extras -----------------------------------------------------

    def read_page_count(self) -> int:
        """How many of this book's pages actually carry a reading."""
        return len(self._documents)

    def unread_page_ids(self) -> list[str]:
        """The pages that arrived with no reading, in page order."""
        return [
            page["id"]
            for page in self.pages(CLOUD_BATCH_ID)
            if page["id"] not in self._documents
        ]

    def download_page_images(self, page_ids: Iterable[str] | None = None) -> int:
        """Fetch the stored page photographs, for an export that wants them.

        Not done on load. A Word export defaults to text only, and pulling
        seven hundred images out of a bucket to build a document that will
        not use them is the most expensive thing this adapter could do by
        accident.
        """
        wanted = set(page_ids) if page_ids is not None else None
        fetched = 0
        manifest = self.load_manifest()
        for page in manifest["pages"]:
            page_id = page["id"]
            if wanted is not None and page_id not in wanted:
                continue
            image_key = (self._metadata.get(page_id) or {}).get("image_key")
            if not image_key:
                continue
            destination = self.raw_dir / f"{page_id}.png"
            try:
                objects.download_to(str(image_key), destination)
            except objects.ObjectStoreError:
                # A missing image is not a reason to fail an export whose
                # text is complete. The page simply has no picture.
                continue
            page["image_file"] = destination.name
            fetched += 1
        if fetched:
            self._save_manifest(manifest)
        return fetched

    def image_path_for(self, page_id: str) -> Path | None:
        """The resolver ``complete_book_export`` asks for images through."""
        try:
            page = self.get_page(page_id)
        except KeyError:
            return None
        if not page.get("image_file"):
            return None
        candidate = self.raw_dir / str(page["image_file"])
        return candidate if candidate.exists() else None

    # -- lifetime ------------------------------------------------------------

    def close(self) -> None:
        """Discard the temporary directory, if this object made one."""
        if self._owned_root and self.root.exists():
            shutil.rmtree(self.root, ignore_errors=True)

    def __enter__(self) -> "CloudBookStore":
        return self

    def __exit__(self, *exception: Any) -> None:
        self.close()


def _as_text(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def book_draft(store: CloudBookStore) -> Any:
    """Assemble the book, letting the record's title fill a blank.

    ``build_book_draft`` resolves a title in the order that respects the
    book itself: a reviewer's typed title, then the one printed on the
    book's own title page, then a generic placeholder. Only that last case
    is wrong here, because this pipeline *does* know a better name — the one
    the owner typed when they created the book — and letting a cloud-read
    book export itself as "Complete Book" would throw it away.
    """
    from mdcs.complete_book import UNTITLED_BOOK, build_book_draft

    draft = build_book_draft(store, CLOUD_BATCH_ID)
    if draft.title == UNTITLED_BOOK and store.book_title:
        draft.title = store.book_title
    return draft


def is_placeholder_title(title: str | None) -> bool:
    """Whether a stored title is the blank-box placeholder, not a name."""
    return not (title or "").strip() or (title or "").strip() == db.UNTITLED_CLOUD_BOOK


def export_title(store: CloudBookStore, draft: Any) -> str:
    """The name the downloaded files are called by.

    The book's own full name — title, edition, volume, part, read off its
    title page — when the owner left the title blank or already adopted
    that name; otherwise the name the owner typed, kept exactly. Inside the
    files the printed title governs either way (see :func:`book_draft`);
    this decides only what the file is called in a folder (EL-145).
    """
    identity = getattr(draft, "identity", None)
    detected = draft.full_name if identity is not None and identity.found else ""
    typed = (store.book_title or "").strip()
    if detected and (is_placeholder_title(typed) or typed == detected):
        return detected
    return typed or draft.full_name or draft.title


#: How many sheets are read to find the title page. Covers, a half-title,
#: the title page and the copyright page are all within the first few; a
#: book of a thousand pages must not be assembled whole to learn its name.
IDENTITY_SHEETS = 8


def detect_book_identity(book_id: str, *, sheets: int = IDENTITY_SHEETS) -> Any:
    """What the first sheets of a book say it is called.

    Builds a draft from the first ``sheets`` pages only — enough for the
    assembler to recognise the cover and the title page — and returns its
    :class:`mdcs.book_identity.BookIdentity`, empty when none was found.
    """
    from mdcs.book_identity import BookIdentity

    book = db.get_book(book_id)
    if book is None:
        raise CloudBookError(f"No such book in the pipeline: {book_id}")
    rows = db.pages_in_order(book_id)[: max(1, int(sheets))]
    if not rows:
        return BookIdentity()
    with CloudBookStore(
        title=str(book.get("title") or db.UNTITLED_CLOUD_BOOK),
        rows=rows,
        include_unread=True,
        added_keys=added_source_keys(book),
    ) as store:
        draft = book_draft(store)
    return draft.identity if draft.identity is not None else BookIdentity()


def name_book_from_pages(book_id: str) -> tuple[str, str]:
    """Let a finished book name itself from its title page (EL-145).

    Returns ``(title now, detected full name)``. The detected name is
    recorded beside the book whatever happens, empty when the pages gave
    none, so the page knows the look was made. The book is *renamed* only
    when the owner left the title blank; a typed name is never overwritten
    here, it is offered the detected one on the page and adopted by a
    click.
    """
    book = db.get_book(book_id)
    if book is None:
        raise CloudBookError(f"No such book in the pipeline: {book_id}")
    title = str(book.get("title") or "")
    identity = detect_book_identity(book_id)
    detected = identity.full_name if identity.found else ""
    db.ensure_title_columns()
    db.set_detected_title(book_id, detected)
    if detected and is_placeholder_title(title):
        db.set_book_title(book_id, detected)
        return detected, detected
    return title, detected


def load_cloud_book(
    book_id: str,
    *,
    root: Path | str | None = None,
    include_unread: bool = True,
) -> CloudBookStore:
    """Read one book out of the pipeline database as a ProjectStore.

    This is what :meth:`mdcs.core.ProjectStore.from_cloud_db` calls. It is
    two queries: the book record for its title, and its pages in page order
    with their structured readings.
    """
    book = db.get_book(book_id)
    if book is None:
        raise CloudBookError(f"No such book in the pipeline: {book_id}")
    rows = db.pages_in_order(book_id)
    if not rows:
        raise CloudBookError(
            "This book has no pages yet. It may still be being inspected."
        )
    return CloudBookStore(
        title=str(book.get("title") or "Untitled book"),
        rows=rows,
        root=root,
        include_unread=include_unread,
        added_keys=added_source_keys(book),
    )


def added_source_keys(book: Mapping[str, Any]) -> set[str]:
    """The files that were added to this book after it was first read.

    Inspection marks them in the book's ``sources`` (EL-142); assembly
    places their pages by printed page number rather than at the end.
    """
    sources = book.get("sources") or []
    if isinstance(sources, str):
        try:
            sources = json.loads(sources)
        except ValueError:
            return set()
    return {
        str(item.get("key"))
        for item in sources
        if isinstance(item, Mapping) and item.get("added")
    }


#: The default for the ``cover`` option of the export calls below: the cover
#: photograph in colour, as shot. The other value is ``"greyscale"``;
#: ``mdcs.complete_book_export.COVER_OPTIONS`` is the authority, and the
#: export functions refuse anything else. Spelled out here rather than
#: imported because the export module is imported lazily, inside the calls.
DEFAULT_COVER = "colour"


def fetch_photographs_for(store: CloudBookStore, draft: Any, *, every_page: bool) -> int:
    """Download the photographs the finished edition will actually embed.

    The finished Word and PDF reproduce the cover as its photograph, and
    nothing else as one; so by default only the recognised covers' images
    are fetched — one or two objects, not the seven hundred and forty-seven
    a whole book holds at 12–21 MB each. ``every_page=True`` is the proof
    mode, which places every page's photograph behind its text and so
    needs them all.
    """
    if every_page:
        return store.download_page_images()
    cover_ids = [
        entry.page_id for entry in draft.included_entries if entry.is_cover
    ]
    if not cover_ids:
        return 0
    return store.download_page_images(cover_ids)


def cloud_book_docx(
    book_id: str,
    *,
    include_images: bool = False,
    include_unread: bool = True,
    cover: str = DEFAULT_COVER,
) -> tuple[bytes, str]:
    """Build the Word e-book for a cloud-read book, and name the file.

    The whole path in one call: rows out of the database, into a
    ``ProjectStore``, through ``build_book_draft``, out as ``.docx``. The
    temporary directory is discarded whether or not the export succeeds.
    ``cover`` is ``"colour"`` or ``"greyscale"`` for the cover photograph.
    """
    from mdcs.complete_book_export import book_filename, complete_book_docx_bytes

    with load_cloud_book(book_id, include_unread=include_unread) as store:
        draft = book_draft(store)
        fetch_photographs_for(store, draft, every_page=include_images)
        content = complete_book_docx_bytes(
            draft,
            include_images=include_images,
            image_path_for=store.image_path_for,
            cover=cover,
        )
        return content, book_filename(export_title(store, draft), "docx")


def cloud_book_exports(
    book_id: str,
    *,
    include_images: bool = False,
    include_unread: bool = True,
    cover: str = DEFAULT_COVER,
) -> CloudBookFiles:
    """Build the editable Word edition and ready-to-share PDF together.

    The book is loaded and classified once, so its title, page sequence,
    headings, contents, footnotes, and printed folios are identical in both
    downloads. The finished edition carries the cover photograph — in
    colour as shot, or in greyscale when ``cover="greyscale"`` — and is
    otherwise typeset without source photographs. ``include_images=True``
    remains an explicit programmatic proof mode, separate from the finished
    download shown in the app.
    """
    from mdcs.complete_book_export import (
        complete_book_docx_bytes,
        complete_book_pdf_bytes,
    )

    with load_cloud_book(book_id, include_unread=include_unread) as store:
        draft = book_draft(store)
        fetch_photographs_for(store, draft, every_page=include_images)
        # The resolver answers None for any page whose photograph was not
        # fetched, so handing it over unconditionally embeds exactly the
        # photographs fetched above and no others.
        resolver = store.image_path_for

        pdf_pages: dict[str, int] = {}

        def build(maker, **extra) -> tuple[bytes | None, str]:
            try:
                return (
                    maker(
                        draft,
                        include_images=include_images,
                        image_path_for=resolver,
                        cover=cover,
                        **extra,
                    ),
                    "",
                )
            except Exception as exc:
                return None, str(exc)

        docx, docx_error = build(complete_book_docx_bytes)
        pdf, pdf_error = build(complete_book_pdf_bytes, page_map=pdf_pages)
        files = CloudBookFiles(
            title=export_title(store, draft),
            pdf_pages=pdf_pages if pdf is not None else {},
            docx=docx,
            pdf=pdf,
            docx_error=docx_error,
            pdf_error=pdf_error,
        )
        if not files.any_built:
            raise CloudBookError(docx_error or pdf_error or "Nothing built.")
        return files


#: How many words of a sheet are quoted when the sheet is named in the
#: review. Enough to recognise the page in the viewer; not a paragraph.
_FIRST_WORDS = 6


def _first_words(entry: Any) -> str:
    """The opening words of a sheet, as a reader would recognise it by.

    A sheet with no text at all — a blank, a cover with nothing readable,
    an unread page — is described rather than quoted, so the list never
    shows an empty pair of quotation marks.
    """
    for item in getattr(entry, "items", ()) or ():
        words = str(getattr(item, "text", "") or "").split()
        if words:
            quoted = " ".join(words[:_FIRST_WORDS])
            return quoted + ("…" if len(words) > _FIRST_WORDS else "")
    if not getattr(entry, "has_reading", False):
        return "no reading yet"
    return "no text on this sheet"


def _where(entry: Any) -> str:
    """How the review names a sheet: its folio, or its photograph."""
    folio = str(getattr(entry, "folio_label", "") or "").strip()
    if folio:
        return f"page {folio}"
    return f"sheet {int(getattr(entry, 'position', 0) or 0)} ({entry.name})"


#: The sentence that names pages read by an older reader (EL-185). A
#: ``check`` notice, because only the person can decide whether to pay for
#: the re-read; the page offers the button and the price.
def behind_reader_notice(pages: Sequence[int], reader: str) -> Notice:
    count = len(pages)
    one = count == 1
    return Notice(
        f"{count:,} {'page was' if one else 'pages were'} read before the "
        "reader learned italics, alignment and printed lines "
        f"(reader {reader}); {'it sets' if one else 'they set'} as plain "
        "roman. “Read those pages again” on this page brings "
        f"{'it' if one else 'them'} up to date.",
        tier=NOTICE_CHECK,
        details=tuple(f"Page {number}" for number in pages),
    )


def review_of(
    draft: Any, *, behind_reader: Sequence[int] = (), reader: str = ""
) -> ReviewSummary:
    """Reduce an assembled draft to the facts a person should see first.

    Pure: given the same draft it says the same thing, and nothing is
    loaded. ``book_review`` does the loading. Kept apart so the summary can
    be tested on a draft built in memory, and so the page's wording is
    tested against a known set of counts rather than against whatever the
    assembler happens to find in a fixture.

    ``behind_reader`` is the list of read pages whose reading is not the
    current reader's (``db.pages_behind_reader``), named here as a thing
    to check and carried on the summary for the draft rule (EL-185).
    """
    entries = list(draft.included_entries)
    behind = tuple(int(number) for number in behind_reader)
    notices = list(draft.notices)
    if behind:
        notices.append(behind_reader_notice(behind, reader or "current"))
    warned = [
        (_where(entry), _first_words(entry))
        for entry in entries
        if entry.warnings
    ]
    contents_pages = sum(bool(entry.is_toc_page) for entry in entries)
    return ReviewSummary(
        # Kept as they are, not passed through str(): a Notice is a str
        # that also knows its weight, and str() would forget it.
        notices=notices,
        warned_pages=warned,
        unreadable_places=sum(int(entry.unreadable_spans) for entry in entries),
        failed_pages=int(draft.unread_count),
        # A photographed contents page is "generated" only when the soft
        # copy really does rebuild the table in its place; left as shot,
        # there is nothing to tell the person about.
        generated_contents_pages=(
            contents_pages if (draft.regenerate_toc and draft.toc) else 0
        ),
        order=tuple(reading_order(draft)),
        pages_behind_reader=behind,
    )


def book_review(book_id: str) -> ReviewSummary:
    """Assemble the book once and report what the assembler noticed.

    This is the same ``build_book_draft`` the exports run — the same
    numbering, the same join checks, the same recognised contents pages —
    so what it reports is what the files will contain, not an estimate of
    it. On a long book it takes as long as the assembly does (about a
    minute for 750 sheets), which is why the page caches the answer per
    book and per ``updated_at`` rather than asking on every poll.

    The temporary directory the store makes is discarded with it, whether
    or not the assembly succeeds. An assembly that fails raises, exactly as
    the export would: a book that cannot be checked is a book that cannot
    be built, and the page says so instead of offering a button that would
    fail later.
    """
    from mdcs.vlm import VLM_PROMPT_VERSION

    behind = db.pages_behind_reader(book_id, VLM_PROMPT_VERSION)
    with load_cloud_book(book_id) as store:
        return review_of(
            book_draft(store), behind_reader=behind, reader=VLM_PROMPT_VERSION
        )


#: What a file is called while nobody has confirmed the review. A reader
#: who finds a file called ``Kasa Bi-draft.pdf`` in a folder months later
#: knows what it is; one called ``Kasa Bi.pdf`` believes it is the book.
DRAFT_SUFFIX = "-draft"


def export_filename(title: str, extension: str, *, signed_off: bool) -> str:
    """Name a download so the file itself says whether it was checked.

    The slug comes from ``complete_book_export.book_filename``, unchanged,
    so a signed-off cloud book is named exactly as the studio names its
    exports. Only the unconfirmed case differs, and it differs in the name
    rather than in a caption nobody downloads along with the file: until
    the person has ticked that they read the review, the file is
    ``<slug>-draft.<ext>``. The suffix goes on after the slug's own length
    cap so a long title cannot squeeze it out.
    """
    from mdcs.complete_book_export import book_filename

    named = book_filename(title, extension)
    if signed_off:
        return named
    stem, _, found_extension = named.rpartition(".")
    return f"{stem}{DRAFT_SUFFIX}.{found_extension}"


__all__ = [
    "CLOUD_BATCH_ID",
    "DEFAULT_COVER",
    "DRAFT_SUFFIX",
    "CloudBookError",
    "CloudBookFiles",
    "CloudBookStore",
    "PageStop",
    "ReviewSummary",
    "IDENTITY_SHEETS",
    "behind_reader_notice",
    "book_draft",
    "book_review",
    "cloud_book_docx",
    "cloud_book_exports",
    "detect_book_identity",
    "export_filename",
    "export_title",
    "is_placeholder_title",
    "name_book_from_pages",
    "reading_order",
    "fetch_photographs_for",
    "load_cloud_book",
    "review_of",
]


# --- the finished pages measured against their photographs ------------------


def page_number_of(page_id: str) -> int | None:
    """The page number a cloud page id encodes (``<book>-p00042`` → 42)."""

    head, sep, tail = page_id.rpartition("-p")
    if not sep or not tail.isdigit():
        return None
    return int(tail)


def _structure_pairs(document: Any, entry: Any) -> dict[str, tuple]:
    """What the reading saw on the photograph, beside what the page keeps.

    The reading is the photograph's witness here: its footnote blocks, its
    emphasised spans, whether it saw a running head and a printed page
    number (``mdcs.layout.LayoutDocument`` block kinds). The finished
    page's side comes from the entry the book was set from.
    """

    if document is None:
        return {}
    blocks = list(getattr(document, "blocks", []) or [])
    photo_footnotes = sum(1 for block in blocks if block.kind == "footnote")
    photo_emphasis = sum(
        len(getattr(block, "emphasis", []) or [])
        for block in blocks
        if block.kind != "overlay_fragment"
    )
    photo_running_head = any(
        block.kind == "page_header" and getattr(block, "role", None) == "running_header"
        for block in blocks
    )
    photo_folio = any(block.kind == "page_number" for block in blocks)

    finished_footnotes = len(getattr(entry, "footnotes", []) or [])
    finished_emphasis = sum(
        len(getattr(item, "emphasis", []) or []) for item in getattr(entry, "items", [])
    ) + sum(len(spans or []) for spans in getattr(entry, "footnote_emphasis", []) or [])
    finished_running_head = getattr(entry, "running_header", None) is not None
    finished_folio = getattr(entry, "printed_number", None) is not None

    return {
        "footnotes": (photo_footnotes, finished_footnotes),
        "emphasis": (photo_emphasis, finished_emphasis),
        "running_head": (photo_running_head, finished_running_head),
        "folio": (photo_folio, finished_folio),
    }


def cloud_book_fidelity(
    book_id: str,
    *,
    pdf: bytes,
    pdf_pages: Mapping[str, int],
    progress: Callable[[int, int], None] | None = None,
    include_unread: bool = True,
) -> Any:
    """Measure every finished page of a book against its photograph.

    ``pdf`` and ``pdf_pages`` are what :func:`cloud_book_exports` built. Each
    page's photograph is fetched from the bucket, measured, and compared
    with a rendering of the PDF page it was set on; the result is kept on
    the page's row, so the viewer and the book list can show it without
    another run. ``progress(done, total)`` is called after each page.
    Returns a :class:`mdcs.fidelity.BookFidelity`.
    """

    from mdcs import fidelity

    db.ensure_fidelity_columns()
    results: list[tuple[str, int | None, Any]] = []
    with load_cloud_book(book_id, include_unread=include_unread) as store:
        draft = book_draft(store)
        entries = [
            entry
            for entry in draft.included_entries
            if entry.page_id in pdf_pages and getattr(entry, "has_reading", False)
        ]
        for done, entry in enumerate(entries, start=1):
            metadata = store._metadata.get(entry.page_id) or {}
            image_key = metadata.get("image_key")
            # A photograph is tens of megabytes; it is streamed to a file
            # and measured from there, never read through the markers'
            # capped door, which cut it at 64 KiB and made every score a
            # "image file is truncated" (EL-159).
            if not image_key:
                if progress is not None:
                    progress(done, len(entries))
                continue
            with tempfile.TemporaryDirectory() as scratch:
                photo_path = Path(scratch) / "photo"
                try:
                    objects.download_to(str(image_key), photo_path)
                except objects.ObjectStoreError:
                    if progress is not None:
                        progress(done, len(entries))
                    continue
                photo = fidelity.measure_bytes(photo_path.read_bytes())
            finished = fidelity.measure_image(
                fidelity.render_pdf_page(pdf, int(pdf_pages[entry.page_id]))
            )
            document = store._documents.get(entry.page_id)
            result = fidelity.compare(
                photo, finished, structure=_structure_pairs(document, entry)
            )
            number = page_number_of(entry.page_id)
            if number is not None:
                payload = result.to_dict()
                payload["pdf_page"] = int(pdf_pages[entry.page_id])
                payload["printed_number"] = entry.printed_number
                # The photograph's key travels with the result so the
                # viewer can show the two pages side by side without
                # another query per page.
                payload["image_key"] = str(image_key)
                db.save_page_fidelity(book_id, number, payload)
            results.append((entry.page_id, entry.printed_number, result))
            if progress is not None:
                progress(done, len(entries))
    return fidelity.summarise(results)


# --- the book prepared without a button (EL-158) ----------------------------
#
# When a reading finishes, the workers build the Word and PDF files and the
# page map and keep them beside the photographs, under
# ``books/<id>/prepared/<stamp>/``. A visit to the finished book downloads
# them instead of building a 1,100-page book inside a browser session, which
# on the owner's volume took two to three minutes behind a spinner and did it
# again for every browser that asked. A correction changes the content stamp,
# which marks the stored files stale by itself; the page then asks for one
# rebuild, and ``building_since`` keeps two visits a moment apart from asking
# twice.
#
# The record on the book row is the one source of truth about what exists::
#
#     {"stamp": "…", "title": "…", "built_at": "…",
#      "pdf_key": "…" | None, "docx_key": "…" | None, "map_key": "…" | None,
#      "pdf_error": "", "docx_error": "", "fidelity_error": "",
#      "building_since": "…" | None, "request_error": "", "request_failed_at": …}
#
# Nothing here raises past the record. A build that fails writes why it
# failed and returns; the page shows the reason and still offers its own
# button, so a worker that cannot build the book never costs anyone the book.

#: How long a build may be "in progress" before a new request is allowed.
#: Two hours: the worker's own limit (``modal_app.prepare_book``), which a
#: first build of a 1,100-page book needs — measuring every page's lines
#: on its photograph is close to an hour, the drawing twenty minutes, the
#: scoring an hour (EL-176). Shorter than this, and the page offered a
#: second build while the first was still running.
PREPARING_TIMEOUT_MINUTES = 120

#: The file names inside a stamp's folder.
PREPARED_PDF_NAME = "book.pdf"
PREPARED_DOCX_NAME = "book.docx"
PREPARED_MAP_NAME = "pages.json"


class PreparationState(NamedTuple):
    """What the page needs to know about a book's prepared files.

    ``status`` is one of ``ready`` (the record matches the book as it is
    now and a build finished — possibly with an edition that failed, which
    the record says), ``building`` (a build was asked for recently and has
    not written its record), ``stale`` (a record exists for an earlier
    version of the book), or ``none`` (nothing has ever been recorded).
    """

    stamp: str
    record: dict | None
    status: str

    @property
    def building_since(self) -> datetime | None:
        return _moment((self.record or {}).get("building_since"))

    @property
    def built_at(self) -> datetime | None:
        return _moment((self.record or {}).get("built_at"))


def _moment(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _minutes_since(value: Any) -> float:
    moment = _moment(value)
    if moment is None:
        return float("inf")
    return (datetime.now(timezone.utc) - moment).total_seconds() / 60.0


def preparation_state(book_id: str) -> PreparationState:
    """Read the content stamp and the record, and say how they relate."""
    stamp = db.book_content_stamp(book_id)
    record = db.prepared_record(book_id)
    if not record:
        return PreparationState(stamp, None, "none")
    if record.get("stamp") == stamp and record.get("built_at"):
        return PreparationState(stamp, record, "ready")
    if _minutes_since(record.get("building_since")) < PREPARING_TIMEOUT_MINUTES:
        return PreparationState(stamp, record, "building")
    return PreparationState(stamp, record, "stale" if record.get("built_at") else "none")


def request_preparation(book_id: str) -> str:
    """Ask the workers to build the files once, if they are not already.

    Returns what happened: ``ready`` (the stored files already match the
    book), ``building`` (a build is in progress, nothing started),
    ``started`` (a build was spawned), ``unavailable`` (no Modal, or a
    request failed within the last half hour — the page keeps its own
    button), or ``failed`` (the spawn itself was refused just now; the
    reason is on the record so the page can say so).

    The record is written *before* the spawn, as a book's status is written
    before its reading is spawned (EL-101): a second visit in the same
    second reads ``building_since`` and does not spawn again.
    """
    from mdcs.cloud import ingest

    if not ingest.modal_configured():
        return "unavailable"
    db.ensure_prepared_columns()
    state = preparation_state(book_id)
    if state.status == "ready":
        return "ready"
    if state.status == "building":
        return "building"
    record = dict(state.record or {})
    if _minutes_since(record.get("request_failed_at")) < PREPARING_TIMEOUT_MINUTES:
        return "unavailable"
    now = datetime.now(timezone.utc).isoformat()
    record.update({"building_since": now, "request_error": "", "request_failed_at": None})
    db.set_prepared(book_id, record)
    try:
        where = ingest.start_preparation(book_id)
    except Exception as exc:
        record.update(
            {
                "building_since": None,
                "request_error": str(exc)[:500],
                "request_failed_at": now,
            }
        )
        db.set_prepared(book_id, record)
        return "failed"
    if where == "skipped":
        record["building_since"] = None
        db.set_prepared(book_id, record)
        return "unavailable"
    return "started"


def _older_prepared_stamps(book_id: str, keep: str) -> set[str]:
    root = objects.prepared_prefix(book_id)
    stamps: set[str] = set()
    for item in objects.list_objects(root):
        rest = item.key[len(root):]
        stamp = rest.split("/", 1)[0] if "/" in rest else ""
        if stamp and stamp != keep:
            stamps.add(stamp)
    return stamps


def prepare_and_store(book_id: str) -> dict:
    """Build the finished files, store them beside the photographs, score
    the pages, and record what was done. The worker's whole job (EL-158).

    Returns the record it wrote. Every step that can fail is caught and
    written into the record rather than raised: a worker that raised would
    be retried by Modal and bill the build again (the reasoning of EL-071),
    and the page can act on a reason where it cannot act on a traceback.
    """
    from mdcs import exporters

    now = datetime.now(timezone.utc).isoformat()
    record: dict[str, Any] = {
        "stamp": "",
        "title": "",
        "built_at": now,
        "pdf_key": None,
        "docx_key": None,
        "map_key": None,
        "pdf_error": "",
        "docx_error": "",
        "fidelity_error": "",
        "building_since": None,
        "request_error": "",
        "request_failed_at": None,
    }
    try:
        db.ensure_prepared_columns()
        # Pages read before line geometry existed are measured now, on
        # their stored images, so the finished page can be set line for
        # line without any reading being paid for again (2026-10-22). It
        # happens before the stamp is taken, because it moves the pages.
        try:
            from mdcs.cloud.geometry_backfill import backfill_book_geometry

            record["geometry"] = backfill_book_geometry(book_id).summary()
        except Exception as exc:  # noqa: BLE001 - measuring is an extra, never a gate
            record["geometry"] = f"not measured: {exc}"[:300]
        stamp = db.book_content_stamp(book_id)
        record["stamp"] = stamp
    except Exception as exc:
        record["pdf_error"] = record["docx_error"] = (
            f"The book's state could not be read from the database: {exc}"
        )
        _write_record_quietly(book_id, record)
        return record

    try:
        files = cloud_book_exports(book_id)
    except Exception as exc:
        record["pdf_error"] = record["docx_error"] = str(exc)[:1000]
        _write_record_quietly(book_id, record)
        return record

    record["title"] = files.title
    record["docx_error"] = files.docx_error
    record["pdf_error"] = files.pdf_error
    pdf = files.pdf
    pdf_pages = dict(files.pdf_pages)
    missing_fonts = exporters.book_fonts_missing()
    if pdf is not None and missing_fonts:
        # The PDF that was just drawn is set in whatever the machine fell
        # back to — DejaVu, 28% wider, every line in a different place
        # (EL-112, EL-124). A person at a laptop sees that happen; nobody
        # sees it happen on a worker, so the file is not kept and the
        # record says why. The Word edition names its face and is unharmed.
        pdf = None
        pdf_pages = {}
        record["pdf_error"] = (
            "The worker that built the book does not carry the book's "
            "typeface (missing from assets/fonts: "
            + ", ".join(missing_fonts)
            + "), so the PDF it drew was set in a substitute and was not "
            "kept. Deploy the workers with assets/fonts, or prepare the "
            "files from this page instead."
        )

    try:
        if files.docx:
            key = objects.prepared_key(book_id, stamp, PREPARED_DOCX_NAME)
            objects.put_bytes(
                key,
                files.docx,
                content_type=(
                    "application/vnd.openxmlformats-officedocument"
                    ".wordprocessingml.document"
                ),
            )
            record["docx_key"] = key
        if pdf:
            key = objects.prepared_key(book_id, stamp, PREPARED_PDF_NAME)
            objects.put_bytes(key, pdf, content_type="application/pdf")
            record["pdf_key"] = key
            # The page map is small — one integer per sheet — and is what
            # the next step (the finished page beside its photograph,
            # rendered from this PDF) will read.
            key = objects.prepared_key(book_id, stamp, PREPARED_MAP_NAME)
            objects.put_bytes(
                key,
                json.dumps(
                    {"stamp": stamp, "title": files.title, "pdf_pages": pdf_pages},
                    separators=(",", ":"),
                ).encode("utf-8"),
                content_type="application/json",
            )
            record["map_key"] = key
    except Exception as exc:
        reason = f"The finished files could not be stored: {exc}"
        if record["docx_key"] is None:
            record["docx_error"] = record["docx_error"] or reason
        if record["pdf_key"] is None:
            record["pdf_error"] = record["pdf_error"] or reason

    # The record is written the moment the files are stored, before any
    # page is scored. The scoring of a 1,100-page book is an hour, and a
    # worker that stored the files and then ran out of time while scoring
    # left no record of them: the book stayed "stale" with its finished
    # files sitting in the bucket under the right stamp, nine times in one
    # day (EL-176). Written now, a lost scoring loses only the scores'
    # tail; the pages scored so far already show, and the record says how
    # far it got.
    scoring = bool(pdf and pdf_pages)
    if scoring:
        record["fidelity_error"] = _scoring_progress(0, len(pdf_pages))
    _write_record_quietly(book_id, record)

    # With the new folder complete and recorded, the old one is removed. A
    # visit that read the old record a moment ago still finds its files
    # until it reads again.
    try:
        for old in _older_prepared_stamps(book_id, keep=stamp):
            objects.delete_prefix(objects.prepared_prefix(book_id, old))
    except Exception:
        pass

    if scoring:
        # Scores exist without anyone pressing anything: the viewer's
        # "look here" stops and the side-by-side read them off the rows.
        # A build scores for an hour; a page re-read meanwhile starts a
        # newer build, which writes its own record. This loop's notes must
        # not overwrite that record with this build's — they did, and the
        # page pointed at files the newer build had just removed (EL-184).
        # So each note first checks the record is still this build's, and
        # a superseded loop stops: the scores it saved stand per page, and
        # the newer build's loop writes the rest.
        def note_progress(done: int, total: int) -> None:
            if done % SCORING_PROGRESS_EVERY == 0 and done < total:
                if not _record_is_this_builds(book_id, stamp):
                    raise _SupersededBuild()
                record["fidelity_error"] = _scoring_progress(done, total)
                _write_record_quietly(book_id, record)

        try:
            cloud_book_fidelity(
                book_id, pdf=pdf, pdf_pages=pdf_pages, progress=note_progress
            )
            record["fidelity_error"] = ""
        except _SupersededBuild:
            return record
        except Exception as exc:
            record["fidelity_error"] = str(exc)[:1000]
        if _record_is_this_builds(book_id, stamp):
            _write_record_quietly(book_id, record)
    return record


class _SupersededBuild(Exception):
    """A newer build of the same book owns the record now."""


def _record_is_this_builds(book_id: str, stamp: str) -> bool:
    """Whether the book's record still points at this build's files.

    An unreadable record is taken as this build's: the loss of a note is
    nothing against a scoring stopped for a database hiccup.
    """
    try:
        current = db.prepared_record(book_id) or {}
    except Exception:
        return True
    return not current.get("stamp") or str(current.get("stamp")) == str(stamp)


#: How many pages are scored between two notes of progress on the record.
SCORING_PROGRESS_EVERY = 100


def _scoring_progress(done: int, total: int) -> str:
    """What the record says while the pages are being scored, so a scoring
    the worker never finished is read for what it is."""
    when = datetime.now(timezone.utc).strftime("%H:%M GMT, %Y-%m-%d")
    return (
        f"The files are ready; {done} of {total} pages have been scored against "
        f"their photographs so far (the worker was still scoring at {when})."
    )


def _write_record_quietly(book_id: str, record: dict) -> None:
    try:
        db.set_prepared(book_id, record)
    except Exception:
        # The files may well be in the bucket; what is lost is the pointer
        # to them, and the page falls back to its own button. Nothing to
        # raise to — this runs where nobody is watching.
        pass


def stored_prepared_files(record: Mapping[str, Any]) -> CloudBookFiles | None:
    """Fetch the files a record points at, or ``None`` if any is gone.

    ``None`` rather than a partial answer: a record whose PDF has vanished
    from the bucket is a record to distrust, and the page's own build is
    the honest fallback.
    """
    docx = pdf = None
    pdf_pages: dict[str, int] = {}
    if record.get("docx_key"):
        # Whole, not through the markers' 64 KiB door (EL-159).
        docx = objects.get_whole(str(record["docx_key"]))
        if not docx:
            return None
    if record.get("pdf_key"):
        pdf = objects.get_whole(str(record["pdf_key"]))
        if not pdf:
            return None
        if record.get("map_key"):
            raw = objects.get_whole(str(record["map_key"]))
            if raw:
                try:
                    pdf_pages = {
                        str(k): int(v)
                        for k, v in (json.loads(raw).get("pdf_pages") or {}).items()
                    }
                except (ValueError, AttributeError, TypeError):
                    pdf_pages = {}
    if docx is None and pdf is None:
        return None
    return CloudBookFiles(
        title=str(record.get("title") or ""),
        docx=docx,
        pdf=pdf,
        docx_error=str(record.get("docx_error") or ""),
        pdf_error=str(record.get("pdf_error") or ""),
        pdf_pages=pdf_pages,
    )


__all__ += [
    "PREPARING_TIMEOUT_MINUTES",
    "PreparationState",
    "cloud_book_fidelity",
    "page_number_of",
    "preparation_state",
    "prepare_and_store",
    "request_preparation",
    "stored_prepared_files",
]
