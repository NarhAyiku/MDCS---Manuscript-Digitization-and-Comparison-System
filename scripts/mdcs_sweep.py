#!/usr/bin/env python3
"""Push every part-finished book along. The pipeline's clock, as a command.

MDCS moves a book from stage to stage in :func:`mdcs.cloud.ingest.advance_book`,
and for a long time the only thing that ever called it was the dashboard's
polling fragment. That made an open browser tab a load-bearing part of the
architecture: the upload panel told the person they could close the tab, and
if they did so while the pages were being counted, the book stopped at
``ready`` — fully planned, nothing wrong with it, and nothing coming.

On Modal this is a scheduled function (``sweep`` in
:mod:`mdcs.cloud.modal_app`) and there is nothing to run here. This command
is for a deployment without Modal, where it belongs in a cron job::

    */2 * * * * /path/to/.venv/bin/python /path/to/scripts/mdcs_sweep.py

It is safe to run as often as you like, and safe to run twice at once: every
transition it can make is a conditional claim against the book's current
status, so two sweepers racing produce exactly the book one sweeper would.

Nothing here reads a page or spends anything at the vision service by
itself; it starts the tasks that do, exactly as a watching browser would.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from mdcs.config import load_project_environment  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Advance every part-finished book in the cloud pipeline.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=200,
        help="How many books to consider in one pass (default: 200).",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Print nothing when no book needed anything.",
    )
    arguments = parser.parse_args(argv)
    load_project_environment(APP_ROOT / ".env")

    from mdcs.cloud import db, ingest

    if not db.database_configured():
        print(
            "No pipeline database is configured. Set MDCS_DATABASE_URL.",
            file=sys.stderr,
        )
        return 2

    outcomes = ingest.sweep_books(limit=max(1, arguments.limit))
    moved = {
        book_id: outcome
        for book_id, outcome in outcomes.items()
        # The states that mean "looked at, nothing to do" are the common
        # case and are not worth a line in a log that runs every two
        # minutes for ever.
        if outcome
        not in {
            "waiting-for-upload",
            "upload-in-progress",
            "inspecting",
            "reading",
            "complete",
            "failed",
            "already-moving",
        }
    }
    if not outcomes and arguments.quiet:
        return 0
    print(
        json.dumps(
            {"considered": len(outcomes), "acted_on": moved},
            indent=2,
            sort_keys=True,
        )
    )
    return 1 if any(str(v).startswith("error:") for v in outcomes.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
