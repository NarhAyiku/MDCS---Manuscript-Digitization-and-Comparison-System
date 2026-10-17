"""Line-for-line facsimile prototype.

Photo -> perspective-corrected page -> Tesseract hOCR line boxes (position,
baseline, x-height) -> OpenAI line-broken reading with <i>/<b> marks aligned to
those boxes -> each printed line set as one line in Liberation Serif at the
photographed baseline, sized from the photographed line, stretched to the
photographed width. Output: PDF, side-by-side JPEG, 50% overlay JPEG.

Usage: .venv/bin/python scripts/mdcs_line_for_line.py <page_id> <reading.txt> [size_factor]
"""
from __future__ import annotations

import difflib
import io
import json
import re
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps
from reportlab.lib.pagesizes import portrait
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "manuscript_project" / "evaluation" / "reader_probe" / "line_for_line"
FONTS = REPO / "assets" / "fonts"
PAGE_WIDTH_PT = 5.5 * 72  # assumed physical width; only the proportion matters here


def warp_page(photo: Image.Image) -> Image.Image:
    """Find the bright page on the dark table and map it to a rectangle."""
    array = np.array(photo)
    gray = cv2.cvtColor(array, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (0, 0), 3)
    _, mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    page = max(contours, key=cv2.contourArea)
    peri = cv2.arcLength(page, True)
    quad = cv2.approxPolyDP(page, 0.02 * peri, True)
    if len(quad) != 4:
        rect = cv2.minAreaRect(page)
        quad = cv2.boxPoints(rect)
    pts = quad.reshape(4, 2).astype(np.float32)
    s = pts.sum(axis=1); d = np.diff(pts, axis=1).ravel()
    tl, br = pts[np.argmin(s)], pts[np.argmax(s)]
    tr, bl = pts[np.argmin(d)], pts[np.argmax(d)]
    width = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
    height = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
    matrix = cv2.getPerspectiveTransform(
        np.array([tl, tr, br, bl], dtype=np.float32),
        np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype=np.float32),
    )
    warped = cv2.warpPerspective(array, matrix, (width, height))
    return Image.fromarray(warped)


def hocr_lines(image_path: Path) -> list[dict]:
    hocr = subprocess.run(
        ["tesseract", str(image_path), "stdout", "--psm", "6", "-l", "eng", "hocr"],
        capture_output=True, text=True, check=False,
    ).stdout
    lines = []
    for m in re.finditer(r"<span class=['\"]ocr_line['\"][^>]*title=['\"]([^'\"]*)['\"][^>]*>(.*?)</span>\s*</span>", hocr, re.S):
        title, body = m.group(1), m.group(2)
        bbox = [int(v) for v in re.search(r"bbox (\d+) (\d+) (\d+) (\d+)", title).groups()]
        base = re.search(r"baseline ([-\d.]+) ([-\d.]+)", title)
        slope, intercept = (float(base.group(1)), float(base.group(2))) if base else (0.0, 0.0)
        xs = re.search(r"x_size ([-\d.]+)", title)
        words = re.findall(r"<span class=['\"]ocrx_word['\"][^>]*>(.*?)</span>", body, re.S)
        text = " ".join(re.sub(r"<[^>]+>", "", w) for w in words)
        text = re.sub(r"&#39;|&apos;", "'", text).replace("&quot;", '"').replace("&amp;", "&").strip()
        if not text:
            continue
        lines.append({
            "bbox": bbox, "baseline_y": bbox[3] + intercept, "slope": slope,
            "x_size": float(xs.group(1)) if xs else bbox[3] - bbox[1], "text": text,
        })
    return lines


def reading_lines(path: Path) -> list[str]:
    raw = path.read_text()
    raw = re.sub(r"^```\w*\n|\n```$", "", raw.strip())
    return [line.rstrip() for line in raw.splitlines() if line.strip()]


def plain(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"</?[ib]>", "", text)).strip().lower()


def align(model: list[str], ocr: list[dict]) -> list[tuple[str, dict | None]]:
    """Monotone alignment of reading lines to OCR line boxes by text similarity."""
    matcher = difflib.SequenceMatcher(None, [plain(m) for m in model], [plain(o["text"]) for o in ocr], autojunk=False)
    pairs: list[tuple[str, dict | None]] = []
    # similarity-based: for each model line choose the best OCR line not yet used, in order
    used = -1
    for m in model:
        best, best_score = None, 0.0
        for j in range(used + 1, min(used + 5, len(ocr))):
            score = difflib.SequenceMatcher(None, plain(m), plain(ocr[j]["text"])).ratio()
            if score > best_score:
                best, best_score = j, score
        if best is not None and best_score >= 0.35:
            pairs.append((m, ocr[best])); used = best
        else:
            pairs.append((m, None))
    return pairs


