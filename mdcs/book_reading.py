"""Read the uploaded book (reference) files with the AI vision service.

The Compare & Review page needs the published book as plain text. Book
pages go through the same AI vision reader as manuscript pages, so a book
read on a laptop and a book read on the server produce the same text and
the same Ghanaian characters — the on-device readers this used to rely on
existed only on macOS and quietly degraded everywhere else.

Everything is saved to disk as it happens so the work survives browser
refreshes, app restarts, and the computer shutting down:

- the original uploaded files live in ``reference_uploads/``;
- every rendered page image and its finished text live in
  ``reference_source/`` (``page_NNN.png`` / ``page_NNN.txt``);
- ``reference_source/book_manifest.json`` records which uploads the pages
  came from, so a rerun with the same files resumes instead of restarting.

The reading loop itself runs in a detached process (started with
``start_book_read``) exactly like the manuscript background reading, so a
Streamlit rerun never kills it partway.
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from mdcs.core import (
    ProjectStore,
    ScannedReferenceError,
    decode_reference_upload,
)
from mdcs.layout import layout_to_plain_text
from mdcs.reference_reading import _render_pdf_pages, is_pdf
from mdcs.vlm import VLMError, process_manuscript_vlm
from mdcs.natural_order import natural_sorted

ProgressCallback = Callable[[str], None]

APP_ROOT = Path(__file__).resolve().parent.parent
READER_SCRIPT = APP_ROOT / "scripts" / "mdcs_read_book.py"
STATE_FILENAME = "book_read.json"
LOG_FILENAME = "book_read.log"
MANIFEST_FILENAME = "book_manifest.json"

#: Provider recorded for book pages read before the AI switch. Nothing
#: writes them any more, but saved projects still carry them.
APPLE_VISION_PROVIDER = "local_apple_vision"
TESSERACT_PROVIDER = "local_tesseract"
EMBEDDED_TEXT_PROVIDER = "embedded_text"

#: Book pages are rendered at ~300 DPI, which is more pixels than any
#: vision service resolves; capping the long edge keeps the request small
#: without costing legibility.
_AI_MAX_LONG_EDGE = 2000
_AI_TIMEOUT_SECONDS = 300.0
_AI_ATTEMPTS_PER_PAGE = 3
_RETRY_DELAY_SECONDS = 8.0


# --------------------------------------------------------------------------
# The page reader
# --------------------------------------------------------------------------


def read_page_with_ai(
    image_path: Path, work_dir: Path, language: str = "auto"
) -> tuple[str, str]:
    """Read one book page with the AI vision service; (text, provider).

    A transient failure is retried with a growing pause. Book pages are
    printed rather than handwritten, so the cheaper reading tier is enough
    and the close-up crop check is unnecessary.
    """
    last_error: VLMError | None = None
    for attempt in range(1, _AI_ATTEMPTS_PER_PAGE + 1):
        try:
            result = process_manuscript_vlm(
                image_path,
                page_id=image_path.stem,
                high_accuracy=False,
                max_long_edge=_AI_MAX_LONG_EDGE,
                timeout_seconds=_AI_TIMEOUT_SECONDS,
                verify_crops=False,
                language_hint=language,
            )
            return layout_to_plain_text(result.document), result.provider
        except VLMError as exc:
            last_error = exc
            if getattr(exc, "batch_fatal", False) or attempt == (
                _AI_ATTEMPTS_PER_PAGE
            ):
                raise
            time.sleep(_RETRY_DELAY_SECONDS * attempt)
    raise last_error  # pragma: no cover - the loop always raises or returns


#: Kept as the name the reading loop and its tests inject around.
default_page_reader = read_page_with_ai


# --------------------------------------------------------------------------
# Uploads on disk + the page manifest
# --------------------------------------------------------------------------


def save_book_uploads(store: ProjectStore, files: list[tuple[str, bytes]]) -> Path:
    """Replace the stored book uploads with the given (name, data) files."""
    uploads_dir = store.reference_uploads_dir
    uploads_dir.mkdir(parents=True, exist_ok=True)
    for stale in uploads_dir.iterdir():
        if stale.is_file():
            stale.unlink()
    for name, data in files:
        # Uploads are combined in filename order, so keep the names as-is
        # (minus any path components a browser might sneak in).
        (uploads_dir / Path(name).name).write_bytes(data)
    return uploads_dir


def list_book_uploads(store: ProjectStore) -> list[Path]:
    uploads_dir = store.reference_uploads_dir
    if not uploads_dir.is_dir():
        return []
    # By what the numbers in the names mean: `page100` after `page5`.
    return natural_sorted(
        (path for path in uploads_dir.iterdir() if path.is_file()),
        key=lambda path: path.name,
    )


def clear_book_files(store: ProjectStore) -> None:
    """Forget the saved book: uploads, rendered pages, and page texts."""
    uploads_dir = store.reference_uploads_dir
    if uploads_dir.is_dir():
        for path in uploads_dir.iterdir():
            if path.is_file():
                path.unlink()
    source_dir = store.reference_source_dir
    if source_dir.is_dir():
        for path in source_dir.glob("page_*"):
            if path.is_file():
                path.unlink()
    _manifest_path(store).unlink(missing_ok=True)


def _uploads_fingerprint(uploads: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in uploads:
        digest.update(path.name.encode("utf-8"))
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _manifest_path(store: ProjectStore) -> Path:
    return store.reference_source_dir / MANIFEST_FILENAME


def load_book_manifest(store: ProjectStore) -> dict[str, Any] | None:
    path = _manifest_path(store)
    if not path.exists():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _page_image_path(store: ProjectStore, page_number: int) -> Path:
    return store.reference_source_dir / f"page_{page_number:03d}.png"


def _page_text_path(store: ProjectStore, page_number: int) -> Path:
    return store.reference_source_dir / f"page_{page_number:03d}.txt"


def prepare_book_pages(
    store: ProjectStore, progress: ProgressCallback | None = None
) -> dict[str, Any]:
    """Render the stored uploads into page images, reusing prior work.

    Returns the manifest describing every upload: text files carry their
    decoded text; scanned files carry a continuous page-number range. When
    the stored uploads are unchanged since the last run, the existing
    rendered pages — and any page text already read — are kept so the run
    resumes where it stopped.
    """

    def report(message: str) -> None:
        if progress is not None:
            progress(message)

    uploads = list_book_uploads(store)
    if not uploads:
        raise ValueError(
            "No book files are saved yet. Upload the book files first."
        )
    fingerprint = _uploads_fingerprint(uploads)
    existing = load_book_manifest(store)
    if existing and existing.get("fingerprint") == fingerprint:
        return existing

    source_dir = store.reference_source_dir
    source_dir.mkdir(parents=True, exist_ok=True)
    for stale in source_dir.glob("page_*"):
        if stale.is_file():
            stale.unlink()
    _manifest_path(store).unlink(missing_ok=True)

    files: list[dict[str, Any]] = []
    next_page = 1
    for path in uploads:
        data = path.read_bytes()
        try:
            text = decode_reference_upload(path.name, data)
            files.append({"name": path.name, "kind": "text", "text": text})
            continue
        except ScannedReferenceError:
            pass
        report(f"Preparing the pages of {path.name}…")
        if path.suffix.lower() == ".pdf" or is_pdf(data):
            rendered = _render_pdf_pages(data, source_dir, start=next_page)
            page_count = len(rendered)
        else:
            from PIL import Image

            image = Image.open(path)
            image.save(_page_image_path(store, next_page))
            page_count = 1
        files.append(
            {
                "name": path.name,
                "kind": "scanned",
                "start_page": next_page,
                "page_count": page_count,
            }
        )
        next_page += page_count

    manifest = {
        "fingerprint": fingerprint,
        "page_count": next_page - 1,
        "files": files,
    }
    _manifest_path(store).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest


# --------------------------------------------------------------------------
# The resumable reading loop
# --------------------------------------------------------------------------


@dataclass
class BookReadOutcome:
    total_pages: int
    read_now: int
    already_read: int
    failures: list[tuple[int, str]]


def read_book(
    store: ProjectStore,
    *,
    language: str = "auto",
    progress: ProgressCallback | None = None,
    page_reader: Callable[[Path, Path, str], tuple[str, str]] | None = None,
) -> BookReadOutcome:
    """Read every book page with AI, saving each page's text as it finishes.

    Pages that already have a saved text are skipped, so an interrupted run
    picks up where it stopped. When every page is done, the combined text is
    written to ``reference.txt`` and the provenance file is updated.
    """

    def report(message: str) -> None:
        if progress is not None:
            progress(message)

    reader = page_reader or default_page_reader
    manifest = prepare_book_pages(store, progress=progress)
    scanned_files = [
        entry for entry in manifest["files"] if entry["kind"] == "scanned"
    ]
    total = manifest["page_count"]
    read_now = 0
    already_read = 0
    failures: list[tuple[int, str]] = []
    providers: dict[int, str] = {}

    for entry in scanned_files:
        for page_number in range(
            entry["start_page"], entry["start_page"] + entry["page_count"]
        ):
            text_path = _page_text_path(store, page_number)
            if text_path.exists():
                already_read += 1
                continue
            report(
                f"Reading page {page_number} of {total} ({entry['name']}) "
                "with the AI vision service…"
            )
            image_path = _page_image_path(store, page_number)
            try:
                text, provider = reader(
                    image_path, store.reference_source_dir, language
                )
            except Exception as exc:
                message = str(exc) or exc.__class__.__name__
                failures.append((page_number, message))
                report(f"Page {page_number} could not be read: {message}")
                continue
            providers[page_number] = provider
            temporary = text_path.with_suffix(".txt.tmp")
            temporary.write_text(text, encoding="utf-8")
            temporary.replace(text_path)
            read_now += 1
            _save_book_provenance(store, manifest, failures, providers)

    _save_book_provenance(store, manifest, failures, providers)
    _save_combined_reference(store, manifest)
    report(
        f"Finished: {already_read + read_now} of {total} pages have text "
        f"({read_now} read in this run)."
    )
    return BookReadOutcome(
        total_pages=total,
        read_now=read_now,
        already_read=already_read,
        failures=failures,
    )


def _save_book_provenance(
    store: ProjectStore,
    manifest: dict[str, Any],
    failures: list[tuple[int, str]],
    providers: dict[int, str],
) -> None:
    prior = store.load_reference_provenance() or {}
    prior_pages = {
        entry.get("page_number"): entry
        for entry in prior.get("pages", [])
        if isinstance(entry, dict)
    }
    pages: list[dict[str, Any]] = []
    for entry in manifest["files"]:
        if entry["kind"] != "scanned":
            continue
        for page_number in range(
            entry["start_page"], entry["start_page"] + entry["page_count"]
        ):
            if not _page_text_path(store, page_number).exists():
                continue
            prior_entry = prior_pages.get(page_number, {})
            provider = providers.get(page_number) or prior_entry.get(
                "provider"
            )
            if not isinstance(provider, str) or not provider:
                # Only reachable for pages read before this manifest field
                # existed, which was the Apple Vision era.
                provider = APPLE_VISION_PROVIDER
            pages.append(
                {
                    "page_number": page_number,
                    "provider": provider,
                    "warning": prior_entry.get("warning"),
                    "source_name": entry["name"],
                }
            )
    store.save_reference_provenance(
        {
            "source_name": " + ".join(
                entry["name"]
                for entry in manifest["files"]
                if entry["kind"] == "scanned"
            ),
            "page_count": manifest["page_count"],
            "pages": pages,
            "failures": [
                {"page_number": number, "message": message}
                for number, message in failures
            ],
        }
    )


def _save_combined_reference(
    store: ProjectStore, manifest: dict[str, Any]
) -> None:
    pieces: list[str] = []
    for entry in manifest["files"]:
        if entry["kind"] == "text":
            pieces.append(entry["text"].strip())
            continue
        for page_number in range(
            entry["start_page"], entry["start_page"] + entry["page_count"]
        ):
            text_path = _page_text_path(store, page_number)
            if text_path.exists():
                pieces.append(
                    text_path.read_text(encoding="utf-8").strip()
                )
    store.save_reference(
        "\n\n".join(piece for piece in pieces if piece).strip()
    )


def book_read_progress(store: ProjectStore) -> dict[str, int] | None:
    """How many pages have saved text, straight from the files on disk."""
    manifest = load_book_manifest(store)
    if manifest is None:
        return None
    done = 0
    for entry in manifest["files"]:
        if entry["kind"] != "scanned":
            continue
        for page_number in range(
            entry["start_page"], entry["start_page"] + entry["page_count"]
        ):
            if _page_text_path(store, page_number).exists():
                done += 1
    return {"total": manifest["page_count"], "done": done}


# --------------------------------------------------------------------------
# The detached background job (same shape as background_reading)
# --------------------------------------------------------------------------


def _state_path(project_root: Path) -> Path:
    return Path(project_root) / STATE_FILENAME


def _log_path(project_root: Path) -> Path:
    return Path(project_root) / LOG_FILENAME


def _pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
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


def start_book_read(
    project_root: Path, *, batch_id: str, language: str = "auto"
) -> dict[str, Any]:
    """Start the detached AI book reading for one batch."""
    existing = book_read_status(project_root)
    if existing is not None and existing["running"]:
        raise RuntimeError(
            "A book reading run is already active for this project."
        )
    project_root = Path(project_root)
    command = [
        sys.executable,
        str(READER_SCRIPT),
        "--project",
        str(project_root),
        "--batch",
        batch_id,
        "--language",
        language,
    ]
    log_path = _log_path(project_root)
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
    }
    _state_path(project_root).write_text(
        json.dumps(state, indent=2), encoding="utf-8"
    )
    return state


def book_read_status(project_root: Path) -> dict[str, Any] | None:
    state_path = _state_path(project_root)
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


def stop_book_read(project_root: Path) -> bool:
    """Stop a running book read; every finished page stays saved."""
    status = book_read_status(project_root)
    if status is None or not status["running"]:
        return False
    pid = int(status["pid"])
    try:
        os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            return False
    return True


def dismiss_book_read(project_root: Path) -> None:
    status = book_read_status(project_root)
    if status is not None and status["running"]:
        raise RuntimeError("The book reading run is still active.")
    _state_path(project_root).unlink(missing_ok=True)
