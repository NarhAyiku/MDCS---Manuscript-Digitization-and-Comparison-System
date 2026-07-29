from __future__ import annotations

import csv
import hashlib
import html
import importlib.util
import io
import json
import math
import os
import re
import shutil
import subprocess
import unicodedata
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence
from xml.etree import ElementTree

from .evaluation import (
    GroundTruthPage,
    PageSystemEvaluation,
    build_report,
    document_reading,
    evaluate_reading,
    format_report_markdown,
    local_reading,
)
from .layout import (
    LayoutDocument,
    document_fingerprint,
    layout_from_plain_text,
    layout_to_plain_text,
)
from .review import text_fingerprint


MANIFEST_VERSION = 1
DEFAULT_BATCH_ID = "batch-0001"
BATCH_ID_PATTERN = re.compile(r"^batch-(\d{4,})$")
MAX_IMAGE_BYTES = 50 * 1024 * 1024
MAX_IMAGE_PIXELS = 120_000_000
SUPPORTED_IMAGE_FORMATS = {
    "JPEG": ".jpg",
    "PNG": ".png",
    "TIFF": ".tiff",
    "BMP": ".bmp",
    "WEBP": ".webp",
}
WORD_PATTERN = re.compile(r"\w+(?:['’\-]\w+)*|[^\w\s]", re.UNICODE)


class ProjectDataError(RuntimeError):
    """Raised when persisted project data is invalid or cannot be used."""


