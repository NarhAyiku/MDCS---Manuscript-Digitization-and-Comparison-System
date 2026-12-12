"""Watching a book being read, live, from any browser.

The local pipeline's progress is a log file and a page count read back out
of a JSON manifest on one machine's disk. This one is a query, which means
the person waiting for the book does not have to be at the machine doing the
work — or even the person who started it.

Two things are drawn, and the second is the point.

**The count.** ``X / total`` with a bar, plus how many pages are being read
right now and how many could not be read. It comes from one aggregate query
per poll rather than from fetching the rows and counting them here, because
a thousand-page book polled every three seconds would otherwise be the most
expensive thing in the pipeline.

**The pages themselves, as they land.** Not at the end — as each page's row
appears. The photograph on the left, what the model read on the right, so
the first page of a long run can be checked against its original while the
seven hundredth is still being read. If the reading is wrong, that is worth
knowing four minutes in rather than forty.

Moving between those pages is two arrows, not a list to open and search: one
click, one draw, the page beside the one being looked at. What makes that
click feel like a page turn rather than a load is that each image keeps its
signed URL for half the signature's life. A URL re-signed on every render is
a different URL every three seconds, which throws away the browser's copy of
the photograph and downloads the whole thing again; a steady one is served
from the browser, and the neighbouring pages are fetched before they are
asked for.

Only the polling fragment reruns, so the surrounding page — its controls,
its uploader, anything the person has typed — is left alone while the count
climbs.
"""

from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any, Callable, Collection, Mapping, NamedTuple, Sequence

import streamlit as st

from mdcs import browser_script
from mdcs.cloud import db, ingest, library, objects
from mdcs.cloud.store_adapter import PageStop, page_number_of
from mdcs.layout import document_fingerprint
from mdcs.visitor_errors import explain

#: How often the live panel asks the database what has changed. Fast enough
#: that a page appears while a person is still looking at the previous one,
#: slow enough that a book being watched by several people is a handful of
#: cheap queries a second rather than a load problem of its own.
DEFAULT_POLL_SECONDS = 3.0

#: How many finished pages the strip under the viewer offers. The full book
#: is not listed: a seven-hundred-entry control is not a control.
RECENT_PAGE_LIMIT = 24

#: How long a minted image URL is handed out again before a fresh one is
#: signed. A URL re-signed on every render is a *different* URL every three
#: seconds, so the browser throws its copy of the photograph away and
#: downloads the whole thing again — which is why a page used to take so
#: long to appear. Holding the URL steady lets the browser keep the image,
#: and lets Streamlit leave the <img> element alone across a poll.
_URL_REUSE_FRACTION = 0.5
_URL_REUSE_FLOOR_SECONDS = 30.0

#: Read at import from the real store, so the term is right even where the
#: store itself is stood in for.
_DEFAULT_URL_TTL_SECONDS = objects.DEFAULT_DOWNLOAD_TTL_SECONDS

#: Session keys for the two things the viewer remembers between reruns.
_URL_CACHE_KEY = "_cloud_image_urls"
_LAST_ADVANCE_KEY = "_cloud_last_advance"

#: Where a finished book's sheet-order fallback is kept, per book, with the
#: ``updated_at`` it was true for — so the one query that builds it runs
#: once per version of the book, not once per page turn.
_SHEET_ORDER_KEY = "_cloud_sheet_order"

#: Session keys, per book, for the reader under a finished book (EL-157):
#: which way the viewer was last drawn, what was typed into "Go to page",
#: and the one-line answer to a jump that could not be made.
_MODE_KEY = "cloud_page_mode_{}"
_GOTO_KEY = "cloud_page_goto_{}"
_NOTE_KEY = "cloud_page_note_{}"

#: One finished page's rendering, kept per session so moving between pages
#: of a finished book does not rasterise the same page twice (EL-160). The
#: key is the one the fidelity section used to keep its own copy under, so a
#: session that spans the change does not hold two caches of the same pages.
_FINISHED_RENDERS = "cloud_fidelity_renders"

#: How many rendered pages the session keeps. A page is 100-300 KB as PNG,
#: so a dozen is a few megabytes per browser and covers a person moving back
#: and forth over the stretch of the book they are checking.
_FINISHED_RENDER_LIMIT = 12


class FinishedCopy(NamedTuple):
    """The book-ready PDF the viewer shows the finished page from (EL-160).

    ``pdf_pages`` is the exporter's map of page id to zero-based PDF page,
    as :class:`mdcs.cloud.store_adapter.CloudBookFiles` carries it. ``stale``
    says the copy was prepared before a correction that has since been saved
    — the viewer still shows it, and says so, rather than showing nothing
    while the workers build the new one. ``stamp`` is the content stamp the
    copy was built for, or empty for files built in the browser; it keeps
    renderings of one copy from being shown for another.
    """

    pdf: bytes
    pdf_pages: Mapping[str, int]
    stale: bool = False
    stamp: str = ""

    def sheet_index(self, sheet: int) -> int | None:
        """The PDF page the given sheet was set on, or ``None`` when the
        sheet is not in the finished book — a repeat set aside, a page with
        no reading."""
        for page_id, index in self.pdf_pages.items():
            if page_number_of(str(page_id)) == int(sheet):
                return int(index)
        return None

    @property
    def token(self) -> str:
        """What tells one copy's renderings from another's in the cache.

        A stored copy has its stamp. A copy built in the browser has none,
        so the bytes object itself stands in: it lives in session state for
        as long as the copy does, and a different copy is a different object.
        """
        return self.stamp or f"built-{len(self.pdf)}-{id(self.pdf)}"


def finished_page_png(book_id: str, copy: FinishedCopy, index: int) -> bytes:
    """One page of the finished book as a PNG, rendered once per session.

    Rendering a page takes on the order of 50-150 ms and the result is a
    few hundred kilobytes, so the last dozen are kept in the session and a
    page turned back to costs nothing. The cache belongs to one copy of one
    book: a different book, or a new copy of the same book after a
    correction, starts it afresh, so a stale rendering is never shown as the
    new page (EL-160).
    """
    from mdcs import fidelity

    cache = st.session_state.get(_FINISHED_RENDERS)
    owner = (str(book_id), copy.token)
    if not isinstance(cache, dict) or cache.get("owner") != owner:
        cache = {"owner": owner, "renders": {}}
        st.session_state[_FINISHED_RENDERS] = cache
    renders = cache["renders"]
    key = int(index)
    if key not in renders:
        if len(renders) >= _FINISHED_RENDER_LIMIT:
            for stale in list(renders)[: len(renders) - _FINISHED_RENDER_LIMIT + 1]:
                renders.pop(stale, None)
        renders[key] = fidelity.image_png_bytes(
            fidelity.render_pdf_page(copy.pdf, key)
        )
    return renders[key]


