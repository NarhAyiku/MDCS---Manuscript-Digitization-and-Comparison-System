"""Pre-signed object storage: S3, or anything that speaks S3 (R2, MinIO).

This is the module that keeps uploaded bytes out of the application's
memory. It never reads a whole object into a variable if it can avoid it:
an upload is signed and handed to the browser, and a download is streamed
to a file on disk.

Two rules shape the interface.

**A pre-signed URL is a capability, not a link.** Anyone holding one can
write to exactly one key until it expires, so the keys are minted by this
module and never taken from a filename a person typed. A key is
``books/<book id>/source/<batch>/<slot>`` — no part of it is attacker
controlled, which means a malicious filename cannot escape the book's own
prefix or overwrite another book's page.

**The bucket is the handoff.** The browser uploads on its own, outside any
request the server can observe, so the server discovers what arrived by
listing the prefix rather than by being told. That survives a closed tab, a
reloaded page, a Streamlit rerun, and a redeployed server mid-upload — every
one of which loses a callback and none of which loses an object.

Cloudflare R2 and Amazon S3 are both addressed here through the same client:
R2 is S3 with an endpoint and the region ``auto``. Nothing in this module
names a vendor.
"""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

#: How long a browser has to finish a PUT it was handed a URL for. This is
#: sized against the worst upload the panel now accepts, not a typical one:
#: a 700-photograph book is around 1.4 GB, which is 93 minutes on a 2 Mbps
#: connection. At the old hour, slots in a pool that large would start
#: expiring while the person was still uploading — and an expired slot is a
#: 403, which R2 sends without a CORS header, so it would reach the browser
#: looking like the bucket rule was wrong (EL-080). Six hours covers a long
#: book on a slow line and still expires the same day.
#: ``MDCS_UPLOAD_URL_TTL_SECONDS`` overrides it.
DEFAULT_UPLOAD_TTL_SECONDS = 21600

#: How long a preview image URL stays valid. Short: it is re-minted on every
#: render of the page that shows it, and a leaked one should die quickly.
DEFAULT_DOWNLOAD_TTL_SECONDS = 900

#: Bytes read at a time when streaming an object to disk. The point of the
#: streaming path is that peak memory does not grow with object size.
_STREAM_CHUNK = 1 << 20

_SAFE_SEGMENT = re.compile(r"[^A-Za-z0-9._-]+")


class ObjectStoreError(RuntimeError):
    """Raised when object storage is unusable or a transfer failed."""


class ObjectStoreNotConfigured(ObjectStoreError):
    """Raised when a storage operation is attempted with no bucket set."""


@dataclass(frozen=True)
class ObjectStoreSettings:
    """Everything needed to talk to one bucket.

    ``endpoint_url`` is what separates a generic S3-compatible service from
    Amazon's own: left unset, boto3 resolves Amazon's endpoint from the
    region; set, every request goes to the named service instead.
    """

    bucket: str
    endpoint_url: str | None
    region: str
    access_key_id: str | None
    secret_access_key: str | None
    upload_ttl_seconds: int = DEFAULT_UPLOAD_TTL_SECONDS
    download_ttl_seconds: int = DEFAULT_DOWNLOAD_TTL_SECONDS


@dataclass(frozen=True)
class PresignedUpload:
    """One capability to write one key.

    ``headers`` are not advisory. They were included in the signature, so a
    browser that omits or changes one gets a 403 from the service rather
    than a stored object.
    """

    key: str
    url: str
    method: str
    headers: dict[str, str]
    expires_at: str


@dataclass(frozen=True)
class StoredObject:
    """One object found in the bucket."""

    key: str
    size: int
    last_modified: str | None = None


