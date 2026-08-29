"""Launch and monitor a detached batch-reading process.

A large reading run must not live inside a Streamlit script run: any rerun
(a widget click, a browser refresh, a code change) kills the script thread
mid-loop and strands the remaining pages. The reading loop itself already
lives in ``scripts/mdcs_read_all.py`` via the shared
``mdcs.reading.read_pages()`` pipeline, so this module runs that script as
its own detached process. The run then survives Streamlit reruns, closed
browser tabs, and app restarts; every finished page is committed to the
project manifest as it completes, which is also where the UI reads progress.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parent.parent
READER_SCRIPT = APP_ROOT / "scripts" / "mdcs_read_all.py"
STATE_FILENAME = "background_read.json"
LOG_FILENAME = "background_read.log"
_CHANNEL_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


def _channel_filename(filename: str, channel: str | None) -> str:
    """Give an independent reader channel its own state or log file."""
    if channel is None:
        return filename
    if _CHANNEL_PATTERN.fullmatch(channel) is None:
        raise ValueError(f"Invalid background-reading channel: {channel}")
    path = Path(filename)
    return f"{path.stem}_{channel}{path.suffix}"


def _state_path(project_root: Path, channel: str | None = None) -> Path:
    return Path(project_root) / _channel_filename(STATE_FILENAME, channel)


def _log_path(project_root: Path, channel: str | None = None) -> Path:
    return Path(project_root) / _channel_filename(LOG_FILENAME, channel)


def _pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        # A finished reader stays a zombie until its parent waits on it, and
        # kill(pid, 0) reports a zombie as alive. Reap it non-blockingly if
        # it is our child; after an app restart it is no longer our child
        # and the ChildProcessError fallback applies.
        reaped_pid, _ = os.waitpid(pid, os.WNOHANG)
        if reaped_pid == pid:
            return False
    except (ChildProcessError, OSError):
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def start_background_read(
    project_root: Path,
    *,
    batch_id: str,
    scope: str | None = None,
    language: str = "auto",
    workers: int = 6,
    channel: str | None = None,
) -> dict[str, Any]:
    """Start a detached AI reading run for the unread pages of a batch.

    Raises RuntimeError if a run is already active for this project.
    """
    if scope is not None and scope not in {
        "unread",
        "not-accurate",
        "cross-check",
        "all",
    }:
        raise ValueError(f"Unknown reading scope: {scope}")
    existing = background_read_status(project_root, channel=channel)
    if existing is not None and existing["running"]:
        raise RuntimeError(
            "A background reading run is already active for this project."
        )

    project_root = Path(project_root)
    command = [
        sys.executable,
        str(READER_SCRIPT),
        "--project",
        str(project_root),
        "--batch",
        batch_id,
        # A run also upgrades drafts left by the retired offline reader
        # (EL-023/EL-024: that text corrupts Ghanaian wording); saved AI
        # readings are always left alone.
        "--scope",
        scope or "not-accurate",
        "--language",
        language,
        # Several pages in flight at once: the run is dominated by AI
        # service round-trips, so concurrency shortens a large batch from
        # many hours to roughly hours/workers without changing results.
        "--workers",
        str(max(1, min(int(workers), 16))),
        # The reading button the user pressed is the explicit consent the
        # command-line reader refuses to start without.
        "--send-to-ai",
    ]

    log_path = _log_path(project_root, channel)
    with open(log_path, "w", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            command,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            cwd=str(APP_ROOT),
        )
    state = {
        "pid": process.pid,
        "batch_id": batch_id,
        "log": str(log_path),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "channel": channel,
    }
    _state_path(project_root, channel).write_text(
        json.dumps(state, indent=2), encoding="utf-8"
    )
    return state


def background_read_status(
    project_root: Path, *, channel: str | None = None
) -> dict[str, Any] | None:
    """Return the recorded run plus liveness, or None when nothing was started."""
    state_path = _state_path(project_root, channel)
    if not state_path.exists():
        return None
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        pid = int(state["pid"])
    except (ValueError, KeyError, json.JSONDecodeError):
        state_path.unlink(missing_ok=True)
        return None
    state["running"] = _pid_running(pid)
    state["log_tail"] = _read_log_tail(Path(state.get("log", "")))
    return state


def _read_log_tail(log_path: Path, lines: int = 8) -> list[str]:
    try:
        content = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [line for line in content.splitlines() if line.strip()][-lines:]


def stop_background_read(
    project_root: Path, *, channel: str | None = None
) -> bool:
    """Ask a running background read to stop; finished pages stay saved."""
    status = background_read_status(project_root, channel=channel)
    if status is None or not status["running"]:
        return False
    pid = int(status["pid"])
    try:
        # The reader was started as its own session leader, so signal the
        # whole group in case a child process is mid-page.
        os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            return False
    return True


def dismiss_background_read(
    project_root: Path, *, channel: str | None = None
) -> None:
    """Forget a finished run so the progress panel disappears."""
    status = background_read_status(project_root, channel=channel)
    if status is not None and status["running"]:
        raise RuntimeError("The background reading run is still active.")
    _state_path(project_root, channel).unlink(missing_ok=True)