def go_to_sheet(book_id: str, sheet: int) -> None:
    """Make the viewer under a finished book show the given sheet.

    A click callback for anything outside the viewer that names a page —
    the fidelity summary's flagged pages, for one — so the page being
    looked at lives in one place, the viewer's own choice key, and nothing
    else keeps a page of its own (EL-160).
    """
    st.session_state[f"cloud_page_choice_{book_id}"] = int(sheet)
    st.session_state[_MODE_KEY.format(book_id)] = "book"

#: What "Go to page" understands: a printed page number ("142", "xii") or
#: a sheet ("sheet 150", "s150"). Anything else is answered, not guessed.
_SHEET_REQUEST = re.compile(r"^(?:sheet|s)\s*(\d+)$", re.IGNORECASE)

#: The two arrows, by the glyph each button shows. The keyboard script
#: below finds the buttons by this text — not by a Streamlit class name or
#: test id, which change between releases — and clicks them.
_BACK_GLYPH = "\u25c0"
_FORWARD_GLYPH = "\u25b6"

#: Runs once per page in the visitor's browser: the left and right arrow
#: keys turn the page. It is a convenience layered over the buttons, never
#: the only way to move, and it stays out of the way while a person is
#: typing in a box (the editor, "Go to page", the title). The flag on the
#: parent document keeps a fragment rerun — which rebuilds this frame —
#: from adding a second listener that would turn two pages per press.
_ARROW_KEYS_SCRIPT = f"""
<script>
(function () {{
  var doc = window.parent && window.parent.document;
  if (!doc || doc.__mdcsPageKeys) {{ return; }}
  doc.__mdcsPageKeys = true;
  doc.addEventListener("keydown", function (event) {{
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) {{ return; }}
    var target = event.target;
    var tag = target && target.tagName ? target.tagName.toUpperCase() : "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" ||
        (target && target.isContentEditable)) {{ return; }}
    var glyph = event.key === "ArrowLeft" ? "{_BACK_GLYPH}"
              : event.key === "ArrowRight" ? "{_FORWARD_GLYPH}" : "";
    if (!glyph) {{ return; }}
    var buttons = doc.querySelectorAll("button");
    for (var i = 0; i < buttons.length; i++) {{
      if ((buttons[i].textContent || "").trim() === glyph && !buttons[i].disabled) {{
        buttons[i].click();
        event.preventDefault();
        return;
      }}
    }}
  }});
}})();
</script>
"""

#: The most minted URLs kept per session before the oldest are dropped.
_URL_CACHE_LIMIT = 64

# A terminal book is a snapshot, not a live feed. Leaving the fragment on a
# three-second timer after it reaches either state keeps Streamlit's running
# indicator alive forever and also reruns controls placed around the viewer.
_TERMINAL_BOOK_STATUSES = frozenset({"complete", "failed"})

#: The words ``advance_book`` returns for a transition it actually made and
#: that are not themselves a book status. Everything else it returns is
#: either a status — which is a change only when it differs from the one the
#: panel already holds — or a reason it did nothing.
#:
#: The distinction is worth drawing because ``advance_book`` answers
#: "reading" both when it has just started the reading and when the book was
#: already reading, and only the first is a reason to fetch the record
#: again.
_ADVANCE_MOVED_THE_BOOK = frozenset(
    {
        "inspecting-again",
        "reading-again",
        "inspecting-late-arrivals",
        "abandoned",
    }
)

_STATUS_WORDS = {
    "awaiting_upload": "Waiting for the files to arrive in storage",
    "inspecting": "Working out how many pages this book has",
    "ready": "Ready to read",
    "reading": "Reading the pages",
    "complete": "Finished",
    "failed": "Stopped",
}


def upload_line(activity: ingest.UploadActivity) -> str:
    """What the browser says about the upload, in the reader's own terms.

    Worth a line of its own because the count that matters during an upload
    is not in the database yet. A book that says "45 pages" while the
    browser is on file 82 of 700 looks finished and is not — and that is
    exactly what a person watching this page was shown, with nothing to
    tell them otherwise.
    """
    if activity.expected is None:
        return ""
    stored = activity.stored or 0
    expected = activity.expected
    failed = f", {activity.failed:,} could not be sent" if activity.failed else ""
    if activity.live:
        return (
            f"Your browser is sending {expected:,} file(s) — {stored:,} "
            f"stored so far{failed}. Keep this tab open until it finishes."
        )
    if activity.finished:
        if stored < expected:
            return (
                f"Your browser sent {stored:,} of {expected:,} file(s)"
                f"{failed}. Choose the full original set again so every "
                "file returns to its numbered place."
            )
        return f"All {stored:,} file(s) arrived in storage."
    return (
        f"The browser that was sending {expected:,} file(s) stopped at "
        f"{stored:,}{failed}. This book will wait rather than read a partial "
        "upload. Choose the full original set again when you are ready."
    )


def status_line(book: Mapping[str, Any], progress: db.BookProgress) -> str:
    """One sentence saying where this book has got to.

    Written for the person who owns the book, not for the pipeline: it never
    names a table, a worker, or a status value, and when something has gone
    wrong it says what to do rather than what happened.
    """
    status = str(book.get("status") or "")
    if status == "failed":
        reason = str(book.get("error") or "").strip()
        return (
            "This book stopped before it finished. "
            + (reason if reason else "No reason was recorded.")
        )
    if status == "complete" and progress.failed:
        return (
            f"All {progress.total:,} pages were attempted. "
            f"{progress.failed:,} could not be read and can be tried again."
        )
    if status == "complete":
        return f"All {progress.total:,} pages were read."
    if status == "reading":
        return (
            f"{progress.done:,} of {progress.total:,} pages read"
            + (f", {progress.running:,} being read now" if progress.running else "")
            + (f", {progress.failed:,} failed" if progress.failed else "")
            + "."
        )
    return _STATUS_WORDS.get(status, "Working") + "."


#: How long a book may sit with nothing changing before the panel stops
#: saying "working" and starts saying what is wrong. Four minutes is chosen
#: against the pace the pipeline actually runs at: a page takes on the order
#: of fifteen seconds, so four minutes of complete stillness is not a slow
#: book, it is a stopped one. It is deliberately far shorter than
#: ``ingest.READING_STALL_SECONDS``, because the point is to tell a person
#: what is happening *while* they wait for the retry, not after it.
STALL_NOTICE_SECONDS = 240.0

#: Where each book's "nothing has changed since" mark is kept, per viewer.
_WATCH_KEY = "_cloud_book_watch"

#: Statuses where stillness means something is wrong. `awaiting_upload` is
#: left out on purpose: a book waiting for a browser already has
#: :func:`upload_line`, which knows the count the database does not.
_SHOULD_BE_MOVING = frozenset({"inspecting", "ready", "reading"})


