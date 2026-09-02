"""The Modal deployment: one container per page, hundreds at a time.

Deploy with::

    modal deploy mdcs/cloud/modal_app.py

That publishes two functions. ``inspect_book`` is the ingestion task from
:mod:`mdcs.cloud.ingest` — one short call per book. ``process_page`` is the
unit from :mod:`mdcs.cloud.tasks`, and it is the one that matters: mapping it
over a book's page stubs is what turns a reading run from "seven hundred
pages, one after another, for most of a day" into "seven hundred pages, as
many at once as the vision service will answer".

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

import modal

APP_NAME = os.environ.get("MDCS_MODAL_APP", "mdcs").strip() or "mdcs"

app = modal.App(APP_NAME)

# The worker image carries the reading dependencies and nothing else: no
# Streamlit, no docx or PDF writers, no Supabase client. A page reader does
# not export books, and an image that does not install what it cannot use
# starts faster and has less to go wrong in it.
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
    )
    # The MDCS package itself travels with the image rather than being
    # installed from an index, so a worker always runs the code that was
    # deployed with it.
    .add_local_python_source("mdcs")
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
    # by transfer, not by model time.
    timeout=1800,
)
def inspect_book(book_id: str) -> dict:
    """Count the pages that were uploaded and write their task stubs."""
    from mdcs.cloud import ingest

    result = ingest.inspect_uploads(book_id)
    return {
        "book_id": result.book_id,
        "source_count": result.source_count,
        "total_pages": result.total_pages,
        "skipped": result.skipped,
    }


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
        return {"book_id": book_id, "pages": 0, "read": 0, "failed": 0}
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


@app.local_entrypoint()
def main(book_id: str, inspect: bool = False) -> None:
    """Run a book from a terminal: ``modal run modal_app.py --book-id …``."""
    if inspect:
        print(inspect_book.remote(book_id))
    print(read_book.remote(book_id))