@dataclass(frozen=True)
class OCRResult:
    text: str
    confidence: float | None
    word_count: int
    low_confidence_words: list[dict[str, Any]]
    word_boxes: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class CaptureQualityAssessment:
    """A text-free summary of probable page-edge clipping."""

    status: str
    analyzed_word_count: int
    edge_contact_counts: dict[str, int]
    probable_clipped_edges: tuple[str, ...]
    warnings: tuple[str, ...]
    edge_tolerance_pixels: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-safe summary without any recognized manuscript text."""
        return {
            "status": self.status,
            "analyzed_word_count": self.analyzed_word_count,
            "edge_contact_counts": dict(self.edge_contact_counts),
            "probable_clipped_edges": list(self.probable_clipped_edges),
            "warning_count": len(self.warnings),
            "warnings": list(self.warnings),
            "edge_tolerance_pixels": dict(self.edge_tolerance_pixels),
        }


def assess_capture_quality(
    word_boxes: Sequence[dict[str, Any]],
    *,
    image_width: int,
    image_height: int,
) -> CaptureQualityAssessment:
    """Conservatively flag text boxes that repeatedly meet one image edge.

    One box at an edge is not enough evidence: it may be a page number or a
    normal isolated mark. Repeated boxes must also occupy distinct positions
    along that edge so duplicate detections do not produce a warning.
    """
    if image_width <= 0 or image_height <= 0:
        raise ValueError("Image dimensions must be positive.")

    horizontal_tolerance = min(12, max(2, round(image_width * 0.003)))
    vertical_tolerance = min(12, max(2, round(image_height * 0.003)))
    edge_positions: dict[str, list[tuple[float, float]]] = {
        "left": [],
        "right": [],
        "top": [],
        "bottom": [],
    }
    seen_boxes: set[tuple[int, int, int, int]] = set()
    analyzed_word_count = 0

    for box in word_boxes:
        try:
            left = float(box["left"])
            top = float(box["top"])
            width = float(box["width"])
            height = float(box["height"])
        except (KeyError, TypeError, ValueError):
            continue
        if (
            not all(math.isfinite(value) for value in (left, top, width, height))
            or width <= 0
            or height <= 0
        ):
            continue

        right = left + width
        bottom = top + height
        if right <= 0 or bottom <= 0 or left >= image_width or top >= image_height:
            continue

        signature = (
            round(left),
            round(top),
            round(width),
            round(height),
        )
        if signature in seen_boxes:
            continue
        seen_boxes.add(signature)
        analyzed_word_count += 1

        if left <= horizontal_tolerance:
            edge_positions["left"].append((top + height / 2, height))
        if right >= image_width - horizontal_tolerance:
            edge_positions["right"].append((top + height / 2, height))
        if top <= vertical_tolerance:
            edge_positions["top"].append((left + width / 2, width))
        if bottom >= image_height - vertical_tolerance:
            edge_positions["bottom"].append((left + width / 2, width))

    edge_contact_counts = {
        edge: len(positions) for edge, positions in edge_positions.items()
    }

    def has_independent_contacts(positions: Sequence[tuple[float, float]]) -> bool:
        if len(positions) < 2:
            return False
        for index, (first_center, first_size) in enumerate(positions):
            for second_center, second_size in positions[index + 1 :]:
                minimum_separation = max(2.0, min(first_size, second_size) * 0.5)
                if abs(first_center - second_center) >= minimum_separation:
                    return True
        return False

    probable_edges = tuple(
        edge
        for edge in ("left", "right", "top", "bottom")
        if has_independent_contacts(edge_positions[edge])
    )
    warnings = tuple(
        (
            f"Text may be cut off at the {edge} edge. "
            "Retake this page with the whole sheet and a small border visible."
        )
        for edge in probable_edges
    )
    status = (
        "not_assessed"
        if analyzed_word_count == 0
        else ("warning" if probable_edges else "clear")
    )
    return CaptureQualityAssessment(
        status=status,
        analyzed_word_count=analyzed_word_count,
        edge_contact_counts=edge_contact_counts,
        probable_clipped_edges=probable_edges,
        warnings=warnings,
        edge_tolerance_pixels={
            "horizontal": horizontal_tolerance,
            "vertical": vertical_tolerance,
        },
    )


@dataclass(frozen=True)
class ComparisonResult:
    html: str
    similarity: float
    reference_words: int
    manuscript_words: int
    matching_words: int
    reference_only_words: int
    manuscript_only_words: int

    def stats(self) -> dict[str, Any]:
        values = asdict(self)
        values.pop("html")
        return values


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_display_name(name: str) -> str:
    """Return a basename safe to display and persist as metadata."""
    basename = Path(name.replace("\\", "/")).name
    normalized = unicodedata.normalize("NFKC", basename).strip()
    normalized = re.sub(r"[\x00-\x1f\x7f]", "", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    normalized = normalized.strip()
    return normalized[:180] or "untitled-image"


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


def _validate_image(data: bytes) -> tuple[str, int, int]:
    if not data:
        raise ValueError("The file is empty.")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("The image is larger than the 50 MB MVP limit.")

    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - caught by the UI preflight
        raise RuntimeError("Pillow is required to validate images.") from exc

    try:
        with Image.open(io.BytesIO(data)) as image:
            image_format = (image.format or "").upper()
            width, height = image.size
            frames = int(getattr(image, "n_frames", 1))
            image.verify()
    except Exception as exc:
        raise ValueError("The file is not a readable image.") from exc

    if image_format not in SUPPORTED_IMAGE_FORMATS:
        raise ValueError(f"Unsupported image format: {image_format or 'unknown'}.")
    if frames != 1:
        raise ValueError("Multi-page image files are not supported in this MVP.")
    if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
        raise ValueError("The image dimensions are invalid or exceed 120 megapixels.")
    return image_format, width, height


class ProjectStore:
    """Persistent project storage with isolated, ordered page batches."""

    def __init__(self, root: Path | str = "manuscript_project") -> None:
        self.root = Path(root)
        self.raw_dir = self.root / "images" / "raw"
        self.processed_dir = self.root / "images" / "processed"
        self.cleaned_images_dir = self.root / "images" / "cleaned"
        self.ocr_dir = self.root / "text" / "ocr"
        self.corrected_dir = self.root / "text" / "corrected"
        self.history_dir = self.root / "text" / "history"
        self.layout_extracted_dir = self.root / "layout" / "extracted"
        self.layout_corrected_dir = self.root / "layout" / "corrected"
        self.layout_history_dir = self.root / "layout" / "history"
        self.exports_dir = self.root / "exports"
        self.evaluation_dir = self.root / "evaluation"
        self.ground_truth_dir = self.evaluation_dir / "ground_truth"
        self.manifest_path = self.root / "project.json"

        for directory in (
            self.raw_dir,
            self.processed_dir,
            self.cleaned_images_dir,
            self.ocr_dir,
            self.corrected_dir,
            self.history_dir,
            self.layout_extracted_dir,
            self.layout_corrected_dir,
            self.layout_history_dir,
            self.exports_dir,
            self.evaluation_dir,
            self.ground_truth_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    def _empty_manifest(self) -> dict[str, Any]:
        now = utc_now()
        return {
            "schema_version": MANIFEST_VERSION,
            "title": "Manuscript Digitization Project",
            "created_at": now,
            "updated_at": now,
            "active_batch_id": DEFAULT_BATCH_ID,
            "batches": [
                {
                    "id": DEFAULT_BATCH_ID,
                    "name": "Batch 1",
                    "created_at": now,
                }
            ],
            "pages": [],
        }

    def _normalize_manifest(self, manifest: dict[str, Any]) -> dict[str, Any]:
        """Add the batch boundary to legacy manifests and validate its IDs."""
        if not isinstance(manifest.get("pages"), list):
            raise ProjectDataError("The project manifest has an invalid page list.")

        batches = manifest.get("batches")
        if batches is None:
            batches = [
                {
                    "id": DEFAULT_BATCH_ID,
                    "name": "Batch 1",
                    "created_at": manifest.get("created_at", utc_now()),
                }
            ]
            manifest["batches"] = batches
        if not isinstance(batches, list) or not batches:
            raise ProjectDataError("The project manifest has an invalid batch list.")

        batch_ids: set[str] = set()
        for position, batch in enumerate(batches, start=1):
            if not isinstance(batch, dict):
                raise ProjectDataError(
                    "The project manifest has an invalid batch record."
                )
            batch_id = batch.get("id")
            if (
                not isinstance(batch_id, str)
                or BATCH_ID_PATTERN.fullmatch(batch_id) is None
                or batch_id in batch_ids
            ):
                raise ProjectDataError(
                    "The project manifest has an invalid or duplicate batch ID."
                )
            batch_ids.add(batch_id)
            name = batch.get("name")
            if not isinstance(name, str) or not name.strip():
                batch["name"] = f"Batch {position}"
            else:
                batch["name"] = safe_display_name(name)[:80]
            if not isinstance(batch.get("created_at"), str):
                batch["created_at"] = manifest.get("created_at", utc_now())

        legacy_batch_id = (
            DEFAULT_BATCH_ID
            if DEFAULT_BATCH_ID in batch_ids
            else batches[0]["id"]
        )
        active_batch_id = manifest.get("active_batch_id", legacy_batch_id)
        if active_batch_id not in batch_ids:
            raise ProjectDataError(
                "The project manifest selects an unknown active batch."
            )
        manifest["active_batch_id"] = active_batch_id

        for page in manifest["pages"]:
            if not isinstance(page, dict):
                raise ProjectDataError(
                    "The project manifest has an invalid page record."
                )
            page_batch_id = page.get("batch_id", legacy_batch_id)
            if page_batch_id not in batch_ids:
                raise ProjectDataError(
                    "A project page belongs to an unknown batch."
                )
            page["batch_id"] = page_batch_id
            archived_at = page.get("archived_at")
            if archived_at is not None and not isinstance(archived_at, str):
                raise ProjectDataError(
                    "A project page has an invalid removed-page state."
                )
        return manifest

    def load_manifest(self) -> dict[str, Any]:
        if not self.manifest_path.exists():
            return self._empty_manifest()
        try:
            manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProjectDataError(
                f"Cannot read the project manifest at {self.manifest_path}."
            ) from exc
        if manifest.get("schema_version") != MANIFEST_VERSION:
            raise ProjectDataError("This project uses an unsupported manifest version.")
        return self._normalize_manifest(manifest)

    def _save_manifest(self, manifest: dict[str, Any]) -> None:
        manifest = self._normalize_manifest(manifest)
        manifest["updated_at"] = utc_now()
        _atomic_write_text(
            self.manifest_path,
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        )

    def batches(self) -> list[dict[str, Any]]:
        return list(self.load_manifest()["batches"])

    def active_batch_id(self) -> str:
        return str(self.load_manifest()["active_batch_id"])

    def active_batch(self) -> dict[str, Any]:
        active_batch_id = self.active_batch_id()
        return next(
            batch
            for batch in self.batches()
            if batch["id"] == active_batch_id
        )

    def create_batch(self, name: str | None = None) -> dict[str, Any]:
        manifest = self.load_manifest()
        batch_numbers = [
            int(match.group(1))
            for batch in manifest["batches"]
            if (match := BATCH_ID_PATTERN.fullmatch(str(batch.get("id", ""))))
        ]
        next_number = max(batch_numbers, default=0) + 1
        batch_id = f"batch-{next_number:04d}"
        clean_name = safe_display_name(name or f"Batch {next_number}")[:80]
        batch = {
            "id": batch_id,
            "name": clean_name,
            "created_at": utc_now(),
        }
        manifest["batches"].append(batch)
        manifest["active_batch_id"] = batch_id
        self._save_manifest(manifest)
        return batch

    def select_batch(self, batch_id: str) -> dict[str, Any]:
        manifest = self.load_manifest()
        selected = next(
            (
                batch
                for batch in manifest["batches"]
                if batch["id"] == batch_id
            ),
            None,
        )
        if selected is None:
            raise KeyError(f"Unknown batch: {batch_id}")
        if manifest["active_batch_id"] != batch_id:
            manifest["active_batch_id"] = batch_id
            self._save_manifest(manifest)
        return selected

    def all_pages(
        self,
        *,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        pages = self.load_manifest()["pages"]
        if not include_archived:
            pages = [page for page in pages if not page.get("archived_at")]
        return sorted(
            pages,
            key=lambda page: (
                str(page["batch_id"]),
                int(page["order"]),
                page["id"],
            ),
        )

    def pages(self, batch_id: str | None = None) -> list[dict[str, Any]]:
        selected_batch_id = batch_id or self.active_batch_id()
        pages = [
            page
            for page in self.all_pages()
            if page["batch_id"] == selected_batch_id
        ]
        return sorted(pages, key=lambda page: (int(page["order"]), page["id"]))

    def archived_pages(
        self,
        batch_id: str | None = None,
    ) -> list[dict[str, Any]]:
        selected_batch_id = batch_id or self.active_batch_id()
        pages = [
            page
            for page in self.all_pages(include_archived=True)
            if (
                page["batch_id"] == selected_batch_id
                and page.get("archived_at")
            )
        ]
        return sorted(pages, key=lambda page: (int(page["order"]), page["id"]))

    def get_page(self, page_id: str) -> dict[str, Any]:
        for page in self.all_pages():
            if page["id"] == page_id:
                return page
        raise KeyError(f"Unknown page: {page_id}")

    def archive_page(self, page_id: str) -> dict[str, Any]:
        """Hide an uploaded page without deleting any saved source or text."""
        manifest = self.load_manifest()
        for page in manifest["pages"]:
            if page["id"] == page_id and not page.get("archived_at"):
                page["archived_at"] = utc_now()
                page["updated_at"] = utc_now()
                self._save_manifest(manifest)
                return page
        raise KeyError(f"Unknown page: {page_id}")

    def restore_page(self, page_id: str) -> dict[str, Any]:
        manifest = self.load_manifest()
        for page in manifest["pages"]:
            if page["id"] == page_id and page.get("archived_at"):
                page.pop("archived_at", None)
                page["updated_at"] = utc_now()
                self._save_manifest(manifest)
                return page
        raise KeyError(f"Unknown removed page: {page_id}")

    def _update_page(self, page_id: str, **updates: Any) -> dict[str, Any]:
        manifest = self.load_manifest()
        for page in manifest["pages"]:
            if page["id"] == page_id:
                page.update(updates)
                page["updated_at"] = utc_now()
                self._save_manifest(manifest)
                return page
        raise KeyError(f"Unknown page: {page_id}")

    def add_uploads(
        self, uploads: Iterable[tuple[str, bytes]]
    ) -> dict[str, list[Any]]:
        manifest = self.load_manifest()
        active_batch_id = str(manifest["active_batch_id"])
        known_hashes = {
            page["sha256"]
            for page in manifest["pages"]
            if page["batch_id"] == active_batch_id
        }
        next_order = max(
            (
                int(page["order"])
                for page in manifest["pages"]
                if page["batch_id"] == active_batch_id
            ),
            default=0,
        ) + 1
        result: dict[str, list[Any]] = {"added": [], "skipped": [], "errors": []}

        for original_name, data in uploads:
            display_name = safe_display_name(original_name)
            digest = hashlib.sha256(data).hexdigest()
            if digest in known_hashes:
                result["skipped"].append(display_name)
                continue
            try:
                image_format, width, height = _validate_image(data)
                extension = SUPPORTED_IMAGE_FORMATS[image_format]
                if active_batch_id == DEFAULT_BATCH_ID:
                    page_id = f"page-{next_order:04d}-{digest[:8]}"
                else:
                    batch_number = int(
                        BATCH_ID_PATTERN.fullmatch(active_batch_id).group(1)
                    )
                    page_id = (
                        f"page-b{batch_number:04d}-"
                        f"{next_order:04d}-{digest[:8]}"
                    )
                image_file = f"{page_id}{extension}"
                _atomic_write_bytes(self.raw_dir / image_file, data)
                now = utc_now()
                page = {
                    "id": page_id,
                    "batch_id": active_batch_id,
                    "order": next_order,
                    "original_name": display_name,
                    "image_file": image_file,
                    "sha256": digest,
                    "width": width,
                    "height": height,
                    "status": "uploaded",
                    "ocr_confidence": None,
                    "word_count": 0,
                    "low_confidence_count": 0,
                    "capture_quality_status": "not_assessed",
                    "capture_warning_count": 0,
                    "probable_clipped_edges": [],
                    "reviewed": False,
                    "source_checked": False,
                    "source_checked_fingerprint": None,
                    "correction_stale": False,
                    "last_error": None,
                    "created_at": now,
                    "updated_at": now,
                }
                manifest["pages"].append(page)
                known_hashes.add(digest)
                result["added"].append(page)
                next_order += 1
            except Exception as exc:
                result["errors"].append(
                    {"name": display_name, "error": str(exc)}
                )

        if result["added"]:
            self._save_manifest(manifest)
        return result

    def move_page(self, page_id: str, direction: int) -> bool:
        pages = self.pages()
        index = next(
            (position for position, page in enumerate(pages) if page["id"] == page_id),
            None,
        )
        if index is None:
            raise KeyError(f"Unknown page: {page_id}")
        target = index + direction
        if target < 0 or target >= len(pages):
            return False
        pages[index]["order"], pages[target]["order"] = (
            pages[target]["order"],
            pages[index]["order"],
        )
        manifest = self.load_manifest()
        by_id = {page["id"]: page for page in pages}
        for page in manifest["pages"]:
            if page["id"] in by_id:
                page["order"] = by_id[page["id"]]["order"]
        self._save_manifest(manifest)
        return True

    def _active_batch_workspace(self) -> Path:
        batch_id = self.active_batch_id()
        if batch_id == DEFAULT_BATCH_ID:
            return self.root
        return self.root / "batches" / batch_id

    @property
    def reference_path(self) -> Path:
        return self._active_batch_workspace() / "reference.txt"

    @property
    def reviewed_manuscript_path(self) -> Path:
        return self._active_batch_workspace() / "reviewed_manuscript.txt"

    @property
    def reviewed_manuscript_meta_path(self) -> Path:
        return self._active_batch_workspace() / "reviewed_manuscript.json"

    @property
    def comparison_path(self) -> Path:
        return self._active_batch_workspace() / "exports" / "comparison.html"

    @property
    def comparison_stats_path(self) -> Path:
        return self._active_batch_workspace() / "exports" / "comparison.json"

    @property
    def comparison_review_path(self) -> Path:
        return (
            self._active_batch_workspace()
            / "exports"
            / "comparison_review.json"
        )

    def raw_path(self, page: dict[str, Any] | str) -> Path:
        record = self.get_page(page) if isinstance(page, str) else page
        return self.raw_dir / record["image_file"]

    def processed_path(self, page_id: str) -> Path:
        return self.processed_dir / f"{page_id}.png"

    def cleaned_image_path(self, page_id: str) -> Path:
        return self.cleaned_images_dir / f"{page_id}.png"

    def ocr_path(self, page_id: str) -> Path:
        return self.ocr_dir / f"{page_id}.txt"

    def corrected_path(self, page_id: str) -> Path:
        return self.corrected_dir / f"{page_id}.txt"

    def ocr_metadata_path(self, page_id: str) -> Path:
        return self.ocr_dir / f"{page_id}.json"

    def layout_extracted_path(self, page_id: str) -> Path:
        return self.layout_extracted_dir / f"{page_id}.json"

    def layout_corrected_path(self, page_id: str) -> Path:
        return self.layout_corrected_dir / f"{page_id}.json"

    def _layout_history_path(self, page_id: str, kind: str) -> Path:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        return self.layout_history_dir / kind / page_id / f"{timestamp}.json"

    def _load_layout_artifact(
        self,
        path: Path,
    ) -> tuple[LayoutDocument, dict[str, Any]] | None:
        if not path.exists():
            return None
        try:
            artifact = json.loads(path.read_text(encoding="utf-8"))
            if (
                isinstance(artifact, dict)
                and artifact.get("artifact_version") == 1
                and isinstance(artifact.get("document"), dict)
            ):
                document_value = artifact["document"]
                metadata = artifact.get("metadata")
                metadata = metadata if isinstance(metadata, dict) else {}
            else:
                # Early development builds stored the document directly.
                document_value = artifact
                metadata = {}
            return LayoutDocument.model_validate(document_value), metadata
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            raise ProjectDataError(
                f"Cannot read the structured page data at {path}."
            ) from exc

    def _save_layout_artifact(
        self,
        path: Path,
        document: LayoutDocument,
        metadata: dict[str, Any] | None,
        *,
        history_kind: str,
    ) -> None:
        try:
            # Pydantic's model_copy(update=...) intentionally skips validation.
            # Revalidate the complete serialized value at the persistence
            # boundary so an invalid in-memory update cannot replace the last
            # readable page artifact.
            validated_document = LayoutDocument.model_validate(
                document.model_dump(mode="json")
            )
            artifact = {
                "artifact_version": 1,
                "saved_at": utc_now(),
                "document": validated_document.model_dump(mode="json"),
                "metadata": dict(metadata or {}),
            }
            serialized = json.dumps(
                artifact,
                ensure_ascii=False,
                indent=2,
            ) + "\n"
        except (TypeError, ValueError) as exc:
            raise ProjectDataError(
                f"Cannot save the structured page data at {path}. "
                "The existing saved version was left unchanged."
            ) from exc

        if path.exists():
            _atomic_write_bytes(
                self._layout_history_path(
                    validated_document.page_id,
                    history_kind,
                ),
                path.read_bytes(),
            )
        _atomic_write_text(path, serialized)

    def load_layout_extraction(self, page_id: str) -> LayoutDocument | None:
        loaded = self._load_layout_artifact(self.layout_extracted_path(page_id))
        return loaded[0] if loaded else None

    def first_layout_extraction(self, page_id: str) -> LayoutDocument:
        history_directory = (
            self.layout_history_dir / "extracted" / page_id
        )
        if history_directory.exists():
            for path in sorted(history_directory.glob("*.json")):
                loaded = self._load_layout_artifact(path)
                if loaded is not None:
                    return loaded[0]
        return self.baseline_layout(page_id)

    def load_layout_correction(self, page_id: str) -> LayoutDocument | None:
        loaded = self._load_layout_artifact(self.layout_corrected_path(page_id))
        return loaded[0] if loaded else None

    def layout_extraction_metadata(self, page_id: str) -> dict[str, Any]:
        loaded = self._load_layout_artifact(self.layout_extracted_path(page_id))
        return loaded[1] if loaded else {}

    def save_layout_extraction(
        self,
        document: LayoutDocument,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        page = self.get_page(document.page_id)
        if document.source_sha256 != page["sha256"]:
            raise ValueError("The structured text does not match this page image.")
        self._save_layout_artifact(
            self.layout_extracted_path(document.page_id),
            document,
            metadata,
            history_kind="extracted",
        )
        correction = self.load_layout_correction(document.page_id)
        has_plain_correction = self.corrected_path(document.page_id).exists()
        correction_source = (
            correction.source_extraction_id if correction is not None else None
        )
        stale = bool(
            has_plain_correction
            and (
                correction is None
                or correction_source != document.extraction_id
            )
        )
        self._update_page(
            document.page_id,
            correction_stale=stale,
            source_checked=False,
            source_checked_fingerprint=None,
            last_error=None,
        )

    def save_layout_correction(
        self,
        document: LayoutDocument,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        page = self.get_page(document.page_id)
        if document.source_sha256 != page["sha256"]:
            raise ValueError("The structured correction does not match this page.")
        self._save_layout_artifact(
            self.layout_corrected_path(document.page_id),
            document,
            metadata,
            history_kind="corrected",
        )
        self.save_correction(
            document.page_id,
            layout_to_plain_text(document),
        )
        extracted = self.load_layout_extraction(document.page_id)
        stale = bool(
            extracted is not None
            and document.source_extraction_id != extracted.extraction_id
        )
        if stale:
            self._update_page(document.page_id, correction_stale=True)

    def baseline_layout(self, page_id: str) -> LayoutDocument:
        page = self.get_page(page_id)
        extracted = self.load_layout_extraction(page_id)
        if extracted is not None:
            return extracted
        has_local_reading = self.ocr_path(page_id).exists()
        return layout_from_plain_text(
            page_id=page_id,
            source_sha256=page["sha256"],
            text=self.ocr_text(page_id),
            warning=(
                "Structured page reconstruction is not available yet; "
                "the local text reading is shown."
                if has_local_reading
                else None
            ),
        )

    def effective_layout(self, page_id: str) -> LayoutDocument:
        correction = self.load_layout_correction(page_id)
        if correction is not None:
            return correction
        page = self.get_page(page_id)
        corrected_text = self.corrected_text(page_id)
        if corrected_text is not None:
            baseline = self.load_layout_extraction(page_id)
            legacy = layout_from_plain_text(
                page_id=page_id,
                source_sha256=page["sha256"],
                text=corrected_text,
                provider="human_review",
                model="legacy_plain_text",
                warning=(
                    "This saved correction predates the structured editor. "
                    "It will be upgraded when saved again."
                ),
            )
            return legacy.model_copy(
                update={
                    "source_extraction_id": (
                        baseline.extraction_id if baseline else None
                    )
                }
            )
        return self.baseline_layout(page_id)

    def layout_status(self, page_id: str) -> dict[str, Any]:
        extracted = self.load_layout_extraction(page_id)
        corrected = self.load_layout_correction(page_id)
        plain_corrected = self.corrected_path(page_id).exists()
        has_local_reading = self.ocr_path(page_id).exists()
        has_reading = bool(
            extracted is not None
            or corrected is not None
            or plain_corrected
            or has_local_reading
        )
        provider = (
            extracted.provider
            if extracted is not None
            else ("local_tesseract" if has_reading else None)
        )
        stale = bool(
            plain_corrected
            and extracted is not None
            and (
                corrected is None
                or corrected.source_extraction_id != extracted.extraction_id
            )
        )
        return {
            "extracted": extracted is not None,
            "corrected": corrected is not None or plain_corrected,
            "structured_correction": corrected is not None,
            "stale": stale,
            "has_reading": has_reading,
            "provider": provider,
            "model": (
                extracted.model
                if extracted is not None
                else ("tesseract" if has_reading else None)
            ),
        }

    def save_ocr(
        self,
        page_id: str,
        result: OCRResult,
        settings: dict[str, Any],
    ) -> None:
        _atomic_write_text(self.ocr_path(page_id), result.text)
        try:
            processed_width = int(settings["width"])
            processed_height = int(settings["height"])
        except (KeyError, TypeError, ValueError):
            capture_assessment = CaptureQualityAssessment(
                status="not_assessed",
                analyzed_word_count=0,
                edge_contact_counts={
                    "left": 0,
                    "right": 0,
                    "top": 0,
                    "bottom": 0,
                },
                probable_clipped_edges=(),
                warnings=(),
                edge_tolerance_pixels={"horizontal": 0, "vertical": 0},
            )
        else:
            capture_assessment = assess_capture_quality(
                result.word_boxes,
                image_width=processed_width,
                image_height=processed_height,
            )
        metadata = {
            "page_id": page_id,
            "processed_at": utc_now(),
            "confidence": result.confidence,
            "word_count": result.word_count,
            "low_confidence_words": result.low_confidence_words,
            "capture_quality": capture_assessment.to_dict(),
            "settings": settings,
        }
        _atomic_write_text(
            self.ocr_metadata_path(page_id),
            json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        )
        has_correction = self.corrected_path(page_id).exists()
        self._update_page(
            page_id,
            status="reviewed" if has_correction else "ocr_complete",
            ocr_confidence=result.confidence,
            word_count=result.word_count,
            low_confidence_count=len(result.low_confidence_words),
            capture_quality_status=capture_assessment.status,
            capture_warning_count=len(capture_assessment.warnings),
            probable_clipped_edges=list(
                capture_assessment.probable_clipped_edges
            ),
            source_checked=False,
            source_checked_fingerprint=None,
            correction_stale=has_correction,
            last_error=None,
        )

    def record_ocr_failure(self, page_id: str, error: str) -> None:
        self._update_page(
            page_id,
            status="failed",
            last_error=error[:500],
        )

    def ocr_text(self, page_id: str) -> str:
        path = self.ocr_path(page_id)
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def corrected_text(self, page_id: str) -> str | None:
        path = self.corrected_path(page_id)
        return path.read_text(encoding="utf-8") if path.exists() else None

    def effective_text(self, page_id: str) -> str:
        corrected = self.corrected_text(page_id)
        if corrected is not None:
            return corrected
        extracted = self.load_layout_extraction(page_id)
        if extracted is not None:
            structured_text = layout_to_plain_text(extracted)
            if structured_text.strip():
                return structured_text
        return self.ocr_text(page_id)

    def save_correction(self, page_id: str, text: str) -> None:
        current_path = self.corrected_path(page_id)
        if current_path.exists():
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            history_path = self.history_dir / page_id / f"{timestamp}.txt"
            _atomic_write_bytes(history_path, current_path.read_bytes())
        _atomic_write_text(current_path, text)
        self._update_page(
            page_id,
            status="reviewed",
            reviewed=True,
            source_checked=False,
            source_checked_fingerprint=None,
            correction_stale=False,
            last_error=None,
        )

    def _source_check_fingerprint(self, page_id: str) -> str:
        page = self.get_page(page_id)
        document = self.effective_layout(page_id)
        return text_fingerprint(
            page["sha256"],
            document_fingerprint(document),
            layout_to_plain_text(document),
        )

    def is_page_source_checked(self, page_id: str) -> bool:
        """Return true only while the certified page content is unchanged."""
        page = self.get_page(page_id)
        saved = page.get("source_checked_fingerprint")
        return bool(
            page.get("source_checked")
            and isinstance(saved, str)
            and saved
            and saved == self._source_check_fingerprint(page_id)
        )

    def mark_page_source_checked(self, page_id: str) -> None:
        """Record a reviewer's explicit character-by-character source check."""
        document = self.effective_layout(page_id)
        if not layout_to_plain_text(document).strip():
            raise ValueError("This page has no text to check.")
        fingerprint = self._source_check_fingerprint(page_id)
        self._update_page(
            page_id,
            status="reviewed",
            reviewed=True,
            source_checked=True,
            source_checked_fingerprint=fingerprint,
            correction_stale=False,
            last_error=None,
        )

    def compile_manuscript(
        self, include_page_markers: bool = False
    ) -> tuple[str, list[str]]:
        sections: list[str] = []
        missing: list[str] = []
        for page in self.pages():
            text = self.effective_text(page["id"])
            if not text.strip():
                missing.append(page["id"])
                continue
            if include_page_markers:
                heading = f"--- Page {page['order']}: {page['original_name']} ---"
                sections.append(f"{heading}\n{text.strip()}")
            else:
                sections.append(text.strip())
        return "\n\n\f\n\n".join(sections), missing

    def save_reference(self, text: str) -> None:
        _atomic_write_text(self.reference_path, text)

    def load_reference(self) -> str:
        if not self.reference_path.exists():
            return ""
        return self.reference_path.read_text(encoding="utf-8")

    def save_reviewed_manuscript(
        self,
        text: str,
        manuscript_source: str,
        reference_source: str,
        decisions: dict[str, str],
    ) -> None:
        _atomic_write_text(self.reviewed_manuscript_path, text)
        counts = {
            "reference": sum(value == "reference" for value in decisions.values()),
            "manuscript": sum(value == "manuscript" for value in decisions.values()),
        }
        decision_fingerprint = text_fingerprint(
            json.dumps(decisions, ensure_ascii=False, sort_keys=True)
        )
        metadata = {
            "schema_version": 1,
            "saved_at": utc_now(),
            "manuscript_fingerprint": text_fingerprint(manuscript_source),
            "reference_fingerprint": text_fingerprint(reference_source),
            "result_fingerprint": text_fingerprint(text),
            "decision_fingerprint": decision_fingerprint,
            "decision_counts": counts,
        }
        _atomic_write_text(
            self.reviewed_manuscript_meta_path,
            json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        )

    def load_reviewed_manuscript(self) -> str:
        if not self.reviewed_manuscript_path.exists():
            return ""
        return self.reviewed_manuscript_path.read_text(encoding="utf-8")

    def reviewed_manuscript_status(
        self,
        manuscript_source: str,
        reference_source: str,
    ) -> dict[str, Any]:
        if not self.reviewed_manuscript_path.exists():
            return {"exists": False, "stale": False, "metadata": None}
        try:
            metadata = json.loads(
                self.reviewed_manuscript_meta_path.read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError):
            return {"exists": True, "stale": True, "metadata": None}
        comparison_artifact = self.load_comparison_review()
        current_decision_fingerprint = None
        current_comparison_id = text_fingerprint(
            manuscript_source, reference_source
        )
        if (
            comparison_artifact
            and comparison_artifact.get("comparison_id") == current_comparison_id
        ):
            current_decision_fingerprint = text_fingerprint(
                json.dumps(
                    comparison_artifact.get("decisions", {}),
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
        stale = (
            metadata.get("manuscript_fingerprint")
            != text_fingerprint(manuscript_source)
            or metadata.get("reference_fingerprint")
            != text_fingerprint(reference_source)
            or metadata.get("decision_fingerprint")
            != current_decision_fingerprint
        )
        return {"exists": True, "stale": stale, "metadata": metadata}

    def save_comparison(self, result: ComparisonResult) -> None:
        _atomic_write_text(self.comparison_path, result.html)
        _atomic_write_text(
            self.comparison_stats_path,
            json.dumps(result.stats(), ensure_ascii=False, indent=2) + "\n",
        )

    def load_comparison(self) -> tuple[str, dict[str, Any] | None]:
        if not self.comparison_path.exists():
            return "", None
        report = self.comparison_path.read_text(encoding="utf-8")
        stats = None
        if self.comparison_stats_path.exists():
            try:
                stats = json.loads(
                    self.comparison_stats_path.read_text(encoding="utf-8")
                )
            except json.JSONDecodeError:
                stats = None
        return report, stats

    def load_comparison_review(self) -> dict[str, Any] | None:
        if not self.comparison_review_path.exists():
            return None
        try:
            artifact = json.loads(
                self.comparison_review_path.read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError):
            return None
        if artifact.get("schema_version") != 1:
            return None
        if not isinstance(artifact.get("decisions"), dict):
            return None
        return artifact

    def save_comparison_review(
        self,
        manuscript_source: str,
        reference_source: str,
        decisions: dict[str, str],
    ) -> dict[str, Any]:
        comparison_id = text_fingerprint(manuscript_source, reference_source)
        artifact = {
            "schema_version": 1,
            "comparison_id": comparison_id,
            "updated_at": utc_now(),
            "manuscript_fingerprint": text_fingerprint(manuscript_source),
            "reference_fingerprint": text_fingerprint(reference_source),
            "decisions": {
                key: value
                for key, value in decisions.items()
                if value in {"reference", "manuscript"}
            },
        }
        _atomic_write_text(
            self.comparison_review_path,
            json.dumps(artifact, ensure_ascii=False, indent=2) + "\n",
        )
        return artifact

    def quality_rows(self) -> list[dict[str, Any]]:
        rows = []
        for page in self.pages():
            rows.append(
                {
                    "page": page["order"],
                    "source_filename": page["original_name"],
                    "status": page["status"],
                    "ocr_confidence": page["ocr_confidence"],
                    "word_count": page["word_count"],
                    "low_confidence_words": page["low_confidence_count"],
                    "reviewed": page["reviewed"],
                    "source_checked": self.is_page_source_checked(page["id"]),
                    "correction_stale": page.get("correction_stale", False),
                    "last_error": page.get("last_error"),
                }
            )
        return rows

    # ------------------------------------------------------------------
    # Ground-truth evaluation
    # ------------------------------------------------------------------

    def ground_truth_path(self, page_id: str) -> Path:
        return self.ground_truth_dir / f"{page_id}.json"

    def evaluation_report_path(self, suffix: str = "json") -> Path:
        return self.evaluation_dir / f"report.{suffix}"

    def save_ground_truth(self, truth: GroundTruthPage) -> GroundTruthPage:
        """Persist a human transcription, bound to the current photograph.

        The page must exist and its SHA-256 must match, so a transcription
        can never be silently attached to a different image.
        """

        page = self.get_page(truth.page_id)
        if truth.source_sha256 != page["sha256"]:
            raise ValueError(
                "This transcription was made from a different photograph "
                "than the one stored for this page."
            )
        validated = GroundTruthPage.model_validate(
            truth.model_dump(mode="json")
        )
        _atomic_write_text(
            self.ground_truth_path(truth.page_id),
            json.dumps(
                validated.model_dump(mode="json"),
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
        )
        return validated

    def load_ground_truth(self, page_id: str) -> GroundTruthPage | None:
        path = self.ground_truth_path(page_id)
        if not path.exists():
            return None
        try:
            return GroundTruthPage.model_validate(
                json.loads(path.read_text(encoding="utf-8"))
            )
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            raise ProjectDataError(
                f"Cannot read the ground-truth transcription at {path}."
            ) from exc

    def delete_ground_truth(self, page_id: str) -> bool:
        path = self.ground_truth_path(page_id)
        if not path.exists():
            return False
        path.unlink()
        return True

    def ground_truth_page_ids(self) -> list[str]:
        return sorted(
            path.stem for path in self.ground_truth_dir.glob("*.json")
        )

    def page_readings(self, page_id: str) -> list[Any]:
        """Every scorable machine reading stored for one page.

        Human corrections are deliberately excluded: scoring a reviewer's
        own edits against their own transcription measures nothing.
        """

        readings: list[Any] = []
        if self.ocr_path(page_id).exists():
            text = self.ocr_text(page_id)
            if text.strip():
                readings.append(local_reading(text))
        loaded = self._load_layout_artifact(self.layout_extracted_path(page_id))
        if loaded is not None:
            document, metadata = loaded
            provider = document.provider or "unknown"
            readings.append(
                document_reading(
                    document,
                    system=f"{provider}:{document.model}",
                    metadata=metadata,
                )
            )
        return readings

    def evaluate_pages(self) -> dict[str, list[Any]]:
        """Score every page that has a usable human transcription.

        Reports four disjoint groups so no page can disappear: scored
        evaluations, ground truth that no longer matches its photograph,
        ground truth with nothing to score against, and pages still
        awaiting a human transcription.
        """

        evaluations: list[PageSystemEvaluation] = []
        stale: list[dict[str, Any]] = []
        missing: list[dict[str, Any]] = []
        unread: list[dict[str, Any]] = []

        for page in self.all_pages():
            page_id = page["id"]
            summary = {
                "page_id": page_id,
                "batch_id": page["batch_id"],
                "order": page["order"],
                "source_filename": page["original_name"],
            }
            truth = self.load_ground_truth(page_id)
            if truth is None:
                missing.append(summary)
                continue
            if truth.source_sha256 != page["sha256"]:
                stale.append(
                    {
                        **summary,
                        "transcribed_sha256": truth.source_sha256,
                        "current_sha256": page["sha256"],
                    }
                )
                continue
            readings = self.page_readings(page_id)
            if not readings:
                # Traits travel with the summary so an unread transcription
                # still counts toward evaluation-set representativeness.
                unread.append(
                    {
                        **summary,
                        "capture_decision": truth.capture_decision,
                        "page_traits": list(truth.page_traits),
                    }
                )
                continue
            for reading in readings:
                evaluations.append(evaluate_reading(truth, reading))
        return {
            "evaluations": evaluations,
            "stale": stale,
            "missing": missing,
            "unread": unread,
        }

    def build_evaluation_report(
        self,
        *,
        target_page_count: int = 10,
    ) -> dict[str, Any]:
        groups = self.evaluate_pages()
        return build_report(
            groups["evaluations"],
            stale_pages=groups["stale"],
            unevaluated_pages=groups["missing"],
            unread_pages=groups["unread"],
            target_page_count=target_page_count,
        )

    def save_evaluation_report(
        self,
        report: dict[str, Any] | None = None,
        *,
        target_page_count: int = 10,
    ) -> dict[str, Any]:
        """Write the report as reproducible JSON plus a readable Markdown copy."""

        if report is None:
            report = self.build_evaluation_report(
                target_page_count=target_page_count
            )
        _atomic_write_text(
            self.evaluation_report_path("json"),
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
        )
        _atomic_write_text(
            self.evaluation_report_path("md"),
            format_report_markdown(report),
        )
        return report

    def build_export_package(
        self,
        include_page_markers: bool = True,
        manuscript_text: str | None = None,
    ) -> bytes:
        manuscript = manuscript_text
        if manuscript is None:
            manuscript, _ = self.compile_manuscript(include_page_markers)
        report, _ = self.load_comparison()
        manifest = self.load_manifest()
        quality_buffer = io.StringIO()
        rows = self.quality_rows()
        writer = csv.DictWriter(
            quality_buffer,
            fieldnames=list(rows[0].keys()) if rows else ["page", "status"],
        )
        writer.writeheader()
        writer.writerows(rows)

        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manuscript.txt", manuscript)
            archive.writestr("reference.txt", self.load_reference())
            archive.writestr("quality_report.csv", quality_buffer.getvalue())
            archive.writestr(
                "project.json",
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            )
            if report:
                archive.writestr("comparison.html", report)
            for page in self.pages():
                text = self.effective_text(page["id"])
                if text:
                    archive.writestr(
                        f"pages/{int(page['order']):04d}.txt",
                        text,
                    )
                layout = self.effective_layout(page["id"])
                if layout.blocks:
                    archive.writestr(
                        f"layouts/{int(page['order']):04d}.json",
                        layout.model_dump_json(indent=2),
                    )
        return output.getvalue()


def preprocess_image(
    source: Path,
    destination: Path,
    mode: str = "Enhanced grayscale",
    scale: float = 2.0,
    rotation: int = 0,
    *,
    preview_destination: Path | None = None,
) -> dict[str, int | float | str]:
    try:
        import cv2
        import numpy as np
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise RuntimeError("OpenCV, NumPy, and Pillow are required for processing.") from exc

    valid_modes = {
        "Enhanced grayscale",
        "Adaptive threshold",
        "Otsu threshold",
    }
    if mode not in valid_modes:
        raise ValueError(f"Unknown image improvement mode: {mode}")
    if rotation not in {0, 90, 180, 270}:
        raise ValueError("Rotation must be 0, 90, 180, or 270 degrees.")
    if scale <= 0:
        raise ValueError("Image scale must be greater than zero.")

    with Image.open(source) as image:
        oriented = ImageOps.exif_transpose(image).convert("RGB")
        if rotation:
            oriented = oriented.rotate(-rotation, expand=True, fillcolor="white")
        rgb = np.asarray(oriented)

    preview_scale = 1.0
    if preview_destination is not None:
        preview_height, preview_width = rgb.shape[:2]
        preview_scale = min(
            1.0,
            3500 / max(preview_width, preview_height),
            (12_000_000 / (preview_width * preview_height)) ** 0.5,
        )
        preview_rgb = rgb
        if preview_scale < 0.999:
            preview_rgb = cv2.resize(
                preview_rgb,
                None,
                fx=preview_scale,
                fy=preview_scale,
                interpolation=cv2.INTER_AREA,
            )
        preview_lab = cv2.cvtColor(preview_rgb, cv2.COLOR_RGB2LAB)
        lightness, color_a, color_b = cv2.split(preview_lab)
        preview_long_edge = max(lightness.shape[:2])
        background_sigma = max(21.0, preview_long_edge / 30.0)
        preview_background = cv2.GaussianBlur(
            lightness,
            (0, 0),
            sigmaX=background_sigma,
            sigmaY=background_sigma,
        )
        paper_level = min(
            245.0,
            float(np.percentile(preview_background, 75)) + 18.0,
        )
        normalized_lightness = cv2.divide(
            lightness,
            preview_background,
            scale=paper_level,
        )
        natural_lightness = cv2.addWeighted(
            lightness,
            0.48,
            normalized_lightness,
            0.52,
            0,
        )
        low, high = np.percentile(natural_lightness, (1, 99))
        if high > low:
            natural_lightness = np.clip(
                (natural_lightness.astype(np.float32) - low)
                * (224.0 / (high - low))
                + 18.0,
                18,
                242,
            ).astype(np.uint8)

        kernel_size = int(round(preview_long_edge / 135))
        kernel_size = max(7, min(19, kernel_size | 1))
        black_hat = cv2.morphologyEx(
            natural_lightness,
            cv2.MORPH_BLACKHAT,
            cv2.getStructuringElement(
                cv2.MORPH_ELLIPSE,
                (kernel_size, kernel_size),
            ),
        )
        natural_lightness = cv2.subtract(
            natural_lightness,
            np.rint(black_hat.astype(np.float32) * 0.20).astype(np.uint8),
        )
        natural_lightness = cv2.addWeighted(
            natural_lightness,
            1.20,
            cv2.GaussianBlur(
                natural_lightness,
                (0, 0),
                sigmaX=1.15,
                sigmaY=1.15,
            ),
            -0.20,
            0,
        )

        color_a = np.clip(
            128 + (color_a.astype(np.float32) - 128) * 0.35,
            0,
            255,
        ).astype(np.uint8)
        color_b = np.clip(
            128 + (color_b.astype(np.float32) - 128) * 0.35,
            0,
            255,
        ).astype(np.uint8)
        natural_preview = cv2.cvtColor(
            cv2.merge((natural_lightness, color_a, color_b)),
            cv2.COLOR_LAB2RGB,
        )
        preview_encoded, preview_buffer = cv2.imencode(
            ".png",
            cv2.cvtColor(natural_preview, cv2.COLOR_RGB2BGR),
        )
        if not preview_encoded:
            raise RuntimeError("OpenCV could not encode the cleaned preview.")
        _atomic_write_bytes(preview_destination, preview_buffer.tobytes())

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    source_height, source_width = gray.shape[:2]
    maximum_dimension_scale = 5000 / max(source_width, source_height)
    maximum_pixel_scale = (24_000_000 / (source_width * source_height)) ** 0.5
    effective_scale = min(float(scale), maximum_dimension_scale, maximum_pixel_scale)
    if abs(effective_scale - 1.0) > 0.001:
        gray = cv2.resize(
            gray,
            None,
            fx=effective_scale,
            fy=effective_scale,
            interpolation=(
                cv2.INTER_CUBIC if effective_scale > 1 else cv2.INTER_AREA
            ),
        )

    # Estimate the paper background, then divide it out. This reduces shadows,
    # stains, and uneven lighting without softening small letters or punctuation.
    background = cv2.GaussianBlur(gray, (0, 0), sigmaX=31, sigmaY=31)
    normalized = cv2.divide(gray, background, scale=245)
    clahe = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(12, 12))
    enhanced = clahe.apply(normalized)

    if mode == "Adaptive threshold":
        processed = cv2.adaptiveThreshold(
            enhanced,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            35,
            15,
        )
    elif mode == "Otsu threshold":
        _, processed = cv2.threshold(
            enhanced, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
        )
    else:
        processed = enhanced

    encoded, buffer = cv2.imencode(".png", processed)
    if not encoded:
        raise RuntimeError("OpenCV could not encode the processed image.")
    _atomic_write_bytes(destination, buffer.tobytes())
    height, width = processed.shape[:2]
    return {
        "mode": mode,
        "scale": round(effective_scale, 4),
        "requested_scale": float(scale),
        "rotation": rotation,
        "width": int(width),
        "height": int(height),
        "preview_pipeline": (
            "natural_v1" if preview_destination is not None else "not_created"
        ),
        "preview_scale": round(preview_scale, 4),
    }


def run_tesseract_ocr(
    image_path: Path,
    language: str = "eng",
    page_segmentation_mode: int = 6,
    low_confidence_threshold: float = 70,
    timeout_seconds: int = 120,
) -> OCRResult:
    try:
        import pytesseract
        from pytesseract import Output
    except ImportError as exc:
        raise RuntimeError("pytesseract is not installed.") from exc

    configuration = f"--oem 3 --psm {int(page_segmentation_mode)}"
    data = pytesseract.image_to_data(
        str(image_path),
        lang=language,
        config=configuration,
        output_type=Output.DICT,
        timeout=timeout_seconds,
    )

    lines: list[str] = []
    current_words: list[str] = []
    current_line: tuple[int, int, int, int] | None = None
    confidences: list[float] = []
    low_confidence_words: list[dict[str, Any]] = []
    word_boxes: list[dict[str, Any]] = []

    for index, raw_word in enumerate(data.get("text", [])):
        word = str(raw_word).strip()
        if not word:
            continue
        line_key = (
            int(data["page_num"][index]),
            int(data["block_num"][index]),
            int(data["par_num"][index]),
            int(data["line_num"][index]),
        )
        if current_line is not None and line_key != current_line:
            lines.append(" ".join(current_words))
            current_words = []
        current_line = line_key
        current_words.append(word)
        try:
            confidence = float(data["conf"][index])
        except (TypeError, ValueError):
            confidence = -1
        word_box = {
            "left": int(data["left"][index]),
            "top": int(data["top"][index]),
            "width": int(data["width"][index]),
            "height": int(data["height"][index]),
        }
        word_boxes.append(word_box)
        if confidence >= 0:
            confidences.append(confidence)
            if confidence < low_confidence_threshold:
                low_confidence_words.append(
                    {
                        "text": word,
                        "confidence": round(confidence, 2),
                        **word_box,
                    }
                )
    if current_words:
        lines.append(" ".join(current_words))

    average = (
        round(sum(confidences) / len(confidences), 2) if confidences else None
    )
    return OCRResult(
        text="\n".join(lines).strip(),
        confidence=average,
        word_count=len(confidences),
        low_confidence_words=low_confidence_words,
        word_boxes=word_boxes,
    )


def runtime_diagnostics() -> dict[str, Any]:
    packages = {
        package: importlib.util.find_spec(module) is not None
        for package, module in {
            "Streamlit": "streamlit",
            "Pillow": "PIL",
            "OpenCV": "cv2",
            "NumPy": "numpy",
            "pytesseract": "pytesseract",
        }.items()
    }
    tesseract_path = shutil.which("tesseract")
    return {
        "packages": packages,
        "tesseract": bool(tesseract_path),
        "tesseract_path": tesseract_path,
        "ready": all(packages.values()) and bool(tesseract_path),
    }


def tesseract_languages() -> list[str]:
    executable = shutil.which("tesseract")
    if not executable:
        return []
    try:
        completed = subprocess.run(
            [executable, "--list-langs"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    lines = [line.strip() for line in completed.stdout.splitlines()]
    return [line for line in lines if line and "List of available" not in line]


def _comparison_tokens(
    text: str, ignore_case: bool, ignore_punctuation: bool
) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for token in WORD_PATTERN.findall(unicodedata.normalize("NFC", text)):
        normalized = token.casefold() if ignore_case else token
        if ignore_punctuation and not any(character.isalnum() for character in token):
            continue
        pairs.append((token, normalized))
    return pairs


def _render_tokens(tokens: Sequence[str]) -> str:
    return " ".join(html.escape(token) for token in tokens)


def compare_texts(
    reference: str,
    manuscript: str,
    ignore_case: bool = False,
    ignore_punctuation: bool = False,
) -> ComparisonResult:
    import difflib

    reference_pairs = _comparison_tokens(reference, ignore_case, ignore_punctuation)
    manuscript_pairs = _comparison_tokens(manuscript, ignore_case, ignore_punctuation)
    reference_norm = [pair[1] for pair in reference_pairs]
    manuscript_norm = [pair[1] for pair in manuscript_pairs]
    matcher = difflib.SequenceMatcher(
        None,
        reference_norm,
        manuscript_norm,
        autojunk=max(len(reference_norm), len(manuscript_norm)) > 50_000,
    )

    matching = 0
    reference_only = 0
    manuscript_only = 0
    rows: list[str] = []
    for tag, ref_start, ref_end, man_start, man_end in matcher.get_opcodes():
        reference_slice = [pair[0] for pair in reference_pairs[ref_start:ref_end]]
        manuscript_slice = [pair[0] for pair in manuscript_pairs[man_start:man_end]]
        if tag == "equal":
            matching += ref_end - ref_start
            left_class = right_class = "equal"
        elif tag == "delete":
            reference_only += ref_end - ref_start
            left_class, right_class = "removed", "empty"
        elif tag == "insert":
            manuscript_only += man_end - man_start
            left_class, right_class = "empty", "added"
        else:
            reference_only += ref_end - ref_start
            manuscript_only += man_end - man_start
            left_class, right_class = "removed", "added"
        rows.append(
            "<div class='diff-row'>"
            f"<div class='diff-cell {left_class}'>{_render_tokens(reference_slice)}</div>"
            f"<div class='diff-cell {right_class}'>{_render_tokens(manuscript_slice)}</div>"
            "</div>"
        )

    similarity = round(matcher.ratio() * 100, 2)
    report = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MDCS comparison report</title>
<style>
body {{ color:#17211b; font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; margin:0; }}
.report {{ max-width:1400px; margin:auto; padding:18px; }}
.summary {{ background:#f4f7f5; border:1px solid #dce4df; border-radius:10px; padding:12px 16px; margin-bottom:14px; }}
.legend {{ display:flex; gap:16px; margin:10px 0 16px; color:#47554d; }}
.legend span::before {{ content:""; display:inline-block; width:12px; height:12px; border-radius:3px; margin-right:6px; vertical-align:-1px; }}
.legend .removed-key::before {{ background:#ffe0df; }}
.legend .added-key::before {{ background:#dcf5e5; }}
.diff-header,.diff-row {{ display:grid; grid-template-columns:1fr 1fr; gap:8px; }}
.diff-header {{ position:sticky; top:0; z-index:1; font-weight:700; background:white; border-bottom:2px solid #cdd8d1; }}
.diff-header div,.diff-cell {{ padding:9px 11px; overflow-wrap:anywhere; }}
.diff-row {{ border-bottom:1px solid #edf1ee; }}
.removed {{ background:#fff0ef; color:#7a201d; }}
.added {{ background:#eaf8ef; color:#155d35; }}
.empty {{ background:#f8f9f8; }}
.equal {{ color:#334139; }}
</style>
</head>
<body><main class="report">
<h1>Manuscript comparison report</h1>
<div class="summary"><strong>{similarity:.2f}% token similarity</strong> ·
{len(reference_pairs)} reference tokens · {len(manuscript_pairs)} manuscript tokens</div>
<div class="legend"><span class="removed-key">Reference only / replaced</span>
<span class="added-key">Manuscript only / replacement</span></div>
<div class="diff-header"><div>Published reference</div><div>Digitized manuscript</div></div>
{''.join(rows)}
</main></body></html>"""
    return ComparisonResult(
        html=report,
        similarity=similarity,
        reference_words=len(reference_pairs),
        manuscript_words=len(manuscript_pairs),
        matching_words=matching,
        reference_only_words=reference_only,
        manuscript_only_words=manuscript_only,
    )


def decode_reference_upload(filename: str, data: bytes) -> str:
    """Decode a UTF text file or extract paragraphs from a Word document."""
    looks_like_zip = data.startswith(b"PK\x03\x04")
    if Path(filename).suffix.lower() == ".docx" or looks_like_zip:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                xml = archive.read("word/document.xml")
            root = ElementTree.fromstring(xml)
        except (KeyError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
            raise ValueError("The Word document could not be read.") from exc
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs: list[str] = []
        for paragraph in root.iter(f"{namespace}p"):
            pieces: list[str] = []
            for node in paragraph.iter():
                if node.tag == f"{namespace}t" and node.text:
                    pieces.append(node.text)
                elif node.tag == f"{namespace}tab":
                    pieces.append("\t")
                elif node.tag == f"{namespace}br":
                    pieces.append("\n")
            paragraphs.append("".join(pieces))
        return "\n".join(paragraphs).strip()

    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("The reference file is not valid UTF-8, UTF-16, or Windows text.")
