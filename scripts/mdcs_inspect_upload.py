#!/usr/bin/env python3
"""Inspect a cloud upload, and optionally read the book it contains.

This is what the application starts as a detached process when Modal is not
configured. It is also the way to recover a book by hand: inspection and
reading are both idempotent, so re-running either after a failure picks up
where the last run stopped without touching a page that already has a
reading.

Usage:

    # What arrived, how many pages it holds, one task stub per page.
    .venv/bin/python scripts/mdcs_inspect_upload.py --book <book id>

    # The same, then read every pending page here instead of on Modal.
    .venv/bin/python scripts/mdcs_inspect_upload.py --book <id> --read

    # Read only; the stubs already exist.
    .venv/bin/python scripts/mdcs_inspect_upload.py --book <id> --read-only

Reading sends page images to the configured AI vision service. That is the
same external transfer the application's own reading button performs, and
--read is the explicit instruction to make it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from mdcs.config import load_project_environment  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Inspect and read a book uploaded to the MDCS bucket.",
    )
    parser.add_argument("--book", required=True, help="The book's id.")
    parser.add_argument(
        "--read",
        action="store_true",
        help="After inspection, read every pending page in this process.",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="Skip inspection and read the pending pages that already exist.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=6,
        help="How many pages to read at once (default: 6).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = _build_parser().parse_args(argv)
    load_project_environment(APP_ROOT / ".env")

    from mdcs.cloud import db, ingest, tasks

    if not db.database_configured():
        print(
            "No pipeline database is configured. Set MDCS_DATABASE_URL.",
            file=sys.stderr,
        )
        return 2

    if not arguments.read_only:
        try:
            result = ingest.inspect_uploads(arguments.book)
        except Exception as exc:
            print(f"Inspection failed: {exc}", file=sys.stderr)
            return 1
        print(
            f"{result.source_count} file(s) held {result.total_pages} page(s); "
            f"{result.stubs_written} task stub(s) written."
        )
        for skipped in result.skipped:
            print(f"  skipped {skipped}")

    if not (arguments.read or arguments.read_only):
        return 0

    jobs = tasks.page_jobs_for_book(arguments.book)
    if not jobs:
        print("Nothing left to read.")
        return 0
    db.set_book_status(arguments.book, "reading")
    print(f"Reading {len(jobs)} page(s) with {arguments.workers} worker(s)…")
    outcomes = tasks.process_pages_locally(jobs, workers=arguments.workers)
    read = sum(1 for outcome in outcomes if outcome["ok"])
    failed = len(outcomes) - read
    status = tasks.finish_book(arguments.book)
    print(f"{read} page(s) read, {failed} failed. The book is {status}.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
