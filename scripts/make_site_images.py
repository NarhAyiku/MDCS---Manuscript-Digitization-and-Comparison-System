#!/usr/bin/env python3
"""Generate the public site's icons and social share cards.

Run this when the brand assets or the card wording change; the output is
committed, so a deploy never has to render an image. Everything here is
derived from ``assets/branding`` and ``assets/landing`` — nothing is drawn
from scratch, so the site's icon is the application's icon.

    python3 scripts/make_site_images.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
BRANDING = ROOT / "assets" / "branding"
LANDING = ROOT / "assets" / "landing"
STATIC = ROOT / "site_src" / "static"
ASSETS = STATIC / "assets"

BRAND = (70, 72, 54)
PAPER = (246, 246, 242)
INK = (32, 34, 30)
GOLD = (213, 177, 109)

CARD = (1200, 630)

#: Serif faces that ship with macOS, in the order the application's own
#: stack prefers them. A missing face falls back to Pillow's built-in font
#: rather than failing the build.
SERIF_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Palatino.ttc",
    "/System/Library/Fonts/Supplemental/Georgia.ttf",
    "/Library/Fonts/Georgia.ttf",
    "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
)
SANS_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Helvetica.ttc",
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
)


def _font(candidates: tuple[str, ...], size: int) -> ImageFont.ImageFont:
    for name in candidates:
        path = Path(name)
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default(size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    words, lines, line = text.split(), [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def make_icons() -> list[Path]:
    """Favicon and app icons, all cut from the 1024px seal."""
    written = []
    source = Image.open(BRANDING / "mdcs_logo_1024.png").convert("RGBA")

    for size, name in ((192, "logo-192.png"), (512, "logo-512.png")):
        target = ASSETS / name
        source.resize((size, size), Image.LANCZOS).save(target)
        written.append(target)

    # Apple wants an opaque icon; a transparent one is composited onto black.
    apple = Image.new("RGB", (180, 180), BRAND)
    resized = source.resize((180, 180), Image.LANCZOS)
    apple.paste(resized, (0, 0), resized)
    apple.save(STATIC / "apple-touch-icon.png")
    written.append(STATIC / "apple-touch-icon.png")

    ico = STATIC / "favicon.ico"
    source.save(ico, sizes=[(16, 16), (32, 32), (48, 48)])
    written.append(ico)

    svg = STATIC / "favicon.svg"
    svg.write_bytes((BRANDING / "mdcs_logo.svg").read_bytes())
    written.append(svg)
    return written


def _card(title: str, kicker: str, photo: Path | None, accent) -> Image.Image:
    card = Image.new("RGB", CARD, PAPER)
    draw = ImageDraw.Draw(card)

    text_width = 640 if photo else 900
    if photo and photo.exists():
        # The photograph fills the right third, cropped to the card height.
        picture = Image.open(photo).convert("RGB")
        band_width = CARD[0] - 700
        scale = max(band_width / picture.width, CARD[1] / picture.height)
        picture = picture.resize(
            (round(picture.width * scale), round(picture.height * scale)),
            Image.LANCZOS,
        )
        left = (picture.width - band_width) // 2
        top = (picture.height - CARD[1]) // 2
        card.paste(picture.crop((left, top, left + band_width, top + CARD[1])), (700, 0))

    draw.rectangle((0, 0, 14, CARD[1]), fill=accent)

    seal = Image.open(BRANDING / "mdcs_logo_128.png").convert("RGBA")
    seal = seal.resize((72, 72), Image.LANCZOS)
    card.paste(seal, (72, 66), seal)

    draw.text((160, 78), "MDCS", font=_font(SERIF_CANDIDATES, 34), fill=INK)
    draw.text(
        (160, 118),
        kicker.upper(),
        font=_font(SANS_CANDIDATES, 17),
        fill=BRAND,
    )

    title_font = _font(SERIF_CANDIDATES, 62)
    lines = _wrap(draw, title, title_font, text_width)
    y = 250 - (len(lines) - 1) * 38
    for line in lines:
        draw.text((72, y), line, font=title_font, fill=INK)
        y += 76

    draw.text(
        (72, CARD[1] - 92),
        "Manuscript Digitization & Comparison System",
        font=_font(SANS_CANDIDATES, 22),
        fill=(86, 89, 76),
    )
    return card


def make_cards() -> list[Path]:
    cards = (
        (
            "og-home.jpg",
            "One home. Two independent products.",
            "For old pages",
            LANDING / "alphabet_1875.jpg",
            BRAND,
        ),
        (
            "og-manuscript.jpg",
            "Preserve and compare a manuscript",
            "Manuscript Workspace",
            LANDING / "adinkra_1825.jpg",
            BRAND,
        ),
        (
            "og-ebook.jpg",
            "Turn a printed book into an e-book",
            "E-Book Studio",
            LANDING / "title_1875.jpg",
            GOLD,
        ),
    )
    written = []
    for name, title, kicker, photo, accent in cards:
        target = ASSETS / name
        # JPEG, not PNG: these cards are mostly photograph, and a lossless
        # encoding of a photograph is roughly six times the bytes for no
        # visible gain in a chat preview.
        _card(title, kicker, photo, accent).save(
            target, "JPEG", quality=86, optimize=True, progressive=True
        )
        written.append(target)
    return written


def make_photographs() -> list[Path]:
    """Site-sized copies of the landing photographs.

    The application embeds these as base64 data URIs, which is right for a
    single-file app and wrong for a web page. Here they are ordinary files
    the browser can cache.
    """
    wanted = (
        ("alphabet_1875.jpg", "manuscript-page.jpg", 900),
        ("title_1875.jpg", "title-page.jpg", 900),
        ("adinkra_1825.jpg", "adinkra.jpg", 900),
    )
    written = []
    for source_name, target_name, width in wanted:
        source = LANDING / source_name
        if not source.exists():
            continue
        picture = Image.open(source).convert("RGB")
        if picture.width > width:
            height = round(picture.height * width / picture.width)
            picture = picture.resize((width, height), Image.LANCZOS)
        target = ASSETS / target_name
        picture.save(target, "JPEG", quality=82, optimize=True, progressive=True)
        written.append(target)
    return written


def main() -> int:
    ASSETS.mkdir(parents=True, exist_ok=True)
    (ASSETS / "logo.svg").write_bytes((BRANDING / "mdcs_logo.svg").read_bytes())
    written = [ASSETS / "logo.svg"]
    written += make_icons()
    written += make_cards()
    written += make_photographs()
    for path in written:
        print(f"  {path.relative_to(ROOT)}  {path.stat().st_size / 1024:.0f} KB")
    print(f"Wrote {len(written)} files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
