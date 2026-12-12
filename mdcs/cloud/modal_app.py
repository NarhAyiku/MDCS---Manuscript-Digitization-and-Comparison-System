"""The Modal deployment: one container per page, hundreds at a time.

Deploy with::

    modal deploy mdcs/cloud/modal_app.py

``inspect_book`` is the ingestion task from :mod:`mdcs.cloud.ingest` — one
short call per book, which goes on to start the reading it just made
possible. ``process_page`` is the unit from :mod:`mdcs.cloud.tasks`, and it
is the one that matters: mapping it over a book's page stubs is what turns a
reading run from "seven hundred pages, one after another, for most of a day"
into "seven hundred pages, as many at once as the vision service will
answer". ``read_book`` is that mapping as one call. And ``sweep`` runs every
ten minutes on Modal's own schedule, so that a book left alone still
finishes — which is what the upload panel has always promised and, until
this function, could not deliver.

This file is deliberately thin. It contains no reading logic at all — only
the image, the secrets, the concurrency limits, and the mapping. Everything
it calls also runs unchanged on a laptop through
``mdcs.cloud.tasks.process_pages_locally``, so Modal is a way of running MDCS
rather than a place some of MDCS lives.

Two limits are set here rather than left to default:

- ``max_containers`` caps the fan-out. The bottleneck is not Modal, it is the
  vision provider's rate limit, and a thousand simultaneous containers would
  simply convert one rate-limit rejection per page into money spent on
  containers waiting to be rejected.
- ``retries`` is small and deliberate. ``process_page`` returns rather than
  raises for a page it genuinely cannot read, so a retry here only ever
  re-runs an invocation that failed on infrastructure — a dropped bucket
  connection, a container evicted mid-page — which is the only kind of
  failure retrying can fix.
"""

from __future__ import annotations

import os
from pathlib import Path

import modal

APP_NAME = os.environ.get("MDCS_MODAL_APP", "mdcs").strip() or "mdcs"

#: How often the pipeline's clock ticks (see ``sweep``).
SWEEP_MINUTES = 10

#: The carried fonts, found from this file so `modal deploy` works from any
#: working directory.
FONTS_DIRECTORY = Path(__file__).resolve().parent.parent.parent / "assets" / "fonts"

app = modal.App(APP_NAME)

# The worker image carries the reading dependencies, the two file writers,
# and the book's typeface — and no Streamlit and no Supabase client. The
# writers and the fonts are here because the workers now build the finished
# book themselves when the reading ends (``prepare_book``, EL-158), so that
# a visit downloads the files instead of building them in the browser.
image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("libglib2.0-0")
    .pip_install(
        "Pillow>=10.4,<13",
        "pillow-heif>=0.16,<2",
        "opencv-python-headless>=4.10,<5",
        "numpy>=1.26,<3",
        "pypdfium2>=4,<5",
        "pymupdf>=1.24,<2",
        "pydantic>=2.13,<3",
        "openai>=2.46,<3",
        "anthropic>=0.116,<1",
        "google-genai>=1.60,<2",
        "boto3>=1.34,<2",
        "psycopg[binary]>=3.2,<4",
        # The two editions `prepare_book` writes. Pinned as requirements.txt
        # pins them, so the worker draws the same book the web process
        # would.
        "python-docx>=1.1,<2",
        "reportlab>=4.2,<5",
        # A worker hands work to other workers — `sweep` starts an
        # inspection, an inspection starts a reading — so the client has to
        # be in here, not only on the machine that deployed it.
        "modal>=0.64,<2",
    )
    # A container has to know the name of the app it is running in.
    #
    # `ingest.modal_configured()` asks for two things: the client library
    # and MDCS_MODAL_APP. On Render both are set, so the web process hands
    # work to Modal correctly. Inside a Modal container neither was, and
    # the failure is silent by design — `start_inspection` falls back to a
    # detached local subprocess, which is right on a laptop and useless
    # here, because the container exits the moment the function returns and
    # takes the subprocess with it. The book sits at `inspecting` for ever,
    # and the sweep that was meant to rescue it puts every book into that
    # state. Verified on the live app: a book the sweep moved to
    # `inspecting` never left it, while `inspect_book.remote()` on the same
    # book finished in 9.5 seconds (EL-099).
    #
    # Baked into the image rather than added to the secret so it cannot
    # drift from the app it is actually deployed as.
    .env({"MDCS_MODAL_APP": APP_NAME})
    # The MDCS package itself travels with the image rather than being
    # installed from an index, so a worker always runs the code that was
    # deployed with it.
    .add_local_python_source("mdcs")
    # The book's typeface travels with it. `mdcs.exporters` finds the fonts
    # at `<package parent>/assets/fonts`, and `add_local_python_source` puts
    # the package at /root/mdcs, so the fonts go to /root/assets/fonts. A
    # worker without them would still draw a PDF — in DejaVu, 28% wider,
    # every line in a different place (EL-112, EL-124) — which is why
    # `prepare_and_store` checks for them and records a fault instead of
    # keeping such a file.
    .add_local_dir(str(FONTS_DIRECTORY), remote_path="/root/assets/fonts")
)

# One secret holds everything a worker needs: the vision provider keys, the
# bucket credentials, and the database URL. Create it once with
#   modal secret create mdcs-secrets OPENAI_API_KEY=... MDCS_DATABASE_URL=...
# No credential is ever written into this file.
secrets = [modal.Secret.from_name("mdcs-secrets")]


