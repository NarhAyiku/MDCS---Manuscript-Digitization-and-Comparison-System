#!/usr/bin/env python3
"""Wait for the running background read to finish, then build review docs.

A batch reading run can take hours. This small watcher polls the background
reading state and, once the run is over (finished, stopped, or failed), it
rebuilds the side-by-side review documents for that batch so they reflect
every page that was read. Run it detached so it survives app restarts:

    .venv/bin/python -c "import subprocess; subprocess.Popen(
        ['.venv/bin/python', 'scripts/mdcs_after_read.py'],
        start_new_session=True)"
"""

from __future__ import annotations

import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from mdcs.background_reading import background_read_status  # noqa: E402

POLL_SECONDS = 120


def log(message: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] {message}", flush=True)


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    project = Path(args[0]) if args else Path("manuscript_project")

    batch_id: str | None = None
    log(f"Watching background reading state for {project}…")
    while True:
        status = background_read_status(project)
        if status is None:
            log("No background read is recorded; building documents now.")
            break
        batch_id = status.get("batch_id") or batch_id
        if not status.get("running"):
            log(f"Background read for {batch_id} has ended.")
            break
        time.sleep(POLL_SECONDS)

    command = [sys.executable, str(APP_ROOT / "scripts" / "mdcs_review_doc.py")]
    if batch_id:
        command += ["--batch", batch_id]
    log(f"Building review documents: {' '.join(command)}")
    result = subprocess.call(command, cwd=APP_ROOT)
    log(f"Review document build finished with exit code {result}.")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
