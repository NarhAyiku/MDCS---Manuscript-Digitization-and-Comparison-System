#!/usr/bin/env python3
"""Read the saved book (reference) uploads with the AI vision service.

This is the detached worker behind the Compare & Review page's book
reading. It renders the uploads stored in ``reference_uploads/`` into page
images, reads each page with the configured AI vision model, and saves
every page's text the moment it is done. Pages that already have text are
skipped, so rerunning after an interruption resumes instead of restarting.
When all pages are done the combined text is saved as the batch's
reference.

Usage:

    .venv/bin/python scripts/mdcs_read_book.py [--project DIR] [--batch ID]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from mdcs.book_reading import read_book  # noqa: E402
from mdcs.config import load_project_environment  # noqa: E402
from mdcs.core import ProjectStore  # noqa: E402
from mdcs.vlm import PAGE_LANGUAGES  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read the saved book uploads with AI vision."
    )
    parser.add_argument(
        "--project",
        default="manuscript_project",
        help="Project directory (default: manuscript_project).",
    )
    parser.add_argument(
        "--batch",
        default=None,
        help="Batch id (default: the active batch).",
    )
    parser.add_argument(
        "--language",
        default="auto",
        help=(
            "The language the book is written in, so the reader expects its "
            f"alphabet. One of {', '.join(PAGE_LANGUAGES)}, or any language "
            "name (default: auto)."
        ),
    )
    args = parser.parse_args(argv)

    # A detached worker gets no inherited Streamlit process environment, so
    # the project .env is what supplies the AI service key.
    load_project_environment(APP_ROOT / ".env")

    store = ProjectStore(Path(args.project))
    batch_id = args.batch or store.active_batch_id()
    if batch_id != store.active_batch_id():
        store.select_batch(batch_id)

    try:
        outcome = read_book(
            store,
            language=args.language,
            progress=lambda message: print(message, flush=True),
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if outcome.failures:
        for page_number, message in outcome.failures:
            print(f"page {page_number:>3}: FAILED: {message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