def _still_for(
    book_id: str,
    book: Mapping[str, Any],
    progress: db.BookProgress,
    *,
    now: float | None = None,
) -> float:
    """How long this book has gone without anything changing, in seconds.

    Measured from what the panel has already fetched, so it costs no query:
    a poll that adds nothing new to the counts is itself the evidence that
    nothing happened. For a book that is not yet reading, the record's own
    ``updated_at`` is the better clock and is taken as a floor — it knows
    about the stillness that began before this tab was opened, which a
    freshly loaded panel otherwise cannot see.

    ``reading`` is excluded from that floor deliberately: a book's record is
    written once when the reading starts and not again until it ends, so its
    age grows steadily through a perfectly healthy run (the same trap
    :func:`ingest._reading_has_stalled` documents).
    """
    watched = st.session_state.get(_WATCH_KEY)
    if not isinstance(watched, dict):
        watched = {}
        st.session_state[_WATCH_KEY] = watched

    status = str(book.get("status") or "")
    mark = (
        status,
        progress.total,
        progress.done,
        progress.running,
        progress.failed,
    )
    moment = time.monotonic() if now is None else now
    seen = watched.get(book_id)
    if not isinstance(seen, tuple) or seen[0] != mark:
        watched[book_id] = (mark, moment)
        since = 0.0
    else:
        since = max(0.0, moment - float(seen[1]))

    if status != "reading":
        since = max(since, ingest._seconds_since(book.get("updated_at")))
    return since


def _minutes(seconds: float) -> str:
    """Whole minutes. Never singular: the threshold is four of them."""
    return f"{max(1, int(seconds // 60))} minutes"


def stall_notice(
    book: Mapping[str, Any], progress: db.BookProgress, still_for: float
) -> str:
    """What to tell someone whose book has stopped moving in front of them.

    The complaint this answers is not that books sometimes stop — they do,
    and the pipeline recovers them — but that a stopped book and a working
    one looked identical. "Counting the pages…" was shown for sixteen hours
    during EL-115 with nothing behind it, which is the state that makes a
    person re-upload a book that is already safely stored.

    So the sentence has to carry three things and no more: what is wrong,
    that it is being dealt with, and that nothing they sent is at risk.
    """
    status = str(book.get("status") or "")
    if status not in _SHOULD_BE_MOVING or still_for < STALL_NOTICE_SECONDS:
        return ""
    waited = _minutes(still_for)
    if status == "reading" and progress.done:
        return (
            f"Nothing new has been read for {waited}. The "
            f"{progress.done:,} page(s) already read are saved and safe. A "
            "reading that stops partway is picked up again by itself, and "
            "if the reading service refuses the work the reason will "
            "appear on this line. Nothing needs sending again."
        )
    return (
        f"Nothing has moved here for {waited}. Every file you sent is "
        "stored and safe — none of it needs sending again. A book that "
        "stops is picked up again by itself, and if the reading service "
        "refuses the work the reason will appear on this line."
    )


def _page_caption(page: Mapping[str, Any]) -> str:
    number = int(page.get("page_number") or 0)
    if page.get("status") == "failed":
        return f"Page {number} · could not be read"
    words = page.get("word_count")
    unclear = page.get("unclear_count") or 0
    parts = [f"Page {number}"]
    if page.get("error"):
        parts.append("re-read failed, earlier reading kept")
    if words:
        parts.append(f"{int(words):,} words")
    if unclear:
        parts.append(f"{int(unclear):,} unclear")
    return " · ".join(parts)


def _url_reuse_seconds() -> float:
    """How long one minted URL may be handed out again.

    Half its own life, so a URL the browser is given always has minutes of
    validity left on it, whatever the deployment sets the signature's term
    to.
    """
    settings = getattr(objects, "object_store_settings", None)
    ttl = float(_DEFAULT_URL_TTL_SECONDS)
    if settings is not None:
        try:
            resolved = settings()
        except Exception:
            resolved = None
        if resolved is not None:
            ttl = float(getattr(resolved, "download_ttl_seconds", ttl) or ttl)
    return max(_URL_REUSE_FLOOR_SECONDS, float(ttl) * _URL_REUSE_FRACTION)


def image_url(key: str) -> str:
    """A signed URL for one stored page image, steady between reruns.

    The signature is re-used until it is halfway through its life. That is
    the whole trick behind the viewer feeling immediate: the same ``src``
    means the browser serves the photograph out of its own cache, and
    Streamlit does not replace the image element on a poll.
    """
    cache = st.session_state.get(_URL_CACHE_KEY)
    if not isinstance(cache, dict):
        cache = {}
        st.session_state[_URL_CACHE_KEY] = cache
    now = time.monotonic()
    held = cache.get(key)
    if held is not None and now < held[1]:
        return str(held[0])
    url = objects.presigned_download(key)
    if len(cache) >= _URL_CACHE_LIMIT:
        for stale in sorted(cache, key=lambda item: cache[item][1])[
            : len(cache) - _URL_CACHE_LIMIT + 1
        ]:
            cache.pop(stale, None)
    cache[key] = (url, now + _url_reuse_seconds())
    return url


def _preload_images(pages: Sequence[Mapping[str, Any]]) -> None:
    """Ask the browser for the neighbouring pages before they are asked for.

    An arrow only feels like an arrow if the next photograph is already in
    the browser when it is clicked. These images are fetched at zero size,
    so they cost nothing on the page but everything is warm when the person
    moves.
    """
    tags = []
    for page in pages:
        key = page.get("image_key")
        if not key:
            continue
        try:
            tags.append(
                f'<img src="{image_url(str(key))}" alt="" '
                'width="0" height="0" loading="eager" '
                'style="position:absolute;opacity:0;pointer-events:none">'
            )
        except objects.ObjectStoreError:
            continue
    if tags:
        st.markdown("".join(tags), unsafe_allow_html=True)


def _corrected_when(value: Any) -> str:
    """" on 2 Sep 2026", or nothing when the moment is unreadable."""
    if value is None:
        return ""
    moment = value
    if not hasattr(moment, "strftime"):
        try:
            moment = datetime.fromisoformat(str(value))
        except ValueError:
            return ""
    return f" on {moment.strftime('%-d %b %Y')}"


def _editing_key(page: Mapping[str, Any]) -> str:
    return (
        f"cloud_page_editing_{page.get('book_id')}_{page.get('page_number')}"
    )


def _set_editing(key: str, value: bool) -> None:
    """A click callback. It runs before the next draw, which is the only
    time session state may be changed for a draw to read."""
    st.session_state[key] = value


def _forget_typed(keys: Sequence[str], editing_key: str) -> None:
    """Cancel: drop what was typed, so the editor opens on the saved text."""
    for key in keys:
        st.session_state.pop(key, None)
    st.session_state[editing_key] = False


