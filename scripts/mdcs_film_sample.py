"""Fetch the ten public-domain newspaper pages used to simulate microfilm.

Each page is a Chronicling America page (Library of Congress, NDNP) chosen in
docs/SCOUT_FILM_NEWSPAPER.md: African-American titles from 1890-1910, all
public domain. For each the script saves three files under
``manuscript_project/evaluation/film_sim/<n>-<slug>/`` (that folder is
gitignored):

* ``page.jp2``      the library's master JPEG 2000 (300 dpi: the Planet's
                    is 7420 x 9496 px for a 29684 x 37984 inch1200 page);
* ``page.jpg``      the page at half the master's size (about 150 dpi,
                    the same size the IIIF ``pct:50`` render gives),
                    decoded locally from the JP2 with OpenCV;
* ``page.alto.xml`` the library's ALTO v3 OCR, the silver reference;
* ``page.txt``      the plain text from the word-coordinates service.

Usage:
  .venv/bin/python scripts/mdcs_film_sample.py            # fetch what is missing
  .venv/bin/python scripts/mdcs_film_sample.py --force    # fetch everything again
  .venv/bin/python scripts/mdcs_film_sample.py --only 1,7 # some pages only
  .venv/bin/python scripts/mdcs_film_sample.py --iiif     # the IIIF pct:50 render instead

The JPEG is made from the master rather than fetched as the IIIF
``pct:50`` render because tile.loc.gov streams that render at about a
kilobyte a second (2026-10-18: 323 KB in five minutes) while the JP2
itself comes down at nearly a megabyte a second. ``--iiif`` asks for the
render first and falls back to the master when it is slow.

The script is resumable: a file already on disk is kept. It sends at most
150 requests a minute, identifies itself with a contact User-Agent, and
prints the size of every file it saves. Only tile.loc.gov is contacted.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "manuscript_project" / "evaluation" / "film_sim"

USER_AGENT = "MDCS/0.1 (research; contact via GitHub NarhAyiku/MDCS)"
REQUESTS_PER_MINUTE = 150
IIIF_PERCENT = 50

STORAGE = "https://tile.loc.gov/storage-services/service/ndnp/"
IIIF = "https://tile.loc.gov/image-services/iiif/service:ndnp:"
TEXT = "https://tile.loc.gov/text-services/word-coordinates-service"

#: (slug, NDNP path, note) in the scout report's order.
PAGES: list[tuple[str, str, str]] = [
    ("planet-1890-01-04-p1",
     "vi/batch_vi_yes_ver04/data/sn84025841/00175032290/1890010401/0016",
     "Richmond Planet p1: 7 columns; fold crease with flare"),
    ("planet-1890-01-04-p2",
     "vi/batch_vi_yes_ver04/data/sn84025841/00175032290/1890010401/0017",
     "Richmond Planet p2: dark right margin, curved film edge"),
    ("bee-1910-01-01-p1",
     "dlc/batch_dlc_foxtrot_ver02/data/sn84025891/100493895/1910010101/0525",
     "Washington Bee p1: 6 columns + photo, clean control"),
    ("bee-1910-01-01-p5",
     "dlc/batch_dlc_foxtrot_ver02/data/sn84025891/100493895/1910010101/0529",
     "Washington Bee p5: advertisement-heavy"),
    ("broadax-1900-01-06-p1",
     "iune/batch_iune_charlie_ver01/data/sn84024055/00280761023/1900010601/0585",
     "The Broad Ax p1: 6 columns + photo, dark corner"),
    ("broadax-1900-01-06-p2",
     "iune/batch_iune_charlie_ver01/data/sn84024055/00280761023/1900010601/0586",
     "The Broad Ax p2: 7 dense columns, uneven density"),
    ("appeal-1900-01-06-p1",
     "mnhi/batch_mnhi_effie_ver01/data/sn83016810/00280768017/1900010601/0002",
     "The Appeal p1: black film border, 'Defective Page' stamp"),
    ("appeal-1900-01-06-p3",
     "mnhi/batch_mnhi_effie_ver01/data/sn83016810/00280768017/1900010601/0004",
     "The Appeal p3: illustrations, same stamp"),
    ("coloredamerican-1900-01-06-p1",
     "dlc/batch_dlc_chester_ver02/data/sn83027091/00211103528/1900010601/0054",
     "The Colored American p1: 4 columns, illustrated masthead"),
    ("bystander-1900-01-05-p4",
     "iahi/batch_iahi_ames_ver01/data/sn83025186/00202198399/1900010501/0740",
     "Iowa State Bystander p4: torn dark bottom edge"),
]


def page_folder(index: int, slug: str) -> Path:
    return OUT / f"{index:02d}-{slug}"


def page_folders() -> list[Path]:
    """The ten page folders in the scout's order, whether or not fetched."""
    return [page_folder(i, slug) for i, (slug, _, _) in enumerate(PAGES, start=1)]


