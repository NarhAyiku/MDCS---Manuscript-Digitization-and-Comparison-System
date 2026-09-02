"""The cloud pipeline: upload straight to a bucket, read pages in parallel.

The original MDCS pipeline is a single Streamlit process holding a mounted
disk. Every uploaded file passes through the server's memory on its way in
(``render.yaml`` names this explicitly as the reason the service is on a
Standard plan), every page is read by a thread in a detached child process,
and progress is discovered by re-reading a JSON manifest. That works, and
for a local pilot it is the right shape. It stops working when a book is
several gigabytes of photographs and the people waiting for it are not
sitting at the machine that is doing the work.

This package is the other shape:

- **The bucket receives the file, not the app.** The browser is handed a
  pre-signed URL and PUTs the bytes directly to S3 or R2. The Streamlit
  process never holds the upload, so a 400-page book costs it nothing.
- **A background task inspects what landed.** It streams the object to a
  temporary file, counts the pages, and writes a parent book record with one
  task stub per page. Inspection is cheap: it opens the document and asks
  how many pages there are, and does not render any of them.
- **The pages are read in parallel, elsewhere.** Each stub becomes one
  invocation of :func:`mdcs.cloud.tasks.process_page`, run on Modal, which
  writes its own result row and lets its database connection go immediately.
- **Progress is a query, not a file.** Anyone with the book's id can watch
  the count climb and read finished pages as they arrive, from any browser.
- **The book comes back out as a book.** ``store_adapter`` reads the finished
  rows back as a ``ProjectStore``, so the existing e-book exports build a
  Word or PDF file from pages that were never on this machine.

Nothing here is required. Every entry point reports itself unconfigured when
its credentials are absent, and the existing local pipeline is untouched by
that. A deployment adopts this by setting the bucket and database variables
listed in ``.env.example``, and nothing else changes.
"""

from __future__ import annotations

__all__ = [
    "cloud_pipeline_configured",
    "cloud_pipeline_status",
]


def cloud_pipeline_status() -> dict[str, bool | str]:
    """Report which halves of the cloud pipeline this deployment has.

    Both halves are needed: a bucket with no database has nowhere to record
    what was uploaded, and a database with no bucket has nothing to read.
    The report names what is missing rather than returning a bare False, so
    the interface can say which variable to set instead of "not available".
    """
    from mdcs.cloud import db, objects

    has_bucket = objects.object_store_configured()
    has_database = db.database_configured()
    missing = []
    if not has_bucket:
        missing.append("a storage bucket (MDCS_OBJECT_STORE_BUCKET)")
    if not has_database:
        missing.append("a database (MDCS_DATABASE_URL)")
    return {
        "ready": has_bucket and has_database,
        "object_store": has_bucket,
        "database": has_database,
        "message": (
            ""
            if has_bucket and has_database
            else "The cloud pipeline needs " + " and ".join(missing) + "."
        ),
    }


def cloud_pipeline_configured() -> bool:
    """True when uploads can go to a bucket and results to a database."""
    return bool(cloud_pipeline_status()["ready"])
