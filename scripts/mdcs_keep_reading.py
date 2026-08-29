#!/usr/bin/env python3
"""Keep a batch's background reading alive until every page is read.

The detached reader (scripts/mdcs_read_all.py via mdcs/background_reading.py)
has been observed dying silently partway through a large run. Every finished
page is committed as it completes, so a restart simply resumes with the
pages that still need reading. This keeper watches the run and:

  * restarts it (up to --max-restarts times) if it stops while unread
    pages remain, and
  * builds the side-by-side review documents once nothing is left to read
    (or restarts are exhausted).

Restarting an accurate run re-sends the remaining page photographs to the
configured AI service; run this only after such a transfer has already been
authorized for the batch (this keeper exists to finish exactly that
authorized run). Run detached so it survives app restarts:

    .venv/bin/python -c "import subprocess; subprocess.Popen(
        ['.venv/bin/python', 'scripts/mdcs_keep_reading.py'],
        start_new_session=True)"
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from mdcs.background_reading import (  # noqa: E402
    background_read_status,
    start_background_read,
)
from mdcs.core import ProjectStore  # noqa: E402
from mdcs.reading import pages_needing_reading  # noqa: E402

POLL_SECONDS = 120


def log(message: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] {message}", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Keep a background reading run alive until it finishes.",
    )
    parser.add_argument("--project", default="manuscript_project")
    parser.add_argument("--batch", default=None)
    parser.add_argument("--max-restarts", type=int, default=6)
    args = parser.parse_args(argv)

    project = Path(args.project)
    store = ProjectStore(project)
    batch_id = args.batch or store.active_batch_id()
    restarts = 0

    log(f"Keeping the reading of {batch_id} alive (project: {project}).")
    while True:
        status = background_read_status(project)
        if status is not None and status.get("running"):
            time.sleep(POLL_SECONDS)
            continue

        remaining = pages_needing_reading(
            store, batch_id=batch_id, scope="not-accurate"
        )
        if not remaining:
            log("Every page has an accurate reading.")
            break
        if restarts >= args.max_restarts:
            log(
                f"{len(remaining)} page(s) still need reading but the "
                f"restart budget ({args.max_restarts}) is spent; building "
                "documents from what was read."
            )
            break
        restarts += 1
        log(
            f"Reader is not running and {len(remaining)} page(s) remain; "
            f"restart {restarts} of {args.max_restarts}."
        )
        try:
            state = start_background_read(
                project,
                batch_id=batch_id,
                mode="accurate",
                send_to_ai=True,
            )
            log(f"Restarted reader with pid {state['pid']}.")
        except (RuntimeError, ValueError) as exc:
            log(f"Could not restart the reader: {exc}")
        time.sleep(POLL_SECONDS)

    command = [
        sys.executable,
        str(APP_ROOT / "scripts" / "mdcs_review_doc.py"),
        "--project",
        str(project),
        "--batch",
        batch_id,
    ]
    log(f"Building review documents: {' '.join(command)}")
    result = subprocess.call(command, cwd=APP_ROOT)
    log(f"Review document build finished with exit code {result}.")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
