"""Offloaded ingestion: the browser uploads, then a task works out what it is.

The old path was: Streamlit receives the file, holds every byte of it in the
server's memory, decodes it, expands it into page images, and writes them to
a mounted disk — all inside one request, while the person watches a spinner.
For a book that is four hundred photographs, that is well over a gigabyte in
flight, which is the reason ``render.yaml`` asks for a Standard instance.

The path here has three steps and the application does the smallest one.

1. :func:`open_upload` writes a parent book record and hands the browser a
   pool of pre-signed URLs. The bytes never come near the application.
2. The browser PUTs directly to the bucket. Nobody is watching; nothing is
   holding the connection open on the server.
3. :func:`inspect_uploads` — a background task, on Modal or in a detached
   process — lists what actually arrived, streams each object to a temporary
   file, asks how many pages are in it, and writes one pending task stub per
   page. It renders nothing.

Step 3 discovers the upload by listing the bucket rather than by being told
about it. A "the upload finished" message can be lost by a closed tab, a
refresh, or a redeploy; an object in a bucket cannot. The same property makes
the task safe to run twice: the stubs are written with the page numbers the
sorted key order implies, so a second run computes the same numbers and the
insert conflicts harmlessly with the first run's rows.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from mdcs.cloud import db, documents, objects
from mdcs.intake import MAX_PAGES_PER_FILE, UnreadableUpload


class CloudIngestError(RuntimeError):
    """Raised when an upload cannot be turned into a plan of page tasks."""

APP_ROOT = Path(__file__).resolve().parent.parent.parent
INSPECTOR_SCRIPT = APP_ROOT / "scripts" / "mdcs_inspect_upload.py"

#: How many pre-signed destinations one visit to the upload panel is given.
#: A book arriving as photographs is the demanding case — one file per page —
#: so the pool has to cover the longest book anyone will bring, not the
#: average one. Sixty was the old figure and it was a wall: a person with a
#: 200-page book was told to add sixty files, then sixty more, and to keep
#: track of where they had got to.
#:
#: Two things make a pool this size cheap. Signing is local arithmetic, so
#: minting them costs about 0.12 ms each — the whole pool is a fifth of a
#: second. And ``objects.compact_upload_pool`` sends what the slots have in
#: common once instead of per slot, which is the difference between roughly
#: 550 bytes of JSON per slot and under 90.
DEFAULT_UPLOAD_SLOTS = 1200

#: How many slots past the last one used an "Add missing pages" panel is
#: given for photographs that were never part of the original selection
#: (EL-144). The forgiving panel puts each such file after every existing
#: slot, so the pool has to reach past them.
FILL_HEADROOM_SLOTS = 300

#: The ceiling on that pool, whatever a caller asks for. At this size the
#: payload is a few hundred kilobytes, which is the point where inlining it
#: into the page stops being free.
MAX_UPLOAD_SLOTS = 5000

#: Every slot is signed for this one type, because the file is chosen after
#: the URL is minted and the content type is part of the signature. Nothing
#: downstream trusts it: ``mdcs.cloud.documents`` decides what a file is from
#: its first bytes, exactly as ``mdcs.intake`` does.
UPLOAD_CONTENT_TYPE = "application/octet-stream"

#: How long the set of objects in a book's prefix must stop changing before
#: inspection may start **when the browser is not saying what it is doing**.
#:
#: This used to be the only rule, and it lost most of a 700-page book. The
#: panel uploads a few files at a time over an hour; a Wi-Fi stall of forty
#: seconds is unremarkable in that hour, and the rule read one as the end of
#: the upload. The book was planned from the 45 files that had arrived, the
#: remaining 37 already in the bucket were never looked at again, and the
#: status change tore the upload panel off the page mid-flight so the other
#: 618 were never sent at all. Full account in EL-097.
#:
#: So this is now the *fallback*, for an upload whose panel has gone away —
#: a closed tab, a killed browser — and it is generous, because being slow
#: to notice the end of an upload costs a minute and being early costs the
#: book. When the panel is present it says so directly, and
#: :func:`upload_activity` is believed instead of this timer.
UPLOAD_SETTLE_SECONDS = 180.0

#: How often the upload panel rewrites its "still going" marker. The panel
#: is handed this value, so the two halves cannot drift apart.
UPLOAD_HEARTBEAT_SECONDS = 10.0

#: How stale that marker may be before the server stops believing it. Wide
#: enough to survive a tab the operating system has throttled into the
#: background — where a timer that asks for ten seconds can be given sixty —
#: and narrow enough that a browser which was closed does not hold the book
#: for long.
UPLOAD_HEARTBEAT_GRACE_SECONDS = 150.0

#: How long a book may sit at ``inspecting`` before the task is assumed lost
#: and started again. A killed process — an evicted container, a redeployed
#: service — leaves the book in that state with nothing left to move it, and
#: it is the one state the interface offers no way out of. Inspection is
#: idempotent, so starting it again costs a download and nothing else. The
#: threshold is generous because inspecting a very large upload is bounded by
#: transfer, and a slow download must never be mistaken for a dead task.
INSPECTION_TIMEOUT_SECONDS = 1800.0

#: How long a book may sit at ``reading`` with none of its pages moving
#: before the fan-out is assumed lost and sent again.
#:
#: A book leaves ``reading`` only when its pages add up to its total, so a
#: fan-out that never landed — a spawn that failed after the status was
#: written, an outage that took the containers — left the book counting
#: towards a total it could never reach, with no control anywhere in the
#: interface that could restart it. The stale-page reclaim in
#: ``db.pending_page_jobs`` was written for exactly this and could not be
#: reached from this state.
#:
#: It has to clear the longest a single page may legitimately take without
#: writing anything: three attempts at a five-minute timeout plus the
#: backoff between them is a little under sixteen minutes.
READING_STALL_SECONDS = 1800.0

#: How long a book may wait for an upload that never comes before it is
#: closed. Without this a book that was named and then abandoned is swept
#: for ever, and every sweep costs a listing of an empty prefix.
ABANDONED_UPLOAD_SECONDS = 86400.0

#: How many uploaded files are downloaded and counted at once.
#:
#: Inspection is bounded by transfer and nothing else — it opens each file
#: far enough to ask how many pages are in it and renders none of them — so
#: it is the part of the pipeline with the most to gain from being done many
#: at a time and the least to lose. Serially, seven hundred photographs is
#: seven hundred round trips to the bucket one after another, under a task
#: timeout that ends the whole run; the page numbers are assigned afterwards
#: from the sorted slot order, so which file is counted first changes
#: nothing about the book.
INSPECT_WORKERS = 16

#: How many task stubs are written per statement. Writing them in batches
#: rather than in one is what makes a killed inspection cost only the part
#: it had not reached: the rows already in are skipped by name on the next
#: run, which continues the numbering rather than repeating it.
STUB_WRITE_CHUNK = 250


@dataclass(frozen=True)
class UploadSession:
    """A book waiting for its bytes, and the destinations they may go to."""

    book_id: str
    upload_batch: str
    tickets: list[objects.PresignedUpload] = field(default_factory=list)
    #: This visit to the upload panel. Its two markers are named after it,
    #: so a person who reloads the page and starts again does not inherit
    #: the previous visit's "finished" marker.
    visit: str = ""
    #: Where to write "still uploading" and "finished", pre-signed like any
    #: other destination.
    active_ticket: objects.PresignedUpload | None = None
    done_ticket: objects.PresignedUpload | None = None
    #: Where this visit records what it was given to send — each chosen
    #: file's name, size, last-modified time and the slot it was placed in
    #: (EL-144). One per visit, rewritten by the panel as a superset each
    #: time it is used, so a later visit never overwrites an earlier one's.
    manifest_ticket: objects.PresignedUpload | None = None
    #: The slot this visit's first file goes to. Non-zero when the book
    #: already holds files from an earlier visit.
    first_slot: int = 0

    def as_payload(self) -> dict[str, Any]:
        """The shape handed to the browser-side uploader.

        Two encodings, and the panel reads either. ``pool`` is the compact
        one — the slots' common parts sent once — and is what a pool of any
        real size uses. ``slots`` is the plain list of complete URLs, used
        when the pool is too small for the saving to matter or when the
        compact form could not be built and verified. Sending only one of
        them is the point: sending both would give back the bytes.

        ``control`` is the return channel. The panel writes to those two
        destinations to say that it is uploading and, later, that it has
        finished — the one fact the server used to have to infer from
        silence, and inferred wrongly.
        """
        payload: dict[str, Any] = {
            "book_id": self.book_id,
            "upload_batch": self.upload_batch,
            "visit": self.visit,
            "first_slot": self.first_slot,
        }
        compact = objects.compact_upload_pool(self.tickets)
        if compact is not None:
            payload["pool"] = compact
        else:
            payload["slots"] = [
                {
                    "key": ticket.key,
                    "url": ticket.url,
                    "method": ticket.method,
                    "headers": ticket.headers,
                }
                for ticket in self.tickets
            ]
        if self.active_ticket is not None and self.done_ticket is not None:
            payload["control"] = {
                "heartbeat_seconds": UPLOAD_HEARTBEAT_SECONDS,
                "active": _ticket_payload(self.active_ticket),
                "done": _ticket_payload(self.done_ticket),
            }
            if self.manifest_ticket is not None:
                payload["control"]["manifest"] = _ticket_payload(
                    self.manifest_ticket
                )
        return payload


def _ticket_payload(ticket: objects.PresignedUpload) -> dict[str, Any]:
    return {
        "key": ticket.key,
        "url": ticket.url,
        "method": ticket.method,
        "headers": ticket.headers,
    }


@dataclass(frozen=True)
class UploadActivity:
    """What the browser last said about the upload it is making.

    ``live`` is the load-bearing field: while it is true, no amount of
    silence in the bucket means the upload has ended, because the panel is
    still there and still sending. ``finished`` is its counterpart — the
    panel has stopped, so there is nothing to wait for and the book can be
    planned at once instead of after a timer.

    Both are false when there is no marker at all, which is every upload
    made by an older panel and every upload whose browser was closed. That
    case falls back to :data:`UPLOAD_SETTLE_SECONDS`, exactly as before.
    """

    live: bool = False
    finished: bool = False
    expected: int | None = None
    stored: int | None = None
    failed: int | None = None
    seconds_since_seen: float = float("inf")

    @property
    def known(self) -> bool:
        return self.live or self.finished

def upload_activity(
    book_id: str,
    *,
    grace_seconds: float = UPLOAD_HEARTBEAT_GRACE_SECONDS,
) -> UploadActivity:
    """Ask the bucket whether a browser is uploading to this book right now.

    Everything here is read from the control prefix, which the upload panel
    writes to and nothing else does. Any failure — an unreachable bucket, a
    marker that is not the JSON it should be — returns "nothing known" so
    the caller falls back to the timer rather than stalling the book on a
    channel that is only an optimisation.
    """
    try:
        markers = objects.list_objects(objects.control_prefix(book_id))
    except Exception:
        return UploadActivity()
    if not markers:
        return UploadActivity()

    # One visit's markers are `<visit>.active` and `<visit>.done`. Group them
    # by visit, then ask the one question that matters: is *anybody* still
    # sending?
    seen: dict[str, dict[str, float]] = {}
    for marker in markers:
        visit, _, kind = marker.key.rsplit("/", 1)[-1].rpartition(".")
        if not visit or kind not in {"active", "done"}:
            continue
        seen.setdefault(visit, {})[kind] = _seconds_since(
            marker.last_modified
        )
    if not seen:
        return UploadActivity()

    # Keep the largest selection count any visit reported. A browser that
    # disappears mid-upload is restarted with a new visit, and the person may
    # accidentally choose only the files that did not arrive. Believing the
    # smaller new count would make a 731-file book look complete at 681. The
    # old visit is durable evidence of the original target, so it remains the
    # target until all of those numbered slots exist (EL-109).
    counts: dict[tuple[str, str], dict[str, int | None]] = {}
    targets: list[int] = []
    for visit, ages in seen.items():
        for kind in ages:
            measured = _marker_counts(
                objects.upload_marker_key(book_id, visit, kind)
            )
            counts[(visit, kind)] = measured
            if measured["expected"] is not None:
                targets.append(int(measured["expected"]))
    target = max(targets, default=None)

    def measured(visit: str, kind: str) -> dict[str, int | None]:
        answer = dict(counts[(visit, kind)])
        if target is not None:
            answer["expected"] = target
        return answer

    live = [name for name, ages in seen.items() if _visit_is_live(ages, grace_seconds)]
    if live:
        # A live visit outranks every finished one, and it does so across
        # visits as well as within them. Two tabs on the same book, or one
        # panel used twice, both used to be read as "finished" — because the
        # freshest *marker* was a `done` while the freshest *upload* was
        # still going, and a `done` was believed whatever sat beside it.
        visit = min(live, key=lambda name: seen[name]["active"])
        return UploadActivity(
            live=True,
            seconds_since_seen=seen[visit]["active"],
            **measured(visit, "active"),
        )

    finished = [name for name, ages in seen.items() if "done" in ages]
    if finished:
        visit = min(finished, key=lambda name: seen[name]["done"])
        return UploadActivity(
            finished=True,
            seconds_since_seen=seen[visit]["done"],
            **measured(visit, "done"),
        )

    # Every marker is a heartbeat that stopped without ever saying it had
    # finished: the tab was closed, or the browser was. Nothing is live and
    # nothing is finished, so the settle timer decides.
    visit = min(seen, key=lambda name: seen[name]["active"])
    return UploadActivity(
        seconds_since_seen=seen[visit]["active"],
        **measured(visit, "active"),
    )


def _visit_is_live(ages: dict[str, float], grace_seconds: float) -> bool:
    """Whether one visit's markers say it is still sending.

    Two conditions, and the second is the one that was missing. The
    heartbeat must be fresh — that part was always checked. And it must not
    have been overtaken by this visit's own finishing mark, because a panel
    used a second time writes a new `active` while the first run's `done` is
    still lying beside it. Reading the `done` first made the server plan the
    book while the second batch was still going up, which is EL-097 wearing
    a different hat.
    """
    active = ages.get("active")
    if active is None or active > grace_seconds:
        return False
    done = ages.get("done")
    return done is None or active < done


def _marker_counts(key: str) -> dict[str, int | None]:
    """The file counts a marker carries, or empty when it carries none.

    Provenance for the person, not control flow: it is what lets the page
    say "your browser had 700 files and 82 arrived" instead of showing a
    confident 82-page book.
    """
    empty: dict[str, int | None] = {
        "expected": None,
        "stored": None,
        "failed": None,
    }
    try:
        raw = objects.get_bytes(key)
    except Exception:
        return empty
    if not raw:
        return empty
    try:
        body = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return empty
    if not isinstance(body, dict):
        return empty

    def number(name: str) -> int | None:
        value = body.get(name)
        return int(value) if isinstance(value, (int, float)) else None

    return {
        "expected": number("expected"),
        "stored": number("stored"),
        "failed": number("failed"),
    }


#: The marker kinds that are not heartbeats. ``upload_activity`` reads only
#: ``active`` and ``done``; these two sit beside them in the control prefix
#: and are skipped by it, which is what lets them be added without touching
#: the rule that decides whether a browser is still sending.
#:
#: ``manifest`` is the panel's record of one visit's selection (EL-144).
#: Slots are stored as ``NNNN-upload`` keys, so before it existed the server
#: knew a file only by its place and its size, never by its name — which is
#: why finishing an interrupted upload had to ask for the identical full set
#: again, first file to last, and refused anything else.
#:
#: ``waive`` is a person's decision to carry on without the files still
#: missing (EL-144): the numbered places it names stop counting against the
#: book. Written by the server, never by the browser.
MANIFEST_MARKER = "manifest"
WAIVER_MARKER = "waive"


@dataclass(frozen=True)
class UploadPromise:
    """Everything the control prefix says a book's selection should hold.

    ``manifest`` is every file any visit recorded choosing, each as
    ``{"name", "size", "lastModified", "slot", "added"}``; ``waived`` is the
    numbered places a person chose to carry on without. Both are empty for
    a book uploaded before manifests existed, and everything that reads
    them then behaves exactly as it did before (EL-144).
    """

    manifest: tuple[dict[str, Any], ...] = ()
    waived: frozenset[int] = frozenset()

    @property
    def slots(self) -> frozenset[int]:
        return frozenset(int(entry["slot"]) for entry in self.manifest)

    @property
    def added_slots(self) -> frozenset[int]:
        return frozenset(
            int(entry["slot"]) for entry in self.manifest if entry.get("added")
        )


def upload_promise(book_id: str) -> UploadPromise:
    """Read every manifest and waiver this book's uploads have left.

    The same shape as :func:`upload_activity`: one listing of the control
    prefix, then a small GET for each object of interest. Any failure —
    an unreachable bucket, an object that is not the JSON it should be —
    yields what it could read and nothing invented, so a book never looks
    *more* complete because a manifest could not be fetched: the upload
    markers' ``expected`` still guards it.
    """
    try:
        markers = objects.list_objects(objects.control_prefix(book_id))
    except Exception:
        return UploadPromise()
    manifest: list[dict[str, Any]] = []
    waived: set[int] = set()
    for marker in markers:
        kind = marker.key.rsplit("/", 1)[-1].rpartition(".")[2]
        if kind not in {MANIFEST_MARKER, WAIVER_MARKER}:
            continue
        body = _marker_body(marker.key)
        if kind == WAIVER_MARKER:
            for slot in body.get("slots") or []:
                if isinstance(slot, int) and slot >= 0:
                    waived.add(slot)
            continue
        for entry in body.get("files") or []:
            if not isinstance(entry, dict):
                continue
            slot = entry.get("slot")
            size = entry.get("size")
            if not isinstance(slot, int) or slot < 0:
                continue
            manifest.append(
                {
                    "name": str(entry.get("name") or ""),
                    "size": int(size) if isinstance(size, (int, float)) else 0,
                    "lastModified": (
                        int(entry["lastModified"])
                        if isinstance(entry.get("lastModified"), (int, float))
                        else 0
                    ),
                    "slot": slot,
                    "added": bool(entry.get("added")),
                }
            )
    return UploadPromise(manifest=tuple(manifest), waived=frozenset(waived))


def _marker_body(key: str) -> dict[str, Any]:
    """A control object's JSON body, or an empty dict when it has none.

    Read whole: a visit's manifest (EL-144) lists every chosen file and
    runs to about a hundred kilobytes for a thousand photographs, and the
    markers' 64 KiB door would have cut it and emptied it — making every
    file of that visit "unknown" on the next resume (EL-159).
    """
    try:
        raw = objects.get_whole(key, max_bytes=16 * 1024 * 1024)
    except Exception:
        return {}
    if not raw:
        return {}
    try:
        body = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def carry_on_without_missing(book_id: str, upload_batch: str) -> int:
    """Let a book go on without the files its selection still lacks.

    The person's explicit choice, from the "Carry on without the N missing
    pages" button (EL-144). Without it, a selection whose numbered places
    are not all filled is held back for ever — on purpose, because a book
    bound short and presented as finished is the failure EL-109 and EL-127
    exist to prevent. This records the places missing *now* as waived, in a
    control object of its own, so that rule is not loosened for anything
    else: a file that fails later is still waited for. The gap notices
    (EL-131/142) name the missing printed pages once the book is read, and
    a waived place that is sent later is picked up like any late arrival.

    Returns how many places were waived.
    """
    gaps = upload_gaps(book_id, upload_batch)
    if not gaps.missing:
        return 0
    key = objects.upload_marker_key(
        book_id, f"carry-on-{uuid.uuid4().hex[:12]}", WAIVER_MARKER
    )
    objects.put_bytes(
        key,
        json.dumps(
            {
                "slots": list(gaps.missing),
                "at": datetime.now(timezone.utc).isoformat(),
            }
        ).encode("utf-8"),
        content_type="application/json",
    )
    return len(gaps.missing)


@dataclass(frozen=True)
class InspectionResult:
    """What one run of the inspection task established."""

    book_id: str
    source_count: int
    total_pages: int
    stubs_written: int
    skipped: list[str] = field(default_factory=list)


def open_upload(
    *,
    title: str,
    product: str = "ebook",
    owner_id: str | None = None,
    language: str = "auto",
    slot_count: int = DEFAULT_UPLOAD_SLOTS,
) -> UploadSession:
    """Create the parent book record and mint its upload destinations.

    The book record exists before a single byte is sent. An upload that is
    abandoned halfway therefore leaves something visible — a book at
    ``awaiting_upload`` with no pages — rather than leaving no trace and no
    way to tell an abandoned upload from one that was never started.
    """
    upload_batch = uuid.uuid4().hex[:12]
    book_id = db.create_book(
        title=title,
        product=product,
        owner_id=owner_id,
        upload_batch=upload_batch,
        language=language,
    )
    return _mint_session(book_id, upload_batch, slot_count, first_slot=0)


def _mint_session(
    book_id: str,
    upload_batch: str,
    slot_count: int,
    *,
    first_slot: int,
) -> UploadSession:
    """One visit's destinations: the page slots and the two markers.

    ``first_slot`` is what makes a second visit additive rather than
    destructive. Slots are numbered into the key, so a visit that always
    started at zero would have its first file overwrite the first file of
    the visit before it — silently, because a PUT over an existing key
    succeeds.
    """
    slots = max(1, min(int(slot_count), MAX_UPLOAD_SLOTS))
    start = max(0, int(first_slot))
    visit = uuid.uuid4().hex[:12]
    tickets = [
        objects.presigned_upload(
            objects.source_key(book_id, upload_batch, slot),
            content_type=UPLOAD_CONTENT_TYPE,
        )
        for slot in range(start, start + slots)
    ]
    return UploadSession(
        book_id=book_id,
        upload_batch=upload_batch,
        tickets=tickets,
        visit=visit,
        active_ticket=objects.presigned_upload(
            objects.upload_marker_key(book_id, visit, "active"),
            content_type=UPLOAD_CONTENT_TYPE,
        ),
        done_ticket=objects.presigned_upload(
            objects.upload_marker_key(book_id, visit, "done"),
            content_type=UPLOAD_CONTENT_TYPE,
        ),
        manifest_ticket=objects.presigned_upload(
            objects.upload_marker_key(book_id, visit, MANIFEST_MARKER),
            content_type=UPLOAD_CONTENT_TYPE,
        ),
        first_slot=start,
    )


def next_free_slot(book_id: str, upload_batch: str) -> int:
    """The first slot number this book has not already used.

    Read from the bucket rather than remembered, because the bucket is the
    only thing that survives a closed tab, a redeploy, and a second person
    opening the same book.
    """
    try:
        found = objects.list_objects(
            objects.source_prefix(book_id, upload_batch)
        )
    except Exception:
        # An unreachable bucket must not silently hand out slot 0 and
        # overwrite the book. Start past the largest pool instead: the keys
        # stay unique, and the ordering stays correct because these files
        # are still later than everything already stored.
        return MAX_UPLOAD_SLOTS
    highest = max((objects.slot_of(item.key) for item in found), default=-1)
    return highest + 1


def open_upload_destinations(
    book_id: str,
    upload_batch: str,
    *,
    slot_count: int = DEFAULT_UPLOAD_SLOTS,
    continuing: bool = False,
    fill: bool = False,
) -> dict[str, Any]:
    """Mint a fresh pool of destinations for a book that already exists.

    ``fill`` is for *finishing* an upload that stopped part-way. The person
    chooses the whole set again, first file to last, and the panel puts
    each file at its position in that sorted set — the same arithmetic the
    first visit used, so the same file gets the same place. The payload
    therefore carries what is already there (``stored``: slot to size), so
    those places are skipped rather than sent twice and a set that is not
    the original one is caught by its sizes; and the size of the original
    selection (``expected``, from the upload markers), so a partial
    re-selection is caught by its count. Slots start at zero, and the pool
    is at least as large as that selection.

    A browser that was restarted, or a second person opening the same book,
    needs URLs of their own: a pre-signed URL expires, and the ones minted
    for the first visit are not in this session's memory. Re-minting is
    local arithmetic against the same keys, so it neither costs a request
    nor invalidates a URL somebody is still uploading with.

    ``continuing`` is for *adding* to a book rather than re-offering the
    same empty pool: the slots start after the highest one already in the
    bucket, so the new files land after the existing pages instead of on top
    of them. It costs one listing, which is why it is not the default for
    the ordinary case of a browser that reloaded before sending anything.

    **"Add missing pages" (EL-144).** When the book's uploads left
    manifests, the fill payload also carries them (``manifest``) and the
    first slot after every one already used (``next_slot``), and the panel
    is forgiving instead of exacting: it takes *any* selection — the whole
    folder, part of it, the folder plus extra photographs — and decides per
    file by name and size whether it is already stored (skipped), promised
    but missing (sent to its own slot) or new (given a slot after every
    existing one and marked added, so assembly places it by its printed
    page number, EL-142). A book uploaded before manifests existed has none,
    and keeps the position-based fill above exactly as it was: without the
    names, a file's position in the identical set is the only thing that
    says where it belongs.
    """
    if fill:
        found = discover_uploads(book_id, upload_batch)
        stored = {
            objects.slot_of(item.key): int(item.size)
            for item in found
            if objects.slot_of(item.key) >= 0
        }
        expected = upload_activity(book_id).expected
        promise = upload_promise(book_id)
        next_slot = max(
            int(expected or 0),
            max(stored, default=-1) + 1,
            max(promise.slots, default=-1) + 1,
        )
        # Room for the extra photographs a forgiving selection may bring,
        # after every slot already used. A book with no manifest gets the
        # position-based fill, which takes only the identical set, so its
        # pool is sized exactly as before.
        headroom = FILL_HEADROOM_SLOTS if promise.manifest else 0
        pool = max(int(slot_count), next_slot + headroom)
        payload = _mint_session(book_id, upload_batch, pool, first_slot=0).as_payload()
        payload["fill"] = True
        payload["stored"] = stored
        payload["expected"] = expected
        payload["manifest"] = list(promise.manifest)
        payload["next_slot"] = next_slot
        payload["waived"] = sorted(promise.waived)
        return payload
    payload = _mint_session(
        book_id,
        upload_batch,
        slot_count,
        first_slot=(
            next_free_slot(book_id, upload_batch) if continuing else 0
        ),
    ).as_payload()
    if continuing:
        # The panel records these files as added in its manifest, so a later
        # "Add missing pages" knows them and places them by folio (EL-142).
        payload["continuing"] = True
    return payload


def discover_uploads(
    book_id: str, upload_batch: str
) -> list[objects.StoredObject]:
    """What the browser actually put in this book's prefix, in page order.

    Ordered by the *slot number* in each key rather than by the key as
    text. Those agree while every slot is four digits and stop agreeing at
    the ten-thousandth, where "10000" sorts before "9999" — and they also
    stop agreeing the moment a book holds keys of two different widths,
    which is what a book added to across several visits eventually has.
    Sorting on the number cannot drift either way.

    Empty objects are dropped. A zero-length object is what a PUT that was
    cut off can leave behind, and treating it as a page would put a blank
    sheet in the middle of somebody's book.
    """
    prefix = objects.source_prefix(book_id, upload_batch)
    found = [item for item in objects.list_objects(prefix) if item.size > 0]
    found.sort(
        key=lambda item: (
            objects.slot_of(item.key)
            if objects.slot_of(item.key) >= 0
            else float("inf"),
            item.key,
        )
    )
    return found


def _added_source_keys(
    book_id: str,
    book: dict[str, Any],
    found: Sequence[objects.StoredObject],
    planned: dict[str, int],
) -> set[str]:
    """The files added to a book after its pages were first planned (EL-142).

    A file is *added* when the book already had pages and the file's slot
    lies past the original selection — past the largest count any upload
    visit announced and past every file already planned. A file that
    arrived late from the first selection, or one that finishes an
    interrupted upload, sits inside the original slots and is not added:
    it already has its place by slot. What was marked added before stays
    marked. Assembly puts an added page by its printed page number.
    """
    from mdcs.cloud.store_adapter import added_source_keys

    keys = added_source_keys(book)
    # A file the panel itself recorded as added (EL-144) — an extra
    # photograph chosen alongside the folder in "Add missing pages", or a
    # file sent through "Add more pages to this book" — is added whether or
    # not the book had been planned yet: it was given a slot after every
    # file of the original selection, and only its printed page number can
    # say where it belongs.
    added_slots = upload_promise(book_id).added_slots
    if added_slots:
        keys.update(
            item.key for item in found if objects.slot_of(item.key) in added_slots
        )
    if not planned:
        return keys
    boundary = max(
        (objects.slot_of(key) for key in planned), default=-1
    ) + 1
    expected = upload_activity(book_id).expected
    if expected:
        boundary = max(boundary, int(expected))
    for item in found:
        if item.key not in planned and objects.slot_of(item.key) >= boundary:
            keys.add(item.key)
    return keys


def inspect_uploads(
    book_id: str, *, workdir: Path | str | None = None
) -> InspectionResult:
    """Count the pages that arrived and write one task stub for each.

    This is the background task step 2 of the module docstring triggers. It
    is the only place that opens the uploaded documents, and it opens them
    only far enough to ask how many pages they hold — no page is rendered
    here, so a thousand-page PDF is inspected in about the time it takes to
    download it.
    """
    book = db.get_book(book_id)
    if book is None:
        raise ValueError(f"No such book: {book_id}")
    upload_batch = str(book.get("upload_batch") or "")

    db.set_book_status(book_id, "inspecting")
    try:
        found = discover_uploads(book_id, upload_batch)
        if not found:
            raise UnreadableUpload(
                "Nothing arrived in storage for this book. The upload may "
                "have been interrupted; try adding the files again."
            )
        # Everything this book has already been planned from, so a second
        # run adds what arrived late instead of re-planning what is already
        # being read. This is what stops an object that landed after the
        # first inspection from sitting in the bucket for ever, which is how
        # 82 stored photographs became a 45-page book (EL-097).
        planned = db.planned_source_keys(book_id)
        already = len(planned)

        added = _added_source_keys(book_id, book, found, planned)
        db.set_book_sources(
            book_id,
            [
                {
                    "key": item.key,
                    "size": item.size,
                    "uploaded_at": item.last_modified,
                    **({"added": True} if item.key in added else {}),
                }
                for item in found
            ],
        )

        stubs: list[db.PageStub] = []
        skipped: list[str] = []
        root = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="mdcs-inspect-"))
        root.mkdir(parents=True, exist_ok=True)

        # Counting happens many at a time; numbering happens once, in order.
        # Keeping those apart is what lets the slow half be parallel without
        # putting the book's page order at the mercy of which download
        # finished first.
        outstanding = [item for item in found if item.key not in planned]
        counted = _count_pages(outstanding, root)

        # Numbering walks *every* stored file in slot order — the ones that
        # already have pages and the ones counted just now alike — so a file
        # that arrived late lands where its slot says and not at the end of
        # the book. A page that already exists keeps its reading and merely
        # moves if the walk puts it elsewhere; those are `moves`, applied
        # before the new stubs are written so no two rows ever claim one
        # number. This is what lets an upload that stopped at 49 of 731 be
        # finished in place: the missing photographs take their own places
        # and the pages read already shift to make room.
        positions: dict[str, list[dict[str, Any]]] = {}
        for row in db.page_positions(book_id):
            positions.setdefault(row["source_key"], []).append(row)
        page_number = 0
        moves: list[tuple[int, int]] = []
        for item in found:
            if item.key in planned:
                for row in sorted(
                    positions.get(item.key, []),
                    key=lambda row: (row["source_index"], row["page_number"]),
                ):
                    page_number += 1
                    if row["page_number"] != page_number:
                        moves.append((row["page_number"], page_number))
                continue
            outcome = counted.get(item.key)
            if isinstance(outcome, str):
                # One unreadable file must not cost the rest of the book.
                # It is named in the result and left out of the page plan,
                # so the pages that can be read still get read.
                skipped.append(f"{item.key}: {outcome}")
                continue
            count = int(outcome or 0)
            if count <= 0:
                skipped.append(f"{item.key}: no pages could be found in it.")
                continue
            for index in range(count):
                page_number += 1
                stubs.append(
                    db.PageStub(
                        page_number=page_number,
                        source_key=item.key,
                        source_index=index,
                        source_name=item.key.rsplit("/", 1)[-1],
                    )
                )
            if page_number > MAX_PAGES_PER_FILE:
                raise UnreadableUpload(
                    f"This upload adds up to more than {MAX_PAGES_PER_FILE:,} "
                    "pages. Split it into separate books."
                )

        if not stubs and not already:
            raise UnreadableUpload(
                "None of the uploaded files could be read as pages. "
                + (" ".join(skipped[:3]) if skipped else "")
            )

        if moves and db.book_progress(book_id).running:
            # A worker holds its page by number, and a page moved from under
            # it would take another page's reading. Nothing in the pipeline
            # inspects a book while it is being read, so this is a guard and
            # not a path: leave every existing page where it is and number
            # the new ones after the highest, as before.
            highest = max(planned.values(), default=0)
            moves = []
            renumbered: list[db.PageStub] = []
            for stub in stubs:
                highest += 1
                renumbered.append(
                    db.PageStub(
                        page_number=highest,
                        source_key=stub.source_key,
                        source_index=stub.source_index,
                        source_name=stub.source_name,
                    )
                )
            stubs = renumbered
            page_number = highest
        db.renumber_pages(book_id, moves)

        written = 0
        for start in range(0, len(stubs), STUB_WRITE_CHUNK):
            written += db.create_page_stubs(
                book_id, stubs[start : start + STUB_WRITE_CHUNK]
            )
        # The stubs are written with "on conflict do nothing", so the driver
        # reporting zero is legitimate on a re-run and cannot be checked
        # directly. Reading the count back can: it is one query per book, and
        # it is the difference between a book that says it has four hundred
        # pages and has them, and one that says so because nothing objected
        # when the rows went nowhere.
        total = db.book_progress(book_id).total
        if total < page_number:
            raise CloudIngestError(
                f"This book was planned as {page_number:,} pages but the "
                f"database holds {total:,}. The page tasks were not "
                "written, so nothing would be read."
            )
        db.set_book_status(book_id, "ready", total_pages=page_number)
        return InspectionResult(
            book_id=book_id,
            source_count=len(found),
            total_pages=page_number,
            stubs_written=written,
            skipped=skipped,
        )
    except Exception as exc:
        # A book that failed inspection says so in its own record. Anything
        # else leaves it stuck at "inspecting" forever with no explanation,
        # which is the state that makes people re-upload a working book.
        db.set_book_status(book_id, "failed", error=str(exc)[:2000])
        raise


def _count_pages(
    items: Sequence[objects.StoredObject],
    root: Path,
    *,
    workers: int = INSPECT_WORKERS,
) -> dict[str, int | str]:
    """How many pages each uploaded object holds, counted many at a time.

    Returns a page count per key, or a string saying why that file could not
    be counted. A file nobody can open is a skipped file, not a failed book:
    the same boundary the serial version kept, and the reason the return
    type carries the failure rather than raising it.

    Anything *else* going wrong still raises, and does so out of
    :meth:`concurrent.futures.Future.result` in the calling thread — a
    bucket that has stopped answering is not something to note against one
    page and carry on from.
    """
    if not items:
        return {}

    def count_one(numbered: tuple[int, objects.StoredObject]) -> tuple[str, int | str]:
        index, item = numbered
        # Numbered rather than named after the key alone: two objects whose
        # names reduce to the same safe segment would otherwise share a file
        # on disk, and with several downloads in flight they would share it
        # at the same moment.
        local = root / (
            f"{index:06d}-"
            + objects.safe_segment(
                item.key.rsplit("/", 1)[-1], fallback="source"
            )
        )
        try:
            objects.download_to(item.key, local)
            return item.key, documents.count_pages_in_file(local)
        except (objects.ObjectStoreError, UnreadableUpload) as exc:
            return item.key, str(exc)
        finally:
            local.unlink(missing_ok=True)

    lanes = max(1, min(int(workers), len(items)))
    if lanes == 1:
        return dict(count_one(pair) for pair in enumerate(items))

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=lanes) as pool:
        return dict(pool.map(count_one, enumerate(items)))


def modal_configured() -> bool:
    """True when this deployment can hand work to Modal.

    Both halves are needed: the client library, and a named app to look the
    functions up in. Without either, the pipeline runs its background work
    in a detached local process instead.
    """
    if not (os.environ.get("MDCS_MODAL_APP") or "").strip():
        return False
    try:  # pragma: no cover - exercised only where modal is installed
        import modal  # noqa: F401
    except ImportError:
        return False
    return True


def start_inspection(book_id: str) -> str:
    """Trigger the inspection task without waiting for it, and say where.

    On Modal the call is spawned and returns immediately. Otherwise the same
    work runs as a detached local process, started in its own session so it
    outlives the Streamlit rerun that asked for it — the reason
    ``mdcs.background_reading`` exists, for the same reason.

    **Both paths go on to read the book.** They did not, and that was the
    hole under the upload panel's promise. Inspection ended by setting the
    book to ``ready``, and the only thing in the whole repository that moved
    a book from ``ready`` to ``reading`` was a browser poll — while the
    panel, correctly, told the person they could close the tab. Close it
    during inspection, as the wording invited, and the book stopped at
    ``ready`` with every page planned, nothing wrong, and nothing coming.
    """
    if modal_configured():  # pragma: no cover - needs a live Modal app
        import modal

        function = modal.Function.from_name(
            os.environ["MDCS_MODAL_APP"].strip(), "inspect_book"
        )
        function.spawn(book_id)
        return "modal"

    subprocess.Popen(
        # --read is the chain: inspect, then read what the inspection
        # planned, in the one detached process.
        [sys.executable, str(INSPECTOR_SCRIPT), "--book", book_id, "--read"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        cwd=str(APP_ROOT),
    )
    return "local"


def refusal_sentence(exc: BaseException) -> str:
    """Why the work could not be handed over, in the owner's words.

    A refused spawn is the pipeline's most opaque failure. Everything else
    that goes wrong leaves a mark somewhere a person can reach: a page that
    cannot be read records its reason, a book that fails inspection records
    the exception. A refusal from the provider left nothing at all — the
    book kept a status that means "working", the reason lived in a
    traceback nobody reads, and the panel counted towards a total it would
    never reach. Proven on the live service on 2026-09-11, when a Modal
    workspace spend limit stopped every call for sixteen hours and the page
    said only "Counting the pages…" (EL-115).

    A book's own error line is the one place the dashboard can say this, so
    the sentence is written for the person who owns the book: what stopped,
    whether anything was lost, and what happens once it is cleared.
    """
    text = str(exc).strip()
    name = type(exc).__name__.lower()
    if "spend limit" in text.lower() or "resourceexhausted" in name:
        return (
            "The reading service would not take the work: the account has "
            "reached its spending limit for this billing cycle. Nothing has "
            "been lost — every page you sent is still stored. Lift the "
            "limit and this book goes on by itself."
        )
    return (
        "The reading service would not take the work: "
        + (text or type(exc).__name__)
        + " The pages you sent are still stored, and this book goes on once "
        "the service answers again."
    )


def start_inspection_or_record(book_id: str) -> str:
    """Start the inspection; if it is refused, say so on the book itself.

    Every caller wants the same two things and half of them used to do only
    the first: start the work, and leave evidence when it could not be
    started. A book whose status says ``inspecting`` with an empty error is
    indistinguishable from one that is genuinely being counted, and it is
    the one state the interface offers no way out of.
    """
    try:
        return start_inspection(book_id)
    except Exception as exc:
        db.set_book_status(book_id, "failed", error=refusal_sentence(exc)[:2000])
        raise


def start_reading(book_id: str) -> str:
    """Fan the book's pending pages out to the workers.

    On Modal this is ``process_page.map()`` over one input per page —
    hundreds of containers reading hundreds of pages at once, each writing
    its own row. Locally it is the same function over a thread pool, which
    is slower but produces byte-identical rows, so a local run and a Modal
    run cannot disagree about what a page says.
    """
    from mdcs.cloud import tasks

    jobs = tasks.page_jobs_for_book(book_id)
    if not jobs:
        return "nothing-to-do"
    db.set_book_status(book_id, "reading")
    if modal_configured():  # pragma: no cover - needs a live Modal app
        import modal

        function = modal.Function.from_name(
            os.environ["MDCS_MODAL_APP"].strip(), "process_page"
        )
        function.spawn_map(jobs)
        return "modal"

    subprocess.Popen(
        # --read-only, not --read: the stubs this is about to read were
        # written by the inspection that has already run, and re-inspecting
        # would download the whole upload again to learn nothing new.
        [sys.executable, str(INSPECTOR_SCRIPT), "--book", book_id, "--read-only"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        cwd=str(APP_ROOT),
    )
    return "local"


def start_preparation(book_id: str) -> str:
    """Have the workers build a finished book's files, without waiting (EL-158).

    On Modal the ``prepare_book`` function is spawned and this returns
    ``"modal"``. Without Modal it returns ``"skipped"`` and does nothing:
    the pipeline page keeps its own "Prepare the book-ready files" button
    for exactly that deployment, so a laptop loses nothing, and a detached
    local process building a 1,100-page book behind a Streamlit rerun is
    the thing this function exists to stop happening in the browser.

    The caller records that a build was asked for *before* calling this
    (``store_adapter.request_preparation``), for the same reason a book's
    status is written before its reading is spawned (EL-101): two visits a
    moment apart must not both start the same build.
    """
    if not modal_configured():
        return "skipped"
    import modal  # pragma: no cover - needs a live Modal app

    function = modal.Function.from_name(  # pragma: no cover
        os.environ["MDCS_MODAL_APP"].strip(), "prepare_book"
    )
    function.spawn(book_id)  # pragma: no cover
    return "modal"  # pragma: no cover


def _seconds_since(timestamp: Any) -> float:
    """How long ago a moment was, or a large number if it cannot be read.

    Accepts what either source actually provides: the object store returns
    an ISO string, and the database driver returns a ``datetime``.

    An unreadable or missing value is treated as old rather than as new. The
    alternative — treating it as just-now — would hold a finished book at
    "waiting for the upload to settle", or a dead task at "still working",
    forever.
    """
    if not timestamp:
        return float("inf")
    if isinstance(timestamp, datetime):
        moment = timestamp
    else:
        try:
            moment = datetime.fromisoformat(str(timestamp))
        except ValueError:
            return float("inf")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - moment).total_seconds()


def uploads_have_settled(
    found: Sequence[objects.StoredObject],
    *,
    settle_seconds: float = UPLOAD_SETTLE_SECONDS,
    activity: UploadActivity | None = None,
) -> bool:
    """True when the upload is over and the book can safely be planned.

    Three answers, in order of how much they are worth trusting.

    1. **The panel says it is still going.** Then it is, whatever the bucket
       looks like. A stalled minute in the middle of an hour-long upload is
       ordinary, and reading one as the end of the upload is what cost a
       700-page book most of its pages.
    2. **The panel says it has finished.** Then it has, and there is nothing
       to wait for — no timer, no delay before the first page is read.
    3. **The panel is not saying anything** — an older uploader, a closed
       tab, a file put there by other means. Only then does the silence in
       the bucket decide, and it now has to be a long silence.
    """
    if not found:
        return False
    if activity is not None:
        if activity.live:
            return False
        if activity.finished:
            return True
    newest = min(
        _seconds_since(item.last_modified) for item in found
    )
    return newest >= settle_seconds


def upload_selection_complete(
    found: Sequence[objects.StoredObject],
    expected: int | None,
    *,
    promise: UploadPromise | None = None,
) -> bool:
    """Whether every numbered place in a browser selection reached storage.

    Counts alone are insufficient. A 731-file selection with three failed
    PUTs and three later files still has 728 objects, but the holes are pages
    in the middle of the book. Initial uploads always start at slot zero, so
    the complete witness is the uninterrupted range ``0..expected-1``.

    ``expected=None`` is a markerless upload made by the older panel. There
    is no promised target to enforce for it, so the settle timer remains its
    only witness.

    ``promise`` adds what the manifests name and takes away what a person
    chose to carry on without (EL-144). Without one, the rule is unchanged.
    """
    promise = promise or UploadPromise()
    if expected is None and not promise.manifest:
        return True
    slots = {
        objects.slot_of(item.key)
        for item in found
        if objects.slot_of(item.key) >= 0 and item.size > 0
    }
    return not _missing_slots(slots, expected, promise)


def _missing_slots(
    filled: set[int], expected: int | None, promise: UploadPromise
) -> tuple[int, ...]:
    """The promised places not yet filled, less the ones waived (EL-144).

    Promised is every slot below ``expected`` — the rule since EL-109 — and
    every slot a manifest names, which is the same set for any upload the
    new panel made and a stricter one if a manifest outlives a marker.
    """
    required = set(range(max(0, int(expected or 0)))) | set(promise.slots)
    return tuple(
        sorted(slot for slot in required - filled if slot not in promise.waived)
    )


@dataclass(frozen=True)
class UploadGaps:
    """Which numbered places of a browser selection are not in storage.

    ``upload_selection_complete`` answers yes or no, which is all the
    pipeline needs and less than a person does. Somebody whose upload came
    back one file short wants to know *which* file, and whether asking
    again a minute later changes the answer — a transfer that failed
    because this device could not read the photograph off its disk often
    succeeds on the next attempt, and until somebody looks there is no way
    to tell a hole that will fill from one that will not.

    ``missing`` is empty when the selection is whole, and ``expected`` is
    ``None`` for a markerless upload, where there is no promised target to
    compare against and so nothing can be called missing.
    """

    expected: int | None
    stored: int
    missing: tuple[int, ...] = ()
    live: bool = False
    #: Places a person chose to carry on without and that are still empty
    #: (EL-144). Not in ``missing``: the book no longer waits for them, but
    #: they can still be sent through "Add missing pages".
    waived: tuple[int, ...] = ()
    #: Whether the uploads left manifests, so "Add missing pages" can take
    #: any selection rather than only the identical full set.
    manifested: bool = False

    @property
    def complete(self) -> bool:
        return self.expected is not None and not self.missing


def upload_gaps(book_id: str, upload_batch: str) -> UploadGaps:
    """List the numbered places this book's selection has not filled.

    Reads the bucket at the moment it is called. That is the point: it is
    the answer to "has it all arrived *yet*", asked by somebody watching an
    upload, and a cached answer would be the one thing it must not give.
    """
    activity = upload_activity(book_id)
    promise = upload_promise(book_id)
    found = discover_uploads(book_id, upload_batch)
    filled = {
        objects.slot_of(item.key)
        for item in found
        if objects.slot_of(item.key) >= 0 and item.size > 0
    }
    if activity.expected is None and not promise.manifest:
        return UploadGaps(expected=None, stored=len(filled), live=activity.live)
    target = max(int(activity.expected or 0), max(promise.slots, default=-1) + 1)
    missing = _missing_slots(filled, target, promise)
    waived = tuple(sorted(promise.waived - filled))
    return UploadGaps(
        expected=target,
        stored=len(filled),
        missing=missing,
        live=activity.live,
        waived=waived,
        manifested=bool(promise.manifest),
    )


def describe_slots(slots: Sequence[int], *, limit: int = 6) -> str:
    """Numbered places as page numbers, run together into ranges.

    Three hundred and ten missing places listed one by one is not something
    anybody reads. "1,201-1,510" is. Slots count from zero and pages from
    one, so the conversion happens here rather than at each call site.
    """
    if not slots:
        return ""
    ordered = sorted(set(int(slot) for slot in slots))
    runs: list[tuple[int, int]] = []
    for slot in ordered:
        if runs and slot == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], slot)
        else:
            runs.append((slot, slot))
    shown = [
        f"{first + 1:,}" if first == last else f"{first + 1:,}-{last + 1:,}"
        for first, last in runs[:limit]
    ]
    if len(runs) > limit:
        shown.append(f"and {len(runs) - limit:,} more")
    return ", ".join(shown)


def advance_book(book_id: str) -> str:
    """Move a book to its next stage if it is ready for one.

    This is the pipeline's clock. It is called from whatever happens to be
    watching — the dashboard's poll, a cron, a command — and does nothing
    at all unless the book's own state says the next stage can start. Every
    transition writes the new status *before* it spawns the work, so a
    second caller a moment later sees a book that is already moving and
    leaves it alone. That is what makes it safe to call from a browser poll
    that several people may have open at once.

    Returns the transition it made, or a word for why it made none.
    """
    book = db.get_book(book_id)
    if book is None:
        return "unknown-book"
    status = str(book.get("status") or "")

    if status == "awaiting_upload":
        found = discover_uploads(book_id, str(book.get("upload_batch") or ""))
        activity = upload_activity(book_id)
        if activity.live:
            return "upload-in-progress"
        if not found:
            # A book that was named and then abandoned would otherwise wait
            # for ever, and be swept for ever, at the cost of a listing of
            # an empty prefix each time.
            #
            # The timestamp has to be *there* for this. `_seconds_since`
            # reports a missing or unreadable moment as infinitely old,
            # which is the right answer everywhere else it is used — a task
            # that may be dead, a heartbeat that may have stopped — and the
            # exactly wrong one here, where it would close a book that was
            # made a second ago.
            born = book.get("created_at")
            if born and _seconds_since(born) >= ABANDONED_UPLOAD_SECONDS:
                db.claim_book_status(
                    book_id,
                    expected="awaiting_upload",
                    new="failed",
                    error=(
                        "No files ever arrived for this book. Start it "
                        "again and send the pages."
                    ),
                )
                return "abandoned"
            return "waiting-for-upload"
        # A stale heartbeat is proof that the browser stopped, not proof that
        # its selection was complete. The second real long-book attempt made
        # this distinction concrete: it announced 731 files, went quiet for
        # twelve minutes, and the 180-second fallback bound the 49 numbered
        # slots then present into another partial book. If a target is known,
        # every target slot must exist; otherwise the book stays resumable and
        # no partial edition is presented as finished (EL-109).
        # A person's "Carry on without the missing pages" is honoured here
        # and nowhere looser: only the places it named stop counting
        # (EL-144).
        selection_complete = upload_selection_complete(
            found, activity.expected, promise=upload_promise(book_id)
        )
        if not selection_complete:
            return "upload-interrupted"
        # When the browser told us the selection size, complete numbered-slot
        # coverage is stronger evidence than either a delayed final marker or
        # a silence timer. Markerless legacy uploads still need the timer.
        if activity.expected is None and not uploads_have_settled(
            found, activity=activity
        ):
            return "upload-in-progress"
        # Claim, do not merely announce. Two pollers reaching this line
        # together used to both write the status and both spawn the task.
        if not db.claim_book_status(
            book_id, expected="awaiting_upload", new="inspecting"
        ):
            return "already-moving"
        start_inspection_or_record(book_id)
        return "inspecting"

    if status == "inspecting":
        # Nothing else will move this book if the task that was going to is
        # gone, so the age of the record is the only evidence available —
        # and the database's own clock reads it, so a container whose clock
        # is fast cannot declare a healthy book dead.
        if not db.claim_stalled_book(
            book_id,
            expected="inspecting",
            new="inspecting",
            older_than_seconds=INSPECTION_TIMEOUT_SECONDS,
        ):
            return "inspecting"
        start_inspection_or_record(book_id)
        return "inspecting-again"

    if status == "ready":
        if not db.claim_book_status(book_id, expected="ready", new="reading"):
            return "already-moving"
        try:
            where = start_reading(book_id)
        except Exception as exc:
            db.set_book_status(book_id, "failed", error=str(exc)[:2000])
            raise
        if where == "nothing-to-do":
            db.set_book_status(book_id, "complete")
            return "complete"
        return "reading"

    if status == "reading":
        if db.book_progress(book_id).complete:
            from mdcs.cloud import tasks

            moved = tasks.finish_book(book_id)
            if moved != "complete" or not unplanned_sources(book_id):
                return moved
            status = "complete"
        elif _reading_has_stalled(book_id):
            # The fan-out is gone and the pages it was going to read are
            # still waiting. Nothing else in the pipeline can notice this:
            # a book leaves `reading` only by reaching its total, so a lost
            # fan-out leaves it counting towards a number it will never
            # reach, with no control in the interface that can restart it.
            #
            # `start_reading` asks the database which pages are outstanding,
            # and a page that already has a reading is not one of them, so
            # this cannot read a page twice or write over one.
            if db.claim_stalled_book(
                book_id,
                expected="reading",
                new="reading",
                older_than_seconds=READING_STALL_SECONDS,
            ):
                start_reading(book_id)
                return "reading-again"
            return "reading"

    # Past this point the book has been planned at least once. Anything that
    # reached the bucket afterwards — a file that arrived late, a second set
    # of photographs added to a finished book — is invisible to a pipeline
    # that only ever looks while a book is `awaiting_upload`. This is the
    # net under that: an object with no page is a reason to inspect again,
    # and inspection is additive so the pages already read are untouched.
    #
    # Only at the end, deliberately. The sweep costs a listing of the whole
    # prefix, and running it on every three-second poll of a book that is
    # mid-read would be seven hundred keys listed twenty times a minute for
    # an hour to answer a question that only changes when a book finishes.
    if status in {"complete", "failed"}:
        late = unplanned_sources(book_id)
        if late and uploads_have_settled(
            late, activity=upload_activity(book_id)
        ):
            if not db.claim_book_status(
                book_id, expected=status, new="inspecting"
            ):
                return "already-moving"
            start_inspection_or_record(book_id)
            return "inspecting-late-arrivals"

    return status or "unknown"


def _reading_has_stalled(
    book_id: str, *, stall_seconds: float = READING_STALL_SECONDS
) -> bool:
    """Whether a book at ``reading`` has had nothing happen for too long.

    Measured on the *pages*, not on the book: a book's own record is written
    once when the reading starts and not again until it ends, so its age
    grows steadily through a perfectly healthy run of seven hundred pages.
    A page row, by contrast, is touched every time one is claimed, read, or
    given up on — so if the newest of those is old, every worker is gone.

    A book with no page rows at all falls back to the book's own age, which
    is the only evidence there is.
    """
    try:
        latest = db.last_page_activity(book_id)
    except Exception:
        return False
    if latest is None:
        book = db.get_book(book_id)
        latest = (book or {}).get("updated_at")
    return _seconds_since(latest) >= stall_seconds


def sweep_books(*, limit: int = 200) -> dict[str, str]:
    """Push every part-finished book along. The pipeline's clock.

    Until this existed the only caller of :func:`advance_book` in the whole
    repository was the dashboard's polling fragment, which means the
    pipeline ran exactly as long as somebody had a browser tab open on it —
    while the upload panel, in good faith, told them they could close it.

    Deliberately cheap and deliberately dull: it walks the books that are
    part-way through, oldest attention first, and calls the same function a
    watching browser would. Every transition it can make is a claim, so
    running this and a browser poll and a second sweeper at the same moment
    produces the same book as running any one of them.

    One book's failure is not allowed to end the sweep — the next book has
    nothing to do with it — so each is caught and reported in the result.
    """
    outcomes: dict[str, str] = {}
    for book in db.books_in_flight(limit=limit):
        book_id = str(book.get("id") or "")
        if not book_id:
            continue
        try:
            outcomes[book_id] = advance_book(book_id)
        except Exception as exc:
            outcomes[book_id] = f"error: {str(exc)[:200]}"
    return outcomes


def unplanned_sources(book_id: str) -> list[objects.StoredObject]:
    """Objects in this book's prefix that no page was ever planned from.

    Empty for a healthy book, and the whole diagnosis for an unhealthy one:
    a book showing 45 pages with 37 of these is a book that was planned
    while its upload was still running.
    """
    book = db.get_book(book_id)
    if book is None:
        return []
    try:
        found = discover_uploads(book_id, str(book.get("upload_batch") or ""))
        planned = db.planned_source_keys(book_id)
    except Exception:
        return []
    return [item for item in found if item.key not in planned]


__all__ = [
    "DEFAULT_UPLOAD_SLOTS",
    "MAX_UPLOAD_SLOTS",
    "CloudIngestError",
    "InspectionResult",
    "UPLOAD_CONTENT_TYPE",
    "UPLOAD_SETTLE_SECONDS",
    "INSPECTION_TIMEOUT_SECONDS",
    "ABANDONED_UPLOAD_SECONDS",
    "INSPECT_WORKERS",
    "READING_STALL_SECONDS",
    "STUB_WRITE_CHUNK",
    "advance_book",
    "sweep_books",
    "UploadSession",
    "discover_uploads",
    "inspect_uploads",
    "modal_configured",
    "start_preparation",
    "open_upload",
    "open_upload_destinations",
    "upload_gaps",
    "UploadGaps",
    "upload_promise",
    "UploadPromise",
    "carry_on_without_missing",
    "FILL_HEADROOM_SLOTS",
    "MANIFEST_MARKER",
    "WAIVER_MARKER",
    "describe_slots",
    "refusal_sentence",
    "start_inspection",
    "start_inspection_or_record",
    "start_reading",
    "unplanned_sources",
    "upload_activity",
    "UploadActivity",
    "UPLOAD_HEARTBEAT_GRACE_SECONDS",
    "UPLOAD_HEARTBEAT_SECONDS",
    "uploads_have_settled",
    "upload_selection_complete",
    "next_free_slot",
]
