"""Describing a batch for a repository, and packing it for deposit.

A DSpace repository (the University of Ghana's UGSpace among them) takes
an item as a *Simple Archive Format* package: one directory per item
holding ``dublin_core.xml`` — the item's description as Dublin Core
element/qualifier pairs — a ``contents`` file naming the item's files and
their bundles, and the files themselves. This module keeps the batch's
description beside its other book settings, writes it as that XML, and
zips it with the batch's PDFs (``docs/LIBRARY_PLAN.md`` §2C.10).

The description is what the repository's item page carries and what the
search engines cite, so it is the reviewer's to set; the defaults come
from the batch (its title and author as read off the pages).
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import asdict, dataclass, field, fields
from typing import TYPE_CHECKING, Any
from xml.etree import ElementTree as ET

from mdcs.complete_book import load_book_settings, save_book_settings

if TYPE_CHECKING:
    from mdcs.complete_book import BookDraft
    from mdcs.core import ProjectStore

#: The key the description is saved under in the batch's book settings.
SETTINGS_KEY = "deposit"
#: What a batch of photographed pages is to a repository, unless told otherwise.
DEFAULT_TYPE = "Text"
DEFAULT_LANGUAGE = "en"
#: The one item directory of the package.
ITEM_DIRECTORY = "item_001"
ORIGINAL_BUNDLE = "ORIGINAL"


@dataclass
class DepositMetadata:
    """A batch's description, in the fields a repository asks for."""

    title: str = ""
    creators: list[str] = field(default_factory=list)
    date_issued: str = ""
    language: str = DEFAULT_LANGUAGE
    subjects: list[str] = field(default_factory=list)
    description: str = ""
    type: str = DEFAULT_TYPE
    publisher: str = ""
    rights: str = ""
    identifier: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> "DepositMetadata":
        """A description read back from JSON; anything malformed is
        dropped field by field rather than failing the whole record."""
        metadata = cls()
        if not isinstance(data, dict):
            return metadata
        for spec in fields(cls):
            value = data.get(spec.name)
            if spec.name in ("creators", "subjects"):
                if isinstance(value, list):
                    setattr(metadata, spec.name, [str(v).strip() for v in value if str(v).strip()])
                elif isinstance(value, str):
                    setattr(metadata, spec.name, split_list(value))
            elif isinstance(value, str):
                setattr(metadata, spec.name, value.strip())
        return metadata

    @classmethod
    def from_draft(cls, draft: "BookDraft") -> "DepositMetadata":
        """Defaults for a batch nobody has described yet."""
        return cls(
            title=draft.display_title or "",
            creators=[draft.author] if draft.author else [],
        )

    @property
    def is_empty(self) -> bool:
        return not any(
            getattr(self, spec.name)
            for spec in fields(self)
            if spec.name not in ("language", "type")
        )


def split_list(text: str) -> list[str]:
    """Comma-separated names as a list, blanks dropped."""
    return [piece.strip() for piece in str(text or "").split(",") if piece.strip()]


# --------------------------------------------------------------------------
# Saved beside the book settings


def load_deposit_metadata(store: "ProjectStore", batch_id: str) -> DepositMetadata | None:
    """The saved description, or None when the batch has none yet."""
    settings = load_book_settings(store, batch_id)
    saved = settings.get(SETTINGS_KEY)
    if not isinstance(saved, dict) or not saved:
        return None
    return DepositMetadata.from_dict(saved)


def save_deposit_metadata(
    store: "ProjectStore", batch_id: str, metadata: DepositMetadata
) -> None:
    settings = load_book_settings(store, batch_id)
    settings[SETTINGS_KEY] = metadata.to_dict()
    save_book_settings(store, batch_id, settings)


# --------------------------------------------------------------------------
# DSpace Simple Archive Format


def _dc_values(metadata: DepositMetadata) -> list[tuple[str, str, str]]:
    """(element, qualifier, value) triples, in the order DSpace lists them;
    an empty field writes nothing."""
    values: list[tuple[str, str, str]] = []

    def add(element: str, qualifier: str, value: str) -> None:
        value = str(value or "").strip()
        if value:
            values.append((element, qualifier, value))

    add("title", "none", metadata.title)
    for creator in metadata.creators:
        add("contributor", "author", creator)
    add("date", "issued", metadata.date_issued)
    add("language", "iso", metadata.language)
    for subject in metadata.subjects:
        add("subject", "none", subject)
    add("description", "abstract", metadata.description)
    add("type", "none", metadata.type)
    add("publisher", "none", metadata.publisher)
    add("rights", "none", metadata.rights)
    add("identifier", "none", metadata.identifier)
    return values


def dublin_core_xml(metadata: DepositMetadata) -> bytes:
    """``dublin_core.xml`` as DSpace's Simple Archive Format wants it."""
    root = ET.Element("dublin_core", schema="dc")
    for element, qualifier, value in _dc_values(metadata):
        node = ET.SubElement(root, "dcvalue", element=element, qualifier=qualifier)
        node.text = value
    ET.indent(root)
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True) + b"\n"


def contents_manifest(files: dict[str, bytes], primary: str | None = None) -> bytes:
    """The ``contents`` file: one line per file, each in the ORIGINAL
    bundle, the primary PDF marked so the repository shows it first."""
    primary = primary or next((name for name in files if name.lower().endswith(".pdf")), None)
    lines = []
    for name in files:
        line = f"{name}\tbundle:{ORIGINAL_BUNDLE}"
        if name == primary:
            line += "\tprimary:true"
        lines.append(line)
    return ("\n".join(lines) + "\n").encode("utf-8")


def deposit_package_bytes(
    metadata: DepositMetadata,
    files: dict[str, bytes],
    *,
    primary: str | None = None,
) -> bytes:
    """A zip of one Simple Archive Format item: ``dublin_core.xml``,
    ``contents`` and the files, under :data:`ITEM_DIRECTORY`.

    ``primary`` names the file the repository should present first; by
    default the first PDF in ``files``.
    """
    for name in files:
        if not name or "/" in name or "\\" in name or name in ("dublin_core.xml", "contents"):
            raise ValueError(f"Not a file name a package can carry: {name!r}")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{ITEM_DIRECTORY}/dublin_core.xml", dublin_core_xml(metadata))
        archive.writestr(f"{ITEM_DIRECTORY}/contents", contents_manifest(files, primary))
        for name, data in files.items():
            # A PDF of photographs is already compressed: deflating it
            # again gains nothing and costs seconds per hundred pages.
            method = zipfile.ZIP_STORED if name.lower().endswith(".pdf") else zipfile.ZIP_DEFLATED
            archive.writestr(f"{ITEM_DIRECTORY}/{name}", data, compress_type=method)
    return output.getvalue()


__all__ = [
    "DEFAULT_LANGUAGE",
    "DEFAULT_TYPE",
    "ITEM_DIRECTORY",
    "SETTINGS_KEY",
    "DepositMetadata",
    "contents_manifest",
    "deposit_package_bytes",
    "dublin_core_xml",
    "load_deposit_metadata",
    "save_deposit_metadata",
    "split_list",
]