def _setting(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _int_setting(name: str, default: int) -> int:
    raw = _setting(name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def object_store_settings() -> ObjectStoreSettings | None:
    """Read the bucket configuration, or ``None`` when there is none.

    Only the bucket name is required here. Credentials may legitimately be
    absent from the environment: on EC2, ECS, or a Modal container carrying
    an AWS role, boto3 finds them itself, and refusing to build settings
    without explicit keys would break exactly the deployments that are doing
    it properly.
    """
    bucket = _setting("MDCS_OBJECT_STORE_BUCKET")
    if not bucket:
        return None
    endpoint = _setting("MDCS_OBJECT_STORE_ENDPOINT") or None
    return ObjectStoreSettings(
        bucket=bucket,
        endpoint_url=endpoint,
        # R2 and most S3-compatible services want the literal "auto"; the
        # default is harmless on Amazon, where a bucket's real region is
        # resolved from the endpoint anyway.
        region=_setting("MDCS_OBJECT_STORE_REGION", "auto" if endpoint else "us-east-1"),
        access_key_id=_setting("MDCS_OBJECT_STORE_ACCESS_KEY_ID") or None,
        secret_access_key=_setting("MDCS_OBJECT_STORE_SECRET_ACCESS_KEY") or None,
        upload_ttl_seconds=_int_setting(
            "MDCS_UPLOAD_URL_TTL_SECONDS", DEFAULT_UPLOAD_TTL_SECONDS
        ),
        download_ttl_seconds=_int_setting(
            "MDCS_DOWNLOAD_URL_TTL_SECONDS", DEFAULT_DOWNLOAD_TTL_SECONDS
        ),
    )


def object_store_configured() -> bool:
    """True when a bucket is named for this deployment."""
    return object_store_settings() is not None


def _require_settings(
    settings: ObjectStoreSettings | None,
) -> ObjectStoreSettings:
    resolved = settings or object_store_settings()
    if resolved is None:
        raise ObjectStoreNotConfigured(
            "No storage bucket is configured. Set "
            "MDCS_OBJECT_STORE_BUCKET (and its endpoint and keys for a "
            "non-Amazon service)."
        )
    return resolved


_CLIENTS: dict[tuple[Any, ...], Any] = {}


def client(settings: ObjectStoreSettings | None = None) -> Any:
    """A boto3 S3 client for these settings, made once and reused.

    boto3 is imported here rather than at module scope so that importing
    ``mdcs.cloud`` costs nothing on a deployment that does not use it, and
    so the rest of this module can be tested without the dependency.
    """
    resolved = _require_settings(settings)
    cache_key = (
        resolved.bucket,
        resolved.endpoint_url,
        resolved.region,
        resolved.access_key_id,
    )
    existing = _CLIENTS.get(cache_key)
    if existing is not None:
        return existing
    try:
        import boto3
        from botocore.config import Config
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise ObjectStoreError(
            "The storage client is not installed. Add boto3 to the "
            "environment to use the cloud pipeline."
        ) from exc
    created = boto3.client(
        "s3",
        endpoint_url=resolved.endpoint_url,
        region_name=resolved.region,
        aws_access_key_id=resolved.access_key_id,
        aws_secret_access_key=resolved.secret_access_key,
        # Signature v4 is what every pre-signed URL here relies on, and it
        # is the only version R2 accepts. The virtual-host style addressing
        # boto3 prefers is wrong for MinIO and for some R2 setups, so the
        # path style is requested explicitly.
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"} if resolved.endpoint_url else {},
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )
    _CLIENTS[cache_key] = created
    return created


def reset_clients() -> None:
    """Forget cached clients. For tests and for a settings change."""
    _CLIENTS.clear()


def safe_segment(value: str, *, fallback: str = "file") -> str:
    """Reduce arbitrary text to one safe path segment.

    A person's filename is display material, never structure. This keeps
    enough of it to be recognisable in a bucket listing and removes
    everything that could change the meaning of a key: separators, traversal,
    control characters, and anything outside ASCII.
    """
    normalized = unicodedata.normalize("NFKD", value or "")
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = _SAFE_SEGMENT.sub("-", ascii_only).strip("-._")
    return (cleaned or fallback)[:80]


def source_key(book_id: str, batch: str, slot: int, name: str = "") -> str:
    """The key one uploaded file is allowed to be written to.

    ``batch`` groups the slots of a single visit to the upload panel, so a
    second attempt after a failure cannot silently overwrite the first
    attempt's objects while they are still being inspected.
    """
    stem = safe_segment(name, fallback="upload") if name else "upload"
    return (
        f"books/{safe_segment(book_id, fallback='book')}"
        f"/source/{safe_segment(batch, fallback='batch')}"
        f"/{int(slot):04d}-{stem}"
    )


def page_image_key(book_id: str, page_number: int, *, token: str = "") -> str:
    """Where a worker puts the rendered image of one page.

    ``token`` makes the key unique to one reading. A page's number is not
    for ever: a photograph that arrives late with a lower slot moves the
    pages after it, and a moved page keeps pointing at the image it has.
    Were the key only the number, the next page to be read under that
    number would write its image over the moved page's, and the viewer
    would show one page's picture beside another's words.
    """
    stem = f"{int(page_number):05d}"
    if token:
        stem += "-" + safe_segment(token, fallback="r")
    return f"books/{safe_segment(book_id, fallback='book')}/pages/{stem}.png"


def book_prefix(book_id: str) -> str:
    """Everything stored for one book: its uploads, page images and markers.

    The three prefixes below all sit under this one, which is what makes
    removing a book one listing rather than three.
    """
    return f"books/{safe_segment(book_id, fallback='book')}/"


def source_prefix(book_id: str, batch: str = "") -> str:
    """The prefix every source object for this book lives under."""
    root = f"books/{safe_segment(book_id, fallback='book')}/source/"
    if not batch:
        return root
    return f"{root}{safe_segment(batch, fallback='batch')}/"


def slot_of(key: str) -> int:
    """The slot number a source key was minted for, or -1 if it has none.

    Slots are the ordering of the finished book — the panel gives the
    person's first chosen file slot 0, the second slot 1 — so the number in
    the key is not decoration. Reading it back is how a second visit to the
    upload panel knows where to carry on from instead of overwriting what
    the first visit stored.
    """
    tail = key.rsplit("/", 1)[-1]
    digits = tail.split("-", 1)[0]
    try:
        return int(digits)
    except ValueError:
        return -1


def control_prefix(book_id: str) -> str:
    """Where an upload's own progress markers live.

    Deliberately *outside* ``source_prefix``: these objects are the browser
    talking to the server, not pages of a book, and the inspection task must
    never mistake one for a photograph.
    """
    return f"books/{safe_segment(book_id, fallback='book')}/control/"


def prepared_prefix(book_id: str, stamp: str = "") -> str:
    """Where the book-ready files the workers built for a book live (EL-158).

    Like :func:`control_prefix`, deliberately *outside* ``source_prefix``:
    these are the finished PDF, Word file and page map, not pages of a
    book, and the inspection task must never count one as a photograph.
    Each build goes under its own content stamp, so a visit can tell the
    files for the book as it is now from the files for the book as it was,
    and the old folder can be removed once the new one is complete.
    """
    root = f"books/{safe_segment(book_id, fallback='book')}/prepared/"
    if not stamp:
        return root
    return f"{root}{safe_segment(stamp, fallback='stamp')}/"


def prepared_key(book_id: str, stamp: str, name: str) -> str:
    """One of the prepared files: ``book.pdf``, ``book.docx`` or ``pages.json``."""
    return f"{prepared_prefix(book_id, stamp)}{safe_segment(name, fallback='file')}"


def upload_marker_key(book_id: str, visit: str, name: str) -> str:
    """One marker for one visit to the upload panel.

    ``name`` is ``active`` — rewritten every few seconds for as long as the
    panel is uploading — or ``done``, written once when it has finished.
    Between them the server can tell an upload still in progress from one
    that ended, which is the fact it previously had to guess at from how
    long it had been since an object last landed.
    """
    return (
        f"{control_prefix(book_id)}"
        f"{safe_segment(visit, fallback='visit')}."
        f"{safe_segment(name, fallback='marker')}"
    )


def presigned_upload(
    key: str,
    *,
    content_type: str = "application/octet-stream",
    settings: ObjectStoreSettings | None = None,
) -> PresignedUpload:
    """Mint one capability for the browser to PUT one object.

    Signing is local arithmetic — no request is made to the service — so
    minting a pool of these on every render of the upload panel is free.
    """
    resolved = _require_settings(settings)
    normalized_type = (content_type or "application/octet-stream").strip()
    url = client(resolved).generate_presigned_url(
        "put_object",
        Params={
            "Bucket": resolved.bucket,
            "Key": key,
            "ContentType": normalized_type,
        },
        ExpiresIn=resolved.upload_ttl_seconds,
        HttpMethod="PUT",
    )
    expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=resolved.upload_ttl_seconds
    )
    return PresignedUpload(
        key=key,
        url=url,
        method="PUT",
        # Content-Type was signed, so it is now part of the capability: the
        # browser must send this exact value back.
        headers={"Content-Type": normalized_type},
        expires_at=expires_at.isoformat(),
    )


def compact_upload_pool(
    tickets: Iterable[PresignedUpload],
) -> dict[str, Any] | None:
    """Factor a pool of pre-signed uploads into the parts they share.

    A book arriving as photographs needs one destination per page, and the
    obvious way to hand a thousand of those to the browser — a thousand
    complete URLs — is most of a megabyte of JSON inlined into the page,
    which is what capped the pool at sixty and put a wall in front of any
    book longer than that.

    Almost none of that is information. Every URL in one pool is signed for
    the same bucket with the same credential and expiry, and differs from its
    neighbours in only two places: the slot's own key, and the signature.
    Sending the common part once takes a slot from roughly 550 bytes to under
    90, so a pool large enough for the longest book costs a fraction of what
    the pool of sixty used to.

    Which query parameters vary is discovered rather than assumed. The
    signature always does; ``X-Amz-Date`` also does whenever minting a long
    pool crosses a one-second boundary, which happens by luck rather than by
    size and would otherwise make the encoding work or not work at random.
    Anything that varies gets its own array, anything constant is sent once.

    This is a transport encoding and nothing more — the browser rebuilds the
    identical URLs. Which is why the result is *verified* before it is
    returned: every URL is reconstructed from the template and compared with
    the original, and if a single one differs this returns ``None`` and the
    caller sends the full form instead. A wrong signature is a 403 that the
    browser reports as a CORS error (EL-080), so an encoding that could be
    subtly wrong is worse than none at all.
    """
    pool = list(tickets)
    if not pool:
        return None

    method, headers = pool[0].method, pool[0].headers
    if any(t.method != method or t.headers != headers for t in pool):
        return None

    def parts(url: str) -> tuple[str, list[tuple[str, str]]] | None:
        base, separator, query = url.partition("?")
        if not separator:
            return None
        pairs: list[tuple[str, str]] = []
        for item in query.split("&"):
            name, sign, value = item.partition("=")
            if not sign:
                return None
            pairs.append((name, value))
        return base, pairs

    split: list[tuple[str, list[tuple[str, str]]]] = []
    for ticket in pool:
        piece = parts(ticket.url)
        if piece is None:
            return None
        split.append(piece)

    names = [name for name, _ in split[0][1]]
    if any([name for name, _ in pairs] != names for _, pairs in split):
        return None

    # A parameter whose value is the same in every URL is sent once; one that
    # differs becomes an array with a hole left for it in the shape.
    shape: list[str | None] = []
    varying: list[dict[str, Any]] = []
    for index, name in enumerate(names):
        values = [pairs[index][1] for _, pairs in split]
        if len(set(values)) == 1:
            shape.append(f"{name}={values[0]}")
        else:
            shape.append(None)
            varying.append({"name": name, "at": index, "values": values})

    bases = [base for base, _ in split]
    prefix = os.path.commonprefix(bases)
    compact: dict[str, Any] = {
        "prefix": prefix,
        # Parallel arrays rather than a list of objects: at this length the
        # repeated JSON field names cost more than the values do.
        "tails": [base[len(prefix) :] for base in bases],
        "shape": shape,
        "varying": varying,
        "method": method,
        "headers": headers,
    }

    # Prove it before trusting it.
    for index, ticket in enumerate(pool):
        rebuilt = list(shape)
        for entry in varying:
            rebuilt[entry["at"]] = f"{entry['name']}={entry['values'][index]}"
        url = (
            prefix
            + compact["tails"][index]
            + "?"
            + "&".join(str(part) for part in rebuilt)
        )
        if url != ticket.url:
            return None
    return compact


def presigned_download(
    key: str, *, settings: ObjectStoreSettings | None = None
) -> str:
    """A short-lived URL an <img> tag can load a stored page from."""
    resolved = _require_settings(settings)
    return client(resolved).generate_presigned_url(
        "get_object",
        Params={"Bucket": resolved.bucket, "Key": key},
        ExpiresIn=resolved.download_ttl_seconds,
        HttpMethod="GET",
    )


def list_objects(
    prefix: str, *, settings: ObjectStoreSettings | None = None
) -> list[StoredObject]:
    """Every object under a prefix, oldest key first.

    This is how the server learns what a browser uploaded. It is a listing
    rather than a notification on purpose: a notification can be lost by a
    closed tab or a restarted server, and the objects cannot.
    """
    resolved = _require_settings(settings)
    found: list[StoredObject] = []
    token: str | None = None
    while True:
        request = {"Bucket": resolved.bucket, "Prefix": prefix}
        if token:
            request["ContinuationToken"] = token
        try:
            response = client(resolved).list_objects_v2(**request)
        except Exception as exc:
            raise ObjectStoreError(
                f"The storage bucket could not be listed: {exc}"
            ) from exc
        for item in response.get("Contents", ()) or ():
            modified = item.get("LastModified")
            found.append(
                StoredObject(
                    key=item["Key"],
                    size=int(item.get("Size", 0)),
                    last_modified=(
                        modified.isoformat()
                        if hasattr(modified, "isoformat")
                        else None
                    ),
                )
            )
        if not response.get("IsTruncated"):
            break
        token = response.get("NextContinuationToken")
        if not token:
            break
    found.sort(key=lambda item: item.key)
    return found


def put_bytes(
    key: str,
    data: bytes,
    *,
    content_type: str = "application/octet-stream",
    settings: ObjectStoreSettings | None = None,
) -> str:
    """Store an object the server itself produced, such as a page image."""
    resolved = _require_settings(settings)
    try:
        client(resolved).put_object(
            Bucket=resolved.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )
    except Exception as exc:
        raise ObjectStoreError(f"{key} could not be stored: {exc}") from exc
    return key


def download_to(
    key: str,
    destination: Path | str,
    *,
    settings: ObjectStoreSettings | None = None,
) -> Path:
    """Stream one object to a file, a chunk at a time.

    Peak memory is one chunk, not one object. That is the whole point: a
    600 MB PDF is inspected on a container that never holds 600 MB.
    """
    resolved = _require_settings(settings)
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    try:
        response = client(resolved).get_object(
            Bucket=resolved.bucket, Key=key
        )
        body = response["Body"]
        with open(partial, "wb") as handle:
            while True:
                chunk = body.read(_STREAM_CHUNK)
                if not chunk:
                    break
                handle.write(chunk)
    except Exception as exc:
        partial.unlink(missing_ok=True)
        raise ObjectStoreError(
            f"{key} could not be downloaded: {exc}"
        ) from exc
    # The rename is what publishes the file, so a download killed halfway
    # cannot be mistaken for a complete one by whatever runs next.
    partial.replace(target)
    return target


def get_bytes(
    key: str,
    *,
    max_bytes: int = 64 * 1024,
    settings: ObjectStoreSettings | None = None,
) -> bytes | None:
    """Read one small object whole, or ``None`` if it is not there.

    For the upload markers only, which are a few dozen bytes of JSON. The
    cap is a guard, not a parameter to tune: nothing in the pipeline should
    be reading a page-sized object into memory through this door, and a
    caller that tries gets the truncation rather than the container.
    """
    resolved = _require_settings(settings)
    try:
        response = client(resolved).get_object(
            Bucket=resolved.bucket, Key=key
        )
        return response["Body"].read(max_bytes)
    except Exception as exc:
        if _is_missing(exc):
            return None
        raise ObjectStoreError(f"{key} could not be read: {exc}") from exc


#: The most ``get_whole`` will read: a finished book's PDF is a few MB and a
#: photograph a few tens; anything larger is a fault, not a file.
WHOLE_OBJECT_MAX_BYTES = 256 * 1024 * 1024


def get_whole(
    key: str,
    *,
    max_bytes: int = WHOLE_OBJECT_MAX_BYTES,
    settings: ObjectStoreSettings | None = None,
) -> bytes | None:
    """Read one object whole, or ``None`` if it is not there.

    The door for objects that are *meant* to be large — a prepared book's
    PDF and Word file, a page map, an upload manifest that lists a thousand
    files. ``get_bytes`` is the markers' door and stops at 64 KiB on
    purpose; the files the workers prepare (EL-158) were first read back
    through it, and every download of a finished book was a 64 KiB stump
    while the bucket held the whole file. The page scores (EL-159 history)
    failed the same way: a 20 MB photograph cut at 64 KiB is "image file is
    truncated". So the cap here is only a sanity bound, and a body longer
    than it is an error rather than a silent stump.
    """
    resolved = _require_settings(settings)
    try:
        response = client(resolved).get_object(
            Bucket=resolved.bucket, Key=key
        )
        data = response["Body"].read(max_bytes + 1)
    except Exception as exc:
        if _is_missing(exc):
            return None
        raise ObjectStoreError(f"{key} could not be read: {exc}") from exc
    if len(data) > max_bytes:
        raise ObjectStoreError(
            f"{key} is larger than {max_bytes:,} bytes and was not read."
        )
    return data


def _is_missing(exc: Exception) -> bool:
    """True when an exception means "no such object" rather than a fault.

    botocore raises the same ``ClientError`` class for a missing key and for
    a refused one, and the difference matters: a missing marker is the
    normal case and a refused one is a misconfiguration that must not be
    read as "the upload is not running".
    """
    code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
    return str(code) in {"NoSuchKey", "404", "NotFound"}


def delete_objects(
    keys: Iterable[str], *, settings: ObjectStoreSettings | None = None
) -> int:
    """Remove stored objects, returning how many were asked for."""
    resolved = _require_settings(settings)
    requested = [key for key in keys if key]
    for key in requested:
        try:
            client(resolved).delete_object(Bucket=resolved.bucket, Key=key)
        except Exception as exc:
            raise ObjectStoreError(
                f"{key} could not be deleted: {exc}"
            ) from exc
    return len(requested)


#: The most keys one DeleteObjects request may carry, on S3 and on R2.
_DELETE_BATCH = 1000


def delete_prefix(
    prefix: str, *, settings: ObjectStoreSettings | None = None
) -> int:
    """Remove every object under a prefix, a thousand at a time.

    :func:`delete_objects` is one request per key, which is right for a
    probe object and wrong for a book: seven hundred photographs and seven
    hundred page images would be fourteen hundred round trips. S3 and R2
    both take up to a thousand keys in one call and answer with the keys
    they refused, so a refusal is reported by name rather than lost in a
    count.

    The prefix must name a directory — non-empty and ending in a slash. An
    empty prefix would be the whole bucket, and a bare id would also match
    every other id it is a prefix of.
    """
    if not prefix or not prefix.endswith("/"):
        raise ObjectStoreError(
            f"Refusing to delete under {prefix!r}: a prefix to clear must "
            "end with a slash."
        )
    resolved = _require_settings(settings)
    found = list_objects(prefix, settings=resolved)
    return delete_in_batches(
        (item.key for item in found), where=f"under {prefix}", settings=resolved
    )


def delete_in_batches(
    keys: Iterable[str],
    *,
    where: str = "in the bucket",
    settings: ObjectStoreSettings | None = None,
) -> int:
    """Remove exactly the keys named, a thousand at a time.

    ``where`` completes the sentence a refusal is reported in.
    """
    resolved = _require_settings(settings)
    named = [key for key in keys if key]
    removed = 0
    for start in range(0, len(named), _DELETE_BATCH):
        chunk = named[start : start + _DELETE_BATCH]
        try:
            response = client(resolved).delete_objects(
                Bucket=resolved.bucket,
                Delete={
                    "Objects": [{"Key": key} for key in chunk],
                    "Quiet": True,
                },
            )
        except Exception as exc:
            raise ObjectStoreError(
                f"The files {where} could not be deleted: {exc}"
            ) from exc
        errors = list((response or {}).get("Errors") or [])
        if errors:
            first = errors[0]
            raise ObjectStoreError(
                f"{len(errors)} file(s) {where} could not be deleted. "
                f"The first was {first.get('Key')}: "
                f"{first.get('Message') or first.get('Code') or 'no reason'}."
            )
        removed += len(chunk)
    return removed


__all__ = [
    "DEFAULT_DOWNLOAD_TTL_SECONDS",
    "DEFAULT_UPLOAD_TTL_SECONDS",
    "ObjectStoreError",
    "ObjectStoreNotConfigured",
    "ObjectStoreSettings",
    "PresignedUpload",
    "StoredObject",
    "book_prefix",
    "client",
    "delete_in_batches",
    "delete_objects",
    "delete_prefix",
    "control_prefix",
    "download_to",
    "get_bytes",
    "get_whole",
    "list_objects",
    "object_store_configured",
    "object_store_settings",
    "page_image_key",
    "compact_upload_pool",
    "prepared_key",
    "prepared_prefix",
    "presigned_download",
    "presigned_upload",
    "put_bytes",
    "reset_clients",
    "safe_segment",
    "slot_of",
    "source_key",
    "source_prefix",
    "upload_marker_key",
]
