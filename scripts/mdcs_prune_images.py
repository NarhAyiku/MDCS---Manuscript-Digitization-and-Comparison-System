#!/usr/bin/env python3
"""Find the stored page images that no page uses any more.

Every reading of a page stores a fresh picture of it under a name of its own
(``mdcs.cloud.objects.page_image_key``), so that a page which moves keeps the
picture it was read from. Reading a book again therefore leaves the earlier
pictures behind. Nothing ever cleared them, and by December 2026 they were
half of everything in the bucket (EL-200).

By itself this command only reports. ``--delete`` removes what it lists.

It can only ever name a page image: an object under ``books/<id>/pages/``.
The photographs people sent are under ``source/`` and the finished files
under ``prepared/``, and neither is ever a candidate. A page image is listed
only when no row of ``mdcs_pages`` points at it *and* it is more than a day
old — a worker stores the picture before it records the reading, so a new
picture nobody points at yet is work in progress, not waste.

Usage::

    .venv/bin/python scripts/mdcs_prune_images.py            # report
    .venv/bin/python scripts/mdcs_prune_images.py --delete   # remove them
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from mdcs.config import load_project_environment  # noqa: E402

PAGE_IMAGE = re.compile(r"^books/([^/]+)/pages/[^/]+\.png$")
MINIMUM_AGE = timedelta(hours=24)


def unused_images(stored: Iterable, in_use: set[str], *, now: datetime) -> list:
    """The stored page images nothing points at and nothing is about to."""
    unused = []
    for item in stored:
        if not PAGE_IMAGE.match(item.key) or item.key in in_use:
            continue
        # An image whose age cannot be read is kept: the doubt is free, and
        # the mistake is not.
        if not item.last_modified:
            continue
        written = datetime.fromisoformat(item.last_modified)
        if written.tzinfo is None:
            written = written.replace(tzinfo=timezone.utc)
        if now - written >= MINIMUM_AGE:
            unused.append(item)
    return unused


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="List stored page images that no page uses any more."
    )
    parser.add_argument(
        "--delete", action="store_true", help="remove them (default: only report)"
    )
    arguments = parser.parse_args(argv)
    load_project_environment(APP_ROOT / ".env")

    from mdcs.cloud import db, objects

    if not (db.database_configured() and objects.object_store_configured()):
        print("The storage bucket and the database must both be set.", file=sys.stderr)
        return 2

    # The bucket first, then the database: a page read between the two is
    # then in the database's answer, never only in the bucket's.
    stored = objects.list_objects("books/")
    in_use = db.image_keys_in_use()
    images = [item for item in stored if PAGE_IMAGE.match(item.key)]
    if images and not in_use:
        print(
            "The database names no page image at all, which is not believable "
            "beside a full bucket. Nothing was listed or removed.",
            file=sys.stderr,
        )
        return 2

    unused = unused_images(images, in_use, now=datetime.now(timezone.utc))
    by_book: dict[str, list] = defaultdict(list)
    for item in unused:
        by_book[PAGE_IMAGE.match(item.key).group(1)].append(item)

    def gigabytes(items: Iterable) -> float:
        return sum(item.size for item in items) / 1e9

    print(f"In the bucket:      {len(stored):6d} files  {gigabytes(stored):7.2f} GB")
    print(f"Page images:        {len(images):6d} files  {gigabytes(images):7.2f} GB")
    print(f"No page uses these: {len(unused):6d} files  {gigabytes(unused):7.2f} GB")
    for book_id, items in sorted(by_book.items(), key=lambda pair: -gigabytes(pair[1])):
        print(f"  book {book_id}: {len(items):6d} files  {gigabytes(items):7.2f} GB")

    if not arguments.delete:
        print("Nothing was removed. Run again with --delete to remove them.")
        return 0
    removed = objects.delete_in_batches(item.key for item in unused)
    print(f"Removed {removed} files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
