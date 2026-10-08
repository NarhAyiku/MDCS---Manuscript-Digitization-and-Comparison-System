#!/usr/bin/env python3
"""Fetch and subset the public site's typeface.

The site is set in Charis SIL, which is one of the few open serifs that
carries the letters of the Akan alphabet — Ɛ, Ɔ, ŋ and the tone marks — as
drawn glyphs rather than borrowings from a fallback font. The site promises
that source characters survive; its own type has to keep that promise on
every visitor's machine, not only on a Mac that happens to own a serif with
those letters. So the faces are shipped with the site rather than left to
the operating system.

Three styles are enough for a six-page site (regular, italic, bold), and
each is cut down to the Latin ranges the pages use, which turns a 735 KB
face into roughly 85 KB. The output is committed, so a deploy never fetches
a font. Run this when the typeface or the character ranges change:

    pip install fonttools brotli
    python3 scripts/make_site_fonts.py

The script refuses to write a face that cannot set the Akan letters, which
is the whole reason for choosing it.
"""

from __future__ import annotations

import io
import sys
import urllib.request
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "site_src" / "static" / "assets" / "fonts"

SOURCE = "https://github.com/google/fonts/raw/main/ofl/charissil/"
STYLES = {
    "CharisSIL-Regular": "CharisSIL-Regular.ttf",
    "CharisSIL-Italic": "CharisSIL-Italic.ttf",
    "CharisSIL-Bold": "CharisSIL-Bold.ttf",
}
LICENSE = "OFL.txt"

#: Basic Latin and Latin-1; Latin Extended A and B, which hold the capitals
#: Ɛ Ɔ and both cases of ŋ; the IPA Extensions block, which is where
#: Unicode keeps the small ɛ and ɔ (a first cut of this script left it out
#: and the coverage check below caught it); the combining marks that carry
#: tone; Latin Extended Additional (precomposed vowels with tildes and
#: dots); punctuation and the general symbols a page may use. Everything
#: else — Greek, Cyrillic, the hundreds of glyphs a linguistics face
#: carries — is left out.
UNICODES = ",".join(
    (
        "U+0000-00FF",
        "U+0100-024F",
        "U+0250-02AF",
        "U+0300-036F",
        "U+1E00-1EFF",
        "U+2000-206F",
        "U+2070-209F",
        "U+20A0-20CF",
        "U+2122",
        "U+2190-2199",
    )
)

#: The letters the face exists to set. A font missing any of them would be
#: no better than the operating system's fallback.
REQUIRED = {
    "Ɛ": 0x0190,
    "ɛ": 0x025B,
    "Ɔ": 0x0186,
    "ɔ": 0x0254,
    "Ŋ": 0x014A,
    "ŋ": 0x014B,
    "combining acute": 0x0301,
    "combining grave": 0x0300,
    "combining tilde": 0x0303,
}


def _fetch(name: str) -> bytes:
    with urllib.request.urlopen(SOURCE + name, timeout=60) as response:
        return response.read()


def _subset(ttf: bytes) -> bytes:
    from fontTools import subset
    from fontTools.ttLib import TTFont

    font = TTFont(io.BytesIO(ttf))
    options = subset.Options()
    options.flavor = "woff2"
    options.layout_features = ["*"]
    options.name_IDs = ["*"]
    options.notdef_outline = True
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=subset.parse_unicodes(UNICODES))
    subsetter.subset(font)
    out = io.BytesIO()
    font.flavor = "woff2"
    font.save(out)
    return out.getvalue()


def _missing(woff2: bytes) -> list[str]:
    from fontTools.ttLib import TTFont

    cmap = TTFont(io.BytesIO(woff2)).getBestCmap()
    return [name for name, code in REQUIRED.items() if code not in cmap]


def main() -> int:
    if any(find_spec(name) is None for name in ("fontTools", "brotli")):
        print("This needs: pip install fonttools brotli", file=sys.stderr)
        return 2

    FONTS.mkdir(parents=True, exist_ok=True)
    for stem, source in STYLES.items():
        woff2 = _subset(_fetch(source))
        missing = _missing(woff2)
        if missing:
            print(f"{stem}: cannot set {', '.join(missing)} — not written")
            return 1
        target = FONTS / f"{stem}.woff2"
        target.write_bytes(woff2)
        print(f"{target.relative_to(ROOT)}  {len(woff2) // 1024} KB")
    (FONTS / "LICENSE-CharisSIL.txt").write_bytes(_fetch(LICENSE))
    return 0


if __name__ == "__main__":
    sys.exit(main())