@app.function(
    image=image,
    secrets=secrets,
    # A page is minutes of model time at worst. Fifteen leaves room for a
    # slow generation and a retry inside the function without leaving a
    # wedged container running for an hour.
    timeout=900,
    retries=modal.Retries(max_retries=2, initial_delay=5.0),
    max_containers=40,
)
def process_page(job: dict) -> dict:
    """Read one page. The mapped unit."""
    from mdcs.cloud import tasks

    return tasks.process_page(job)


@app.function(
    image=image,
    secrets=secrets,
    # Inspection downloads the upload and reads its page tree. It is bounded
    # by transfer, not by model time — and it now does that transfer many
    # files at a time, so this ceiling is far further away than it was.
    timeout=1800,
)
def inspect_book(book_id: str) -> dict:
    """Count the pages that were uploaded, then start reading them.

    The second half is the important half. Inspection used to end by setting
    the book to ``ready`` and returning to nobody: the only thing in MDCS
    that moved a book from ``ready`` to ``reading`` was a browser poll, and
    the upload panel — correctly, because the bytes were already in the
    bucket — told the person they could close the tab. Closing it while the
    pages were being counted left a fully planned book that nothing would
    ever read.

    The claim is what makes this safe to do here as well as from a watching
    browser: whichever of them gets there first moves the book, and the
    other is told it has already moved and does nothing.
    """
    from mdcs.cloud import db, ingest

    result = ingest.inspect_uploads(book_id)
    reading = db.claim_book_status(book_id, expected="ready", new="reading")
    if reading:
        read_book.spawn(book_id)
    return {
        "book_id": result.book_id,
        "source_count": result.source_count,
        "total_pages": result.total_pages,
        "skipped": result.skipped,
        "reading_started": reading,
    }


@app.function(
    image=image,
    secrets=secrets,
    schedule=modal.Period(minutes=SWEEP_MINUTES),
    timeout=600,
)
def sweep() -> dict:
    """Push every part-finished book along, whether or not anyone is looking.

    This is the pipeline's clock, and until it existed there was not one.
    ``advance_book`` had a single caller in the entire repository — the
    dashboard's polling fragment — so a book progressed for exactly as long
    as a browser tab stayed open on it. Everything else was already durable:
    the objects survive a closed tab, the rows survive a redeploy, and the
    task stubs survive both. Only the thing that noticed was not.

    Ten minutes. It was two, on the reasoning that a pass is only a handful
    of queries — but each pass also starts a container, and at two minutes
    that is 720 of them a day whether or not anybody has sent a book. In
    November 2026 nothing was read and the app still cost $3.99 (EL-197).
    Somebody watching the book's page does not wait for this: the open page
    moves the book along itself. The ten minutes are only ever waited by a
    book whose owner closed the tab.
    """
    from mdcs.cloud import ingest

    return ingest.sweep_books()


@app.function(image=image, secrets=secrets, timeout=3600)
def read_book(book_id: str) -> dict:
    """Fan one book's pages out and wait for them, from inside Modal.

    This is the form used when the trigger itself should be a Modal call —
    the web application spawns this one function and returns immediately,
    instead of holding a mapping open across a Streamlit rerun.
    """
    from mdcs.cloud import db, tasks

    jobs = tasks.page_jobs_for_book(book_id)
    if not jobs:
        # Nothing outstanding still needs a verdict written: a book claimed
        # for reading whose pages were all read by an earlier run would
        # otherwise stay at `reading` for ever on a technicality.
        return {
            "book_id": book_id,
            "pages": 0,
            "read": 0,
            "failed": 0,
            "status": tasks.finish_book(book_id),
        }
    db.set_book_status(book_id, "reading")
    read = failed = 0
    for outcome in process_page.map(jobs, return_exceptions=True):
        if isinstance(outcome, Exception) or not outcome.get("ok"):
            failed += 1
        else:
            read += 1
    status = tasks.finish_book(book_id)
    return {
        "book_id": book_id,
        "pages": len(jobs),
        "read": read,
        "failed": failed,
        "status": status,
    }


@app.function(
    image=image,
    secrets=secrets,
    # A first build of a 1,100-page book measures every page's lines on its
    # photograph (close to an hour), draws the sheets (twenty minutes), and
    # scores every page against its photograph (an hour). Half an hour cut
    # every build of the day short, nine times (EL-176). Two hours holds
    # the build and most of the scoring; the record is written as soon as
    # the files are stored, so a scoring cut short costs only its tail.
    # `store_adapter.PREPARING_TIMEOUT_MINUTES` matches this so a lost
    # build is offered again when this would have given up.
    timeout=7200,
)
def prepare_book(book_id: str) -> dict:
    """Build a finished book's Word and PDF files and keep them (EL-158).

    Spawned by ``finish_book`` at the end of a reading, and again — once —
    when a page is corrected. Everything it does is recorded on the book
    row; it returns the record and raises nothing, so Modal never retries
    and bills a build that failed for a reason only a person can fix.
    """
    from mdcs.cloud import store_adapter

    return store_adapter.prepare_and_store(book_id)


@app.local_entrypoint()
def main(book_id: str, inspect: bool = False) -> None:
    """Run a book from a terminal: ``modal run modal_app.py --book-id …``."""
    if inspect:
        print(inspect_book.remote(book_id))
    print(read_book.remote(book_id))