def _editor_height(text: str) -> int:
    lines = text.count("\n") + max(1, len(text) // 70) + 1
    return max(90, min(420, 26 * lines))


def _render_page_editor(
    page: Mapping[str, Any],
    editing_key: str,
    *,
    on_changed: Callable[[], None] | None,
) -> None:
    """One text box per section of the page, and three ways out.

    The sections are the reader's own blocks — headings, paragraphs,
    footnotes — rather than one box holding the whole page, so a correction
    keeps the page's structure and the finished book keeps its footnotes.
    Where the reader marked a section unclear, the box says so and carries
    the reader's note about what it could see. A section the reader gave
    the printed lines of is edited line by line — one line of the box per
    line of the page — and saved as lines, so the finished page keeps its
    line endings after a correction; a section without lines is edited
    whole, as before.
    """
    book_id = str(page.get("book_id"))
    number = int(page.get("page_number") or 0)
    back_key = f"cloud_page_edit_back_{book_id}_{number}"
    try:
        row = db.get_page(book_id, number)
        reading, previous = library.page_documents(row or {})
    except Exception as exc:
        st.error(f"This page could not be opened for editing: {explain(exc)}")
        st.button("Back", key=back_key, on_click=_set_editing, args=(editing_key, False))
        return
    if reading is None:
        st.caption("This page's reading has no sections to edit.")
        st.button("Back", key=back_key, on_click=_set_editing, args=(editing_key, False))
        return

    current = previous or reading
    blocks = library.editable_blocks(current)
    # The saved text is part of every box's identity, so a box that was
    # typed into is forgotten the moment a different saved text is shown
    # in its place.
    stamp = document_fingerprint(current)[:10]
    st.caption(
        "Fix what the reader could not make out. ⟦unclear⟧ marks a word "
        "it did not guess at: put the word from the photograph in its "
        "place, or leave it and the finished book shows [...] there."
    )
    typed: dict[str, str] = {}
    typed_lines: dict[str, str] = {}
    confirmed: list[str] = []
    widget_keys: list[str] = []
    for block in blocks:
        key = f"cloud_block_{book_id}_{number}_{stamp}_{block.id}"
        widget_keys.append(key)
        title = block.title + (
            " · marked unclear by the reader" if block.needs_review else ""
        )
        if block.lines:
            # The lines as printed, one per line of the box. What is saved
            # is the lines, and the text they make; the library splits the
            # box on its newlines and drops the empty ones.
            typed_lines[block.id] = st.text_area(
                f"{title} · Printed lines — one per line",
                value=block.lines_text,
                key=key,
                height=_editor_height(block.lines_text),
                help=block.note or None,
            )
        else:
            typed[block.id] = st.text_area(
                title,
                value=block.text,
                key=key,
                height=_editor_height(block.text),
                help=block.note or None,
            )
        if block.needs_review:
            ok_key = f"cloud_block_ok_{book_id}_{number}_{stamp}_{block.id}"
            widget_keys.append(ok_key)
            if st.checkbox(
                "It reads correctly as it stands",
                key=ok_key,
                help="Clears the reader's mark without changing the words.",
            ):
                confirmed.append(block.id)

    if typed_lines:
        st.caption(
            "Line endings are kept as printed: each line of a printed-lines "
            "box is one line of the page, and the finished page sets them "
            "line for line."
        )

    save_column, cancel_column, restore_column = st.columns(3)
    saved = save_column.button(
        "Save the corrected text",
        type="primary",
        key=f"cloud_page_save_{book_id}_{number}",
        width="stretch",
    )
    cancel_column.button(
        "Cancel",
        key=f"cloud_page_cancel_{book_id}_{number}",
        width="stretch",
        on_click=_forget_typed,
        args=(tuple(widget_keys), editing_key),
    )
    restore = previous is not None and restore_column.button(
        "Use the reader's text again",
        key=f"cloud_page_restore_{book_id}_{number}",
        width="stretch",
        help=(
            "Sets your corrections aside. The reader's own text comes "
            "back, marks and all."
        ),
    )
    if saved:
        try:
            outcome = library.save_page_correction(
                book_id, number, typed, confirmed=confirmed, lines=typed_lines
            )
        except Exception as exc:
            st.error(f"The correction could not be saved: {explain(exc)}")
            return
        st.session_state[editing_key] = False
        if outcome.changed and on_changed is not None:
            on_changed()
        st.rerun()
    if restore:
        try:
            library.discard_page_correction(book_id, number)
        except Exception as exc:
            st.error(f"The reader's text could not be brought back: {explain(exc)}")
            return
        st.session_state[editing_key] = False
        if on_changed is not None:
            on_changed()
        st.rerun()


def _score_line(score: Mapping[str, Any] | None) -> str:
    """"87 of 100 · The finished page has 2 fewer lines than the photograph."

    The number and the first two notes, which is what a person deciding
    whether to look closer needs; the full list is on the page's row.
    """
    if not score:
        return ""
    try:
        number = int(score.get("score", 0))
    except (TypeError, ValueError):
        return ""
    notes = [str(note).strip() for note in (score.get("notes") or []) if str(note).strip()]
    return " · ".join([f"{number} of 100", *notes[:2]])


def _render_finished_page(
    page: Mapping[str, Any],
    copy: FinishedCopy,
    index: int,
    *,
    score: Mapping[str, Any] | None,
) -> None:
    """The page as the finished book sets it, rendered from the PDF.

    What the owner asked to see beside the photograph (EL-160): the italics,
    how the (i)-(iv) sit under their paragraph, the page number, the title —
    the typeset page, not the words alone. A copy prepared before a
    correction is still shown, and says so, until the new one is ready.
    """
    book_id = str(page.get("book_id"))
    try:
        png = finished_page_png(book_id, copy, index)
    except Exception as exc:
        st.caption(f"The finished page could not be drawn just now: {explain(exc)}")
        return
    st.image(png, caption="The finished page", width="stretch")
    if copy.stale:
        st.caption(
            "This page was prepared before your correction; a new copy is "
            "being prepared and will take its place here."
        )
    line = _score_line(score)
    if line:
        st.caption(line)


def render_page_preview(
    page: Mapping[str, Any],
    *,
    preload: Sequence[Mapping[str, Any]] = (),
    editable: bool = False,
    on_changed: Callable[[], None] | None = None,
    finished: FinishedCopy | None = None,
    score: Mapping[str, Any] | None = None,
) -> None:
    """Draw one finished page: the photograph beside what was read from it.

    The image comes from a short-lived signed URL, so the picture is never
    copied through the application and a URL scraped out of the page stops
    working within the quarter hour. ``preload`` names the pages a person is
    one click away from, and their images are fetched now rather than then.

    With ``editable`` the text can be corrected in place, section by
    section; ``on_changed`` is told when a correction was saved or set
    aside, so whatever was built from the old text can be forgotten.

    With ``finished`` — the book-ready PDF — the right-hand side is the
    page as the finished book sets it, rendered from that PDF, rather than
    the plain text (EL-160); ``score`` is the page's fidelity row, shown
    beneath it as a number and a sentence. The editor still opens on the
    text, below the picture, so the correction is made against the page it
    will change. A sheet the PDF does not have — a repeat set aside, a page
    with no reading — falls back to the text, with a line saying why.
    """
    image_column, text_column = st.columns(2, gap="medium")
    with image_column:
        image_key = page.get("image_key")
        if image_key:
            try:
                st.image(
                    image_url(str(image_key)),
                    caption=_page_caption(page),
                    width="stretch",
                )
            except objects.ObjectStoreError:
                st.caption(
                    "The stored image of this page could not be reached "
                    "just now."
                )
        else:
            st.caption("No image was stored for this page.")
        if preload:
            _preload_images(preload)
    with text_column:
        if page.get("status") == "failed":
            st.warning(
                "This page could not be read. "
                + str(page.get("error") or "No reason was recorded.")
            )
            st.caption(
                "Nothing was written over it — it can be read again once "
                "the reason is cleared."
            )
            return
        if page.get("status") == "done" and page.get("error"):
            # The page was sent back to the reader and the second reading
            # failed (EL-185): the earlier reading stands, and the person
            # is told rather than left to wonder why the page is unchanged.
            st.warning(
                "This page could not be read again: "
                + str(page.get("error"))
                + " Its earlier reading is kept below."
            )
        editing_key = _editing_key(page)
        editing = editable and bool(st.session_state.get(editing_key))
        index = (
            finished.sheet_index(int(page.get("page_number") or 0))
            if finished is not None
            else None
        )
        if finished is not None and index is not None:
            # The finished page stays on screen while its text is edited
            # below it: the correction is made against the page it changes.
            _render_finished_page(page, finished, index, score=score)
            if editing:
                _render_page_editor(page, editing_key, on_changed=on_changed)
                return
        elif editing:
            _render_page_editor(page, editing_key, on_changed=on_changed)
            return
        corrected = str(page.get("corrected_text") or "").strip()
        text = corrected or str(page.get("text") or "").strip()
        if index is None:
            if not text:
                st.caption("This page was read as blank.")
                return
            st.text_area(
                f"Page {int(page.get('page_number') or 0)}",
                value=text,
                height=380,
                disabled=True,
                label_visibility="collapsed",
                key=f"cloud_page_text_{page.get('book_id')}_{page.get('page_number')}",
            )
            if editable:
                # Only under a finished book: while the book is still being
                # read there are no files to wait for, and the strip stays
                # the strip it was.
                st.caption(
                    "The finished page appears here once the book-ready "
                    "files are prepared."
                    if finished is None
                    else "This sheet is not in the finished book, so its "
                    "text is shown instead."
                )
            line = _score_line(score)
            if line:
                st.caption(line)
        source = " · ".join(
            part
            for part in (page.get("provider"), page.get("model"))
            if part
        )
        if corrected:
            st.caption(
                f"Corrected by hand{_corrected_when(page.get('corrected_at'))}"
                + (f" · first read by {source}" if source else "")
            )
        elif source:
            st.caption(f"Read by {source}")
        if editable:
            st.button(
                "Correct this page",
                key=f"cloud_page_edit_{page.get('book_id')}_{page.get('page_number')}",
                on_click=_set_editing,
                args=(editing_key, True),
                help=(
                    "Fix words the reader could not make out. The reader's "
                    "own text is kept and can be brought back."
                ),
            )


def render_progress(book: Mapping[str, Any], progress: db.BookProgress) -> None:
    """The bar and the counts."""
    total = int(book.get("total_pages") or progress.total or 0)
    finished = progress.finished
    label = (
        f"{finished:,} / {total:,} pages"
        if total
        else "Counting the pages…"
    )
    st.progress(progress.fraction if total else 0.0, text=label)
    read_column, reading_column, failed_column = st.columns(3)
    read_column.metric("Read", f"{progress.done:,}")
    reading_column.metric("Being read", f"{progress.running:,}")
    failed_column.metric("Could not be read", f"{progress.failed:,}")


def _render_recent_pages(book_id: str) -> None:
    """The strip under a book that is still being read: the latest pages.

    Newest page first, the arrows walking the two dozen that finished most
    recently. This is the poll's shape and it is deliberately unchanged by
    the whole-book reader below it: one light query, no document, every
    two or three seconds (EL-157).
    """
    finished = db.completed_pages(book_id, limit=RECENT_PAGE_LIMIT)
    if not finished:
        st.caption(
            "The first page will appear here as soon as it has been "
            "read — you do not have to wait for the whole book."
        )
        return

    st.divider()
    pages_by_number = {
        int(page["page_number"]): page for page in finished
    }
    # ``finished`` is newest-first; the arrows walk the book, so they
    # walk page numbers.
    numbers = sorted(pages_by_number)
    newest = int(finished[0]["page_number"])
    choice_key = f"cloud_page_choice_{book_id}"
    # The strip is drawn while the book is being read; the first draw of the
    # finished book starts again from the beginning, so the mode is noted.
    st.session_state[_MODE_KEY.format(book_id)] = "recent"
    chosen = st.session_state.get(choice_key)
    if not isinstance(chosen, int) or chosen not in pages_by_number:
        chosen = newest
    position = numbers.index(chosen)
    st.session_state[choice_key] = numbers[position]

    _render_arrows(book_id, numbers, position)
    _render_position(
        f"Page {numbers[position]:,}",
        f"{position + 1} of {len(numbers)} read",
    )
    if len(numbers) >= RECENT_PAGE_LIMIT:
        st.caption(
            "The arrows walk the pages that finished most recently; "
            "the whole book can be read through once it is finished."
        )
    _offer_arrow_keys()
    render_page_preview(
        pages_by_number[numbers[position]],
        preload=[
            pages_by_number[numbers[offset]]
            for offset in (position - 1, position + 1)
            if 0 <= offset < len(numbers)
        ],
    )


def _step(choice_key: str, order: Sequence[int], offset: int) -> None:
    """Move the choice by ``offset`` stops, staying inside the book.

    The move is made in the click's own callback, which Streamlit runs
    before the panel is drawn again. So the single rerun a click already
    costs is the one that draws the new page — there is no second pass,
    and both arrows are drawn knowing where they now are.
    """
    here = st.session_state.get(choice_key)
    index = order.index(here) if here in order else len(order) - 1
    st.session_state[choice_key] = order[
        max(0, min(len(order) - 1, index + offset))
    ]


def _render_arrows(book_id: str, numbers: Sequence[int], position: int) -> None:
    """The two arrows, drawn knowing where in the book they stand."""
    choice_key = f"cloud_page_choice_{book_id}"
    back_column, _, forward_column = st.columns(
        (1, 6, 1), vertical_alignment="center"
    )
    back_column.button(
        _BACK_GLYPH,
        key=f"cloud_page_back_{book_id}",
        disabled=position == 0,
        width="stretch",
        help="The page before this one (or press the left arrow key)",
        on_click=_step,
        args=(choice_key, tuple(numbers), -1),
    )
    forward_column.button(
        _FORWARD_GLYPH,
        key=f"cloud_page_forward_{book_id}",
        disabled=position >= len(numbers) - 1,
        width="stretch",
        help="The page after this one (or press the right arrow key)",
        on_click=_step,
        args=(choice_key, tuple(numbers), 1),
    )


def _render_position(name: str, place: str) -> None:
    """"Page 142 · sheet 150" and, quieter, "23 of 747"."""
    st.markdown(
        f"<div style='text-align:center'>{name}"
        f"<span style='opacity:0.55'> · {place}</span></div>",
        unsafe_allow_html=True,
    )


def _offer_arrow_keys() -> None:
    """Let the left and right arrow keys press the arrows.

    A browser that will not take the script loses the shortcut and nothing
    else; the buttons are still there. The failure is said, not swallowed
    (EL-149).
    """
    try:
        browser_script.run_in_browser(_ARROW_KEYS_SCRIPT)
    except Exception:
        st.caption("The arrow keys are not available in this browser; the buttons are.")


def _sheet_order(book_id: str, book: Mapping[str, Any]) -> list[PageStop]:
    """The finished sheets in sheet-number order, for before the book's own
    order is known.

    One short query per version of the book: the answer is kept in the
    session against the book's ``updated_at`` and read back on every page
    turn until the book changes.
    """
    held = st.session_state.get(_SHEET_ORDER_KEY)
    if not isinstance(held, dict):
        held = {}
        st.session_state[_SHEET_ORDER_KEY] = held
    stamp = str(book.get("updated_at") or "")
    kept = held.get(book_id)
    if isinstance(kept, tuple) and kept[0] == stamp:
        return list(kept[1])
    stops = [
        PageStop(
            page_number=int(row["page_number"]),
            label="",
            is_cover=False,
            unreadable=int(row.get("unclear_count") or 0),
            warnings=0,
            unread=str(row.get("status") or "") == "failed",
        )
        for row in db.finished_page_numbers(book_id)
    ]
    held[book_id] = (stamp, tuple(stops))
    return stops


def _jump_to_check(
    choice_key: str,
    note_key: str,
    numbers: Sequence[int],
    wanted: Sequence[int],
    direction: int,
) -> None:
    """Move to the next (or previous) sheet somebody should look at."""
    here = st.session_state.get(choice_key)
    index = numbers.index(here) if here in numbers else 0
    candidates = (
        range(index + 1, len(numbers))
        if direction > 0
        else range(index - 1, -1, -1)
    )
    for candidate in candidates:
        if numbers[candidate] in wanted:
            st.session_state[choice_key] = numbers[candidate]
            return
    st.session_state[note_key] = (
        "No more pages to check after this one."
        if direction > 0
        else "No pages to check before this one."
    )


def _go_to_page(
    choice_key: str,
    goto_key: str,
    note_key: str,
    stops: Sequence[PageStop],
) -> None:
    """Jump to what was typed: a printed page number, or "sheet 150"."""
    typed = str(st.session_state.get(goto_key) or "").strip()
    st.session_state[goto_key] = ""
    if not typed:
        return
    asked_sheet = _SHEET_REQUEST.match(typed)
    if asked_sheet:
        sheet = int(asked_sheet.group(1))
        if any(stop.page_number == sheet for stop in stops):
            st.session_state[choice_key] = sheet
        else:
            st.session_state[note_key] = f"There is no sheet {sheet:,} in this book."
        return
    wanted = typed.lower()
    for stop in stops:
        if stop.label and stop.label.lower() == wanted:
            st.session_state[choice_key] = stop.page_number
            return
    # No sheet prints that number. A bare number can still mean a sheet —
    # in a book with no printed numbers it is the only number there is.
    if typed.isdigit() and any(stop.page_number == int(typed) for stop in stops):
        st.session_state[choice_key] = int(typed)
        return
    st.session_state[note_key] = (
        f"No page in this book is numbered {typed}. To go by sheet, type "
        f"\u201csheet {typed}\u201d." if typed.isdigit()
        else f"No page in this book is numbered {typed}."
    )


def _render_whole_book(
    book_id: str,
    book: Mapping[str, Any],
    *,
    order: Sequence[PageStop] | None,
    flagged_pages: Collection[int],
    on_page_changed: Callable[[], None] | None,
    finished: FinishedCopy | None = None,
    scores: Mapping[int, Mapping[str, Any]] | None = None,
) -> None:
    """The book itself, under a book that has finished (EL-157).

    What the owner asked for, in their words: "it should first take you to
    page 1 — the beginning of the book, the cover — so that you see where
    it starts from", and then let them "scroll through the book or skip
    through page by page, to see where you need correction". So this opens
    on the first sheet of the assembled book, walks every sheet in that
    order, and offers two ways to skip: to a page by its number, and to the
    next page that has something to check.

    What it costs: the order comes in from the review the page already
    keeps, and each page turn is one light query for the sheet shown and
    the two beside it. The structured document is never fetched here.

    With ``finished`` the right-hand side is the page as the book sets it
    (EL-160), rendered from the PDF once per session and page. Only the
    sheet on screen is rendered: the neighbours' photographs are preloaded
    because the browser fetches them for free in the background, but a
    rendering is done here, on the draw, so rendering the neighbours too
    would add their cost to every page turn rather than hide it.
    """
    stops = list(order) if order else _sheet_order(book_id, book)
    if not stops:
        st.caption("No page of this book has been read yet.")
        return

    st.divider()
    numbers = [stop.page_number for stop in stops]
    index_of = {number: index for index, number in enumerate(numbers)}
    first = next(
        (index for index, stop in enumerate(stops) if stop.is_cover), 0
    )
    choice_key = f"cloud_page_choice_{book_id}"
    mode_key = _MODE_KEY.format(book_id)
    note_key = _NOTE_KEY.format(book_id)
    goto_key = _GOTO_KEY.format(book_id)
    # The first time the finished book is drawn, it opens at the beginning
    # — whatever page the strip was left on while it was being read.
    chosen = st.session_state.get(choice_key)
    if (
        st.session_state.get(mode_key) != "book"
        or not isinstance(chosen, int)
        or chosen not in index_of
    ):
        chosen = numbers[first]
    st.session_state[mode_key] = "book"
    st.session_state[choice_key] = chosen
    position = index_of[chosen]
    stop = stops[position]

    to_check = {
        s.page_number
        for s in stops
        if s.needs_a_look or s.page_number in flagged_pages
    }

    _render_arrows(book_id, numbers, position)
    name = (
        f"Page {stop.label} · sheet {stop.page_number:,}"
        if stop.label
        else f"Sheet {stop.page_number:,}"
    )
    _render_position(name, f"{position + 1} of {len(numbers)}")

    previous_column, goto_column, next_column = st.columns(
        (2, 3, 2), vertical_alignment="bottom"
    )
    previous_column.button(
        "Previous to check",
        key=f"cloud_page_previous_check_{book_id}",
        width="stretch",
        disabled=not to_check,
        help="Back to the nearest earlier page with something to look at.",
        on_click=_jump_to_check,
        args=(choice_key, note_key, tuple(numbers), frozenset(to_check), -1),
    )
    goto_column.text_input(
        "Go to page",
        key=goto_key,
        placeholder="142, or sheet 150",
        help=(
            "A printed page number as the book prints it, or \u201csheet "
            "150\u201d for the 150th photograph."
        ),
        on_change=_go_to_page,
        args=(choice_key, goto_key, note_key, tuple(stops)),
    )
    next_column.button(
        "Next page to check",
        key=f"cloud_page_next_check_{book_id}",
        width="stretch",
        disabled=not to_check,
        help=(
            "On to the nearest later page with an unreadable place, a note "
            "from the assembler, no reading, or a low score beside its "
            "photograph."
        ),
        on_click=_jump_to_check,
        args=(choice_key, note_key, tuple(numbers), frozenset(to_check), 1),
    )
    note = st.session_state.pop(note_key, None)
    if note:
        st.caption(str(note))
    if not order:
        st.caption(
            "The pages are in sheet order for now. Once the book has been "
            "checked above, they follow the book's own order: the cover "
            "first, then its printed page numbers."
        )
    elif to_check:
        st.caption(
            f"{len(to_check):,} of {len(numbers):,} pages have something "
            "to check."
        )
    _offer_arrow_keys()

    # The page on screen and the one on either side of it, in one query, so
    # the neighbours' photographs are in the browser before they are asked
    # for and a page turn feels like a page turn.
    wanted = [
        numbers[offset]
        for offset in (position - 1, position, position + 1)
        if 0 <= offset < len(numbers)
    ]
    try:
        rows = {
            int(row["page_number"]): row
            for row in db.pages_by_number(book_id, wanted)
        }
    except Exception as exc:
        st.caption(f"This page could not be fetched just now: {explain(exc)}")
        return
    page = rows.get(chosen)
    if page is None:
        st.caption(
            f"Sheet {chosen:,} is in the book's order but not in the "
            "database any more."
        )
        return
    render_page_preview(
        page,
        preload=[rows[number] for number in wanted if number != chosen and number in rows],
        editable=True,
        on_changed=on_page_changed,
        finished=finished,
        score=(scores or {}).get(chosen),
    )


def forget_reader(book_id: str) -> None:
    """Drop what this browser remembers about reading one book's pages."""
    for key in (
        f"cloud_page_choice_{book_id}",
        _MODE_KEY.format(book_id),
        _GOTO_KEY.format(book_id),
        _NOTE_KEY.format(book_id),
    ):
        st.session_state.pop(key, None)
    held = st.session_state.get(_SHEET_ORDER_KEY)
    if isinstance(held, dict):
        held.pop(book_id, None)
    renders = st.session_state.get(_FINISHED_RENDERS)
    if isinstance(renders, dict) and (renders.get("owner") or ("",))[0] == book_id:
        st.session_state.pop(_FINISHED_RENDERS, None)


def _advance_is_due(book_id: str, poll_seconds: float) -> bool:
    """Whether this run of the panel should also push the book along.

    The pipeline's clock is the poll, not the person. Without this, every
    arrow click waited on a full pass of :func:`ingest.advance_book` — a
    round trip to the database and the object store — before it was allowed
    to draw the page that was already in hand.
    """
    due = st.session_state.get(_LAST_ADVANCE_KEY)
    if not isinstance(due, dict):
        due = {}
        st.session_state[_LAST_ADVANCE_KEY] = due
    now = time.monotonic()
    if now < float(due.get(book_id, 0.0)):
        return False
    # Three quarters of the interval, not all of it: a poll that arrives a
    # hair early must still count as the clock ticking, or the book would
    # advance every second poll instead of every one.
    due[book_id] = now + max(0.0, float(poll_seconds) * 0.75)
    return True


def render_book_dashboard(
    book_id: str,
    *,
    poll_seconds: float = DEFAULT_POLL_SECONDS,
    advance: bool = True,
    on_missing: Callable[[], None] | None = None,
    keep_live: bool = False,
    on_page_changed: Callable[[], None] | None = None,
    order: Sequence[PageStop] | None = None,
    flagged_pages: Collection[int] = (),
    finished: FinishedCopy | None = None,
    scores: Mapping[int, Mapping[str, Any]] | None = None,
    under_counters: Callable[[Mapping[str, Any], db.BookProgress], None] | None = None,
) -> None:
    """Watch one book, live, and keep it moving while anyone is watching.

    ``under_counters`` is drawn right after the Read / Being read / Could
    not be read counters, with the book row and the progress just counted:
    the place for anything that qualifies those counts, such as how many of
    the read pages an older reader read (EL-185).

    ``advance`` is what makes the upload panel's "you can close this tab"
    promise true in a deployment with no Modal and no cron: each poll asks
    :func:`mdcs.cloud.ingest.advance_book` whether the book is due for its
    next stage. That call is a no-op unless the book's own recorded state
    says otherwise, so several people watching the same book do not start
    the same work several times.

    Only this fragment reruns on the poll. Anything else on the page — a
    half-typed title, an open uploader — is untouched.

    ``keep_live`` is for the one case where that is not enough: a book that
    has already finished, with an upload panel open above it adding more
    pages. A finished book normally stops polling and crosses the boundary
    with one **whole-app** rerun, and a whole-app rerun re-draws the page
    around the panel — which destroys the iframe and every file it had not
    sent yet. Set this while a panel is open and the fragment keeps polling
    instead, so the new pages are noticed without the rerun that would lose
    them.

    ``on_page_changed`` is called when somebody corrects a page's text or
    sets a correction aside. Pages can be corrected only once the panel has
    stopped polling — a finished book — because an editor that is redrawn
    every three seconds is not an editor.

    Once the panel has stopped polling it also stops being a strip of the
    latest pages and becomes the book (EL-157): it opens on the first sheet
    — the front cover when the assembler recognised one — and the arrows
    walk every sheet in the order the finished book has them. ``order`` is
    that order, as :func:`mdcs.cloud.store_adapter.reading_order` reads it
    off the assembled draft; the page passes it from the review it already
    keeps, so it costs this panel nothing. Without it the sheets are walked
    in sheet-number order and the panel says so. ``flagged_pages`` names
    the sheets whose finished page scored below the fidelity line, so
    "Next page to check" stops at them too.

    ``finished`` is the book-ready PDF, when the page has one in hand; under
    a finished book the viewer then shows each sheet as the book sets it
    beside its photograph, with its ``scores`` row beneath (EL-160). It is
    used only once the panel has stopped polling: a book still being read
    has no finished pages, and nothing is rendered on the poll.
    """

    try:
        initial_book = db.get_book(book_id)
    except Exception as exc:
        st.error(f"The book library did not answer: {explain(exc)}")
        return
    run_every = (
        None
        if initial_book is None
        or (
            not keep_live
            and str(initial_book.get("status") or "")
            in _TERMINAL_BOOK_STATUSES
        )
        else poll_seconds
    )
    editable = run_every is None and initial_book is not None

    @st.fragment(run_every=run_every)
    def _panel() -> None:
        try:
            book = db.get_book(book_id)
        except Exception as exc:
            st.caption(f"Waiting for the book library: {explain(exc)}")
            return
        if book is None:
            if on_missing is not None:
                on_missing()
            else:
                st.info("This book is no longer in the pipeline.")
            return

        if advance and run_every is not None and _advance_is_due(
            book_id, poll_seconds
        ):
            try:
                was = str(book.get("status") or "")
                moved = ingest.advance_book(book_id)
                # Re-read only when the book actually went somewhere. Every
                # poll used to pay for a second `get_book` to discover, in
                # the overwhelmingly common case, that nothing had changed
                # since the first one a few milliseconds earlier — and each
                # of those is its own connection, because `mdcs.cloud.db`
                # opens one per statement. That is right for forty workers
                # writing a row each and wasteful here, where one viewer
                # polls the same book every three seconds for an hour.
                if moved in _ADVANCE_MOVED_THE_BOOK or (
                    moved in db.BOOK_STATUSES and moved != was
                ):
                    book = db.get_book(book_id) or book
            except Exception as exc:
                # A book that cannot be advanced is still a book that can be
                # watched. The reason is shown and the panel keeps polling,
                # because the usual cause — the object store or Modal being
                # briefly unreachable — clears itself.
                st.caption(f"Waiting: {explain(exc)}")

        # The interval belongs to the fragment definition, so it cannot be
        # changed from three seconds to ``None`` in place. Cross the terminal
        # boundary with one full rerun; the next definition sees the finished
        # status and becomes a static fragment. Without this handoff the app
        # appears to be loading even though every page is already present.
        if (
            run_every is not None
            and not keep_live
            and str(book.get("status") or "") in _TERMINAL_BOOK_STATUSES
        ):
            st.rerun(scope="app")

        progress = db.book_progress(book_id)
        st.markdown(f"#### {book.get('title') or 'Untitled book'}")
        st.caption(status_line(book, progress))
        # A book that has stopped and a book that is working looked exactly
        # the same here, and the difference is the whole of what a person
        # watching this page wants to know (EL-115, EL-118).
        stalled = stall_notice(book, progress, _still_for(book_id, book, progress))
        if stalled:
            st.warning(stalled, icon="⏳")
        # While the files are still going up, the browser knows a count the
        # database does not have yet. Showing it is what makes an upload
        # that fell short visible while it can still be put right.
        if str(book.get("status") or "") == "awaiting_upload":
            try:
                said = upload_line(ingest.upload_activity(book_id))
            except Exception:
                said = ""
            if said:
                st.caption(said)
        render_progress(book, progress)
        if under_counters is not None:
            under_counters(book, progress)

        if editable:
            _render_whole_book(
                book_id,
                book,
                order=order,
                flagged_pages=flagged_pages,
                on_page_changed=on_page_changed,
                finished=finished,
                scores=scores,
            )
        else:
            _render_recent_pages(book_id)

    _panel()


def render_delete_control(
    book: Mapping[str, Any],
    *,
    on_delete: Callable[[str], None],
    container: Any = None,
    key_prefix: str = "cloud_book",
) -> None:
    """A two-step delete for one book, in a popover.

    The shape is the one ``mdcs.batch_admin`` uses for the local products:
    a plain control opens the confirmation, a checkbox arms it, and the
    committing button names the book in words rather than relying on its
    colour. What differs is the warning. A batch deleted locally is moved
    to a folder and can be recovered from disk; a book deleted here is rows
    and objects that are gone, and the confirmation says so.
    """
    holder = st if container is None else container
    book_id = str(book["id"])
    title = str(book.get("title") or "Untitled book")
    total = int(book.get("total_pages") or 0)
    status = str(book.get("status") or "")
    page_word = "page" if total == 1 else "pages"
    with holder.popover(
        "Delete",
        key=f"{key_prefix}_delete_{book_id}",
        help=f"Remove {title} from the pipeline, for good.",
        width="stretch",
    ):
        st.markdown(
            '<p class="mdcs-danger-note">Delete this book</p>',
            unsafe_allow_html=True,
        )
        st.markdown(f"**{title}**")
        st.caption(
            _STATUS_WORDS.get(status, "Working")
            + (f" · {total:,} {page_word}" if total else "")
        )
        st.caption(
            "Its uploaded files, its page images, everything the reader "
            "wrote and every correction leave storage with it. Nothing is "
            "kept anywhere, so this cannot be undone."
        )
        if status in {"inspecting", "reading"}:
            st.caption(
                "This book is still being read. Pages in flight are "
                "discarded with it."
            )
        confirmed = st.checkbox(
            f"I want to delete {title}",
            key=f"{key_prefix}_delete_confirm_{book_id}",
        )
        requested = st.button(
            f"Delete {title}"
            + (f" and its {total:,} {page_word}" if total else ""),
            type="primary",
            disabled=not confirmed,
            key=f"{key_prefix}_delete_commit_{book_id}",
        )
        # Re-checked in Python: a disabled button alone never decides
        # whether a book leaves the pipeline.
        if requested and confirmed:
            on_delete(book_id)


def render_book_list(
    books: Sequence[Mapping[str, Any]],
    *,
    on_open: Callable[[str], None],
    on_delete: Callable[[str], None] | None = None,
    key_prefix: str = "cloud_book",
) -> None:
    """List the books in the pipeline, newest first.

    With ``on_delete``, each book also carries its delete control, beside
    the button that opens it.
    """
    if not books:
        st.caption("No books have been sent to the pipeline yet.")
        return
    for book in books:
        book_id = str(book["id"])
        total = int(book.get("total_pages") or 0)
        state = _STATUS_WORDS.get(str(book.get("status") or ""), "Working")
        summary = f"{state}" + (f" · {total:,} pages" if total else "")
        label = f"{book.get('title') or 'Untitled book'} — {summary}"
        if on_delete is None:
            if st.button(label, key=f"{key_prefix}_open_{book_id}", width="stretch"):
                on_open(book_id)
            continue
        open_column, delete_column = st.columns(
            (5, 1), vertical_alignment="center"
        )
        if open_column.button(
            label, key=f"{key_prefix}_open_{book_id}", width="stretch"
        ):
            on_open(book_id)
        render_delete_control(
            book,
            on_delete=on_delete,
            container=delete_column,
            key_prefix=key_prefix,
        )


__all__ = [
    "DEFAULT_POLL_SECONDS",
    "FinishedCopy",
    "RECENT_PAGE_LIMIT",
    "finished_page_png",
    "forget_reader",
    "go_to_sheet",
    "image_url",
    "render_book_dashboard",
    "render_book_list",
    "render_delete_control",
    "render_page_preview",
    "render_progress",
    "status_line",
    "upload_line",
]