def urls(path: str) -> dict[str, str]:
    return {
        "page.jp2": f"{STORAGE}{path}.jp2",
        "page.jpg": f"{IIIF}{path.replace('/', ':')}/full/pct:{IIIF_PERCENT}/0/default.jpg",
        "page.alto.xml": f"{STORAGE}{path}.xml",
        "page.txt": (
            f"{TEXT}?segment=/service/ndnp/{path}.xml"
            "&format=alto_xml&full_text=1"
        ),
    }


def reduced_jpeg(jp2: Path, target: Path) -> tuple[int, int]:
    """Decode the master at half size and save it as a JPEG; returns the size."""
    import cv2
    import numpy as np

    data = np.frombuffer(jp2.read_bytes(), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_REDUCED_GRAYSCALE_2)
    if image is None:
        raise RuntimeError(f"OpenCV could not decode {jp2.name}")
    cv2.imwrite(str(target), image, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return image.shape[1], image.shape[0]


class Throttle:
    """At most ``per_minute`` requests in any rolling minute."""

    def __init__(self, per_minute: int) -> None:
        self.interval = 60.0 / per_minute
        self.last = 0.0

    def wait(self) -> None:
        now = time.monotonic()
        pause = self.last + self.interval - now
        if pause > 0:
            time.sleep(pause)
        self.last = time.monotonic()


def fetch(url: str, throttle: Throttle, *, retries: int = 3, timeout: int = 120) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(1, retries + 1):
        throttle.wait()
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code == 429 and attempt < retries:
                print("  429 from the server; waiting a minute", flush=True)
                time.sleep(60)
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt < retries:
                print(f"  {error}; retrying", flush=True)
                time.sleep(5 * attempt)
                continue
            raise
    raise RuntimeError("unreachable")


def plain_text(payload: bytes) -> bytes:
    """The word-coordinates service answers JSON: {<segment>: {"full_text": ...}}."""
    try:
        body = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return payload
    if isinstance(body, dict):
        for value in body.values():
            if isinstance(value, dict) and isinstance(value.get("full_text"), str):
                return value["full_text"].encode("utf-8")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="refetch files already saved")
    parser.add_argument("--only", help="comma-separated page numbers (1-10)")
    parser.add_argument("--iiif", action="store_true", help="ask for the IIIF pct:50 render first")
    args = parser.parse_args(argv)
    wanted = {int(n) for n in args.only.split(",")} if args.only else None

    throttle = Throttle(REQUESTS_PER_MINUTE)
    total = 0
    failures = 0

    def keep(target: Path) -> bool:
        if target.exists() and target.stat().st_size > 0 and not args.force:
            print(f"  kept {target.name} ({target.stat().st_size:,} bytes)", flush=True)
            return True
        return False

    def save(target: Path, url: str, *, timeout: int = 120) -> bool:
        nonlocal total, failures
        try:
            data = fetch(url, throttle, timeout=timeout)
        except Exception as error:  # noqa: BLE001
            print(f"  FAILED {target.name}: {error}", flush=True)
            return False
        if target.name == "page.txt":
            data = plain_text(data)
        target.write_bytes(data)
        total += len(data)
        print(f"  saved {target.name} ({len(data):,} bytes)", flush=True)
        return True

    for index, (slug, path, note) in enumerate(PAGES, start=1):
        if wanted and index not in wanted:
            continue
        folder = page_folder(index, slug)
        folder.mkdir(parents=True, exist_ok=True)
        sources = urls(path)
        (folder / "SOURCE.txt").write_text(
            f"{note}\nNDNP path: {path}\n"
            + "".join(f"{name}: {url}\n" for name, url in sources.items())
        )
        print(f"{folder.name}: {note}", flush=True)
        jpeg = folder / "page.jpg"
        if not keep(jpeg):
            got = args.iiif and save(jpeg, sources["page.jpg"], timeout=60)
            if not got:
                jp2 = folder / "page.jp2"
                if keep(jp2) or save(jp2, sources["page.jp2"], timeout=300):
                    try:
                        width, height = reduced_jpeg(jp2, jpeg)
                        print(f"  made page.jpg {width}x{height} ({jpeg.stat().st_size:,} bytes) from the master", flush=True)
                    except Exception as error:  # noqa: BLE001
                        failures += 1
                        print(f"  FAILED page.jpg: {error}", flush=True)
                else:
                    failures += 1
        for name in ("page.alto.xml", "page.txt"):
            target = folder / name
            if not keep(target) and not save(target, sources[name]):
                failures += 1
    print(f"downloaded {total:,} bytes; {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