def segments(line: str) -> list[tuple[str, str]]:
    """Split <i>/<b> marked text into (style, text) runs."""
    out, style = [], "regular"
    for token in re.split(r"(</?[ib]>)", line):
        if token == "<i>": style = "italic"
        elif token == "<b>": style = "bold"
        elif token in ("</i>", "</b>"): style = "regular"
        elif token: out.append((style, token))
    return out


FONT = {"regular": "LiberationSerif", "italic": "LiberationSerif-Italic", "bold": "LiberationSerif-Bold"}


def register_fonts() -> None:
    pdfmetrics.registerFont(TTFont("LiberationSerif", str(FONTS / "LiberationSerif-Regular.ttf")))
    pdfmetrics.registerFont(TTFont("LiberationSerif-Italic", str(FONTS / "LiberationSerif-Italic.ttf")))
    pdfmetrics.registerFont(TTFont("LiberationSerif-Bold", str(FONTS / "LiberationSerif-Bold.ttf")))


def natural_width(runs, size) -> float:
    return sum(pdfmetrics.stringWidth(t, FONT[s], size) for s, t in runs)


def render(pairs, page_px: tuple[int, int], pdf_path: Path, size_factor: float) -> dict:
    width_px, height_px = page_px
    scale = PAGE_WIDTH_PT / width_px  # pt per px
    page_pt = (PAGE_WIDTH_PT, height_px * scale)
    c = canvas.Canvas(str(pdf_path), pagesize=portrait(page_pt))
    placed = 0
    boxes = [o for _, o in pairs if o]
    widths = sorted(o["bbox"][2] - o["bbox"][0] for o in boxes)
    body_size = float(np.median([o["x_size"] for o in boxes])) * scale * size_factor
    # the measure: median width of the widest half of the lines (the full lines)
    measure_px = float(np.median(widths[len(widths) // 2:]))
    left_px = float(np.median([o["bbox"][0] for o in boxes]))
    full = 0.94 * measure_px
    for text, box in pairs:
        if box is None:
            continue
        runs = segments(text)
        size = body_size
        indent = box["bbox"][0] - left_px
        x = (left_px + (indent if indent > 0.02 * measure_px else 0)) * scale
        y = page_pt[1] - box["baseline_y"] * scale
        is_full = (box["bbox"][2] - box["bbox"][0]) >= full
        target = (measure_px - (x / scale - left_px)) * scale if is_full else (box["bbox"][2] - box["bbox"][0]) * scale
        natural = natural_width(runs, size)
        spaces = max(1, text.count(" "))
        t = c.beginText(x, y)
        justify = is_full and natural < target
        t.setWordSpace((target - natural) / spaces if justify else 0)
        if not justify and natural > target * 1.02:
            t.setHorizScale(100 * target / natural)
        for style, run in runs:
            t.setFont(FONT[style], size)
            t.textOut(run)
        c.drawText(t); placed += 1
    c.save()
    return {"placed": placed, "page_pt": page_pt}


def main(page_id: str, reading: Path, size_factor: float = 1.0) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    register_fonts()
    proj = json.loads((REPO / "manuscript_project" / "project.json").read_text())
    row = next(r for r in proj["pages"] if r["id"] == page_id)
    photo = ImageOps.exif_transpose(Image.open(REPO / "manuscript_project" / "images" / "raw" / row["image_file"])).convert("RGB")
    page = warp_page(photo)
    page_path = OUT / f"{page_id}.warped.png"; page.save(page_path)
    ocr = hocr_lines(page_path)
    model = reading_lines(reading)
    pairs = align(model, ocr)
    matched = sum(1 for _, o in pairs if o)
    print(f"ocr lines {len(ocr)}, reading lines {len(model)}, matched {matched}")
    for m, o in pairs:
        if o is None:
            print("  UNMATCHED:", m[:70])
    pdf_path = OUT / f"{page_id}.lfl.pdf"
    info = render(pairs, page.size, pdf_path, size_factor)
    print(info)
    # render PDF page to image at the warped page's pixel size
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf_path.read_bytes())
    fac = doc[0].render(scale=page.width / info["page_pt"][0]).to_pil().convert("RGB")
    fac = fac.resize(page.size)
    h = 1500
    a = page.copy(); a.thumbnail((10000, h)); b = fac.copy(); b.thumbnail((10000, h))
    side = Image.new("RGB", (a.width + b.width + 20, h), "white"); side.paste(a, (0, 0)); side.paste(b, (a.width + 20, 0))
    side.save(OUT / f"{page_id}.lfl.side.jpg", quality=85)
    overlay = Image.blend(page, fac, 0.5); overlay.thumbnail((10000, h)); overlay.save(OUT / f"{page_id}.lfl.overlay.jpg", quality=85)
    # line-position agreement: for matched lines, |baseline_y| is exact by construction; report x_size stats
    sizes = [o["x_size"] for _, o in pairs if o]
    print("x_size px median", float(np.median(sizes)), "page px", page.size)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), float(sys.argv[3]) if len(sys.argv) > 3 else 1.0)
