"""Safe renderers for reconstructed manuscript pages.

The functions in this module are deliberately independent of Streamlit. They
return strings that the UI can pass to ``st.iframe`` or offer as a download.
Model and user supplied values are always treated as plain text.
"""

from __future__ import annotations

import base64
import html
import unicodedata
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Any, Mapping, Sequence

if TYPE_CHECKING:  # Avoid coupling pure renderers to persistence at runtime.
    from .layout import LayoutBlock, LayoutDocument


_BLOCK_KIND_ALIASES = {
    "header": "page_header",
    "title": "page_header",
    "chapter_header": "page_header",
    "page_header": "page_header",
    "page_number": "page_number",
    "body": "body_paragraph",
    "paragraph": "body_paragraph",
    "body_paragraph": "body_paragraph",
    "body_paragraphs": "body_paragraph",
    "quote": "special_passage",
    "block_quote": "special_passage",
    "drum_verse": "special_passage",
    "poetry": "special_passage",
    "special_passage": "special_passage",
    "special_passages": "special_passage",
    "footnote": "footnote",
    "footnotes": "footnote",
    "overlay": "overlay_fragment",
    "overlay_fragment": "overlay_fragment",
    "reconstructed_overlay_fragment": "overlay_fragment",
    "reconstructed_overlay_fragments": "overlay_fragment",
}

_RASTER_MIME_TYPES = {
    "image/bmp",
    "image/gif",
    "image/jpeg",
    "image/png",
    "image/tiff",
    "image/webp",
}


def _field(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _enum_value(value: Any) -> Any:
    return getattr(value, "value", value)


def _normal_text(value: Any) -> str:
    if value is None:
        return ""
    return unicodedata.normalize("NFC", str(value))


def _kind(block: Any) -> str:
    raw = _enum_value(
        _field(block, "kind", _field(block, "block_type", "body_paragraph"))
    )
    normalized = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
    return _BLOCK_KIND_ALIASES.get(normalized, "body_paragraph")


def _blocks(document: Any) -> list[Any]:
    raw_blocks = _field(document, "blocks", ())
    if raw_blocks is None:
        return []
    blocks = list(raw_blocks)

    def order_key(item: tuple[int, Any]) -> tuple[float, int]:
        index, block = item
        raw_order = _field(block, "order", index)
        try:
            order = float(raw_order)
        except (TypeError, ValueError):
            order = float(index)
        return order, index

    return [block for _, block in sorted(enumerate(blocks), key=order_key)]


def _document_title(document: Any, explicit_title: str | None) -> str:
    if explicit_title is not None:
        return _normal_text(explicit_title).strip() or "Digitized Manuscript"
    for name in ("title", "page_title", "original_name"):
        candidate = _normal_text(_field(document, name, "")).strip()
        if candidate:
            return candidate
    return "Digitized Manuscript"


def _language(document: Any) -> str:
    value = _normal_text(_field(document, "language", "und")).strip()
    if value and len(value) <= 35 and all(
        character.isalnum() or character == "-" for character in value
    ):
        return value
    return "und"


def _escaped_text(value: Any, *, empty: str = "") -> str:
    text = _normal_text(value)
    return html.escape(text if text else empty, quote=True)


def _render_block(block: Any, *, heading_level: int = 1) -> str:
    kind = _kind(block)
    text = _escaped_text(_field(block, "text", ""))
    label = _escaped_text(
        _field(block, "label", _field(block, "marker", "")),
    )
    reconstructed = bool(_field(block, "reconstructed", False))
    needs_review = bool(_field(block, "needs_review", False))
    accepted = bool(_field(block, "accepted", True))
    review_class = " needs-review" if needs_review and not accepted else ""
    reconstruction_class = " reconstructed" if reconstructed else ""

    if kind == "page_header":
        level = 1 if heading_level <= 1 else 2
        return (
            f'<h{level} class="page-header{review_class}">{text}</h{level}>'
        )

    if kind == "page_number":
        return f'<p class="page-number{review_class}">{text}</p>'

    if kind == "special_passage":
        label_html = (
            f'<span class="passage-label">{label}</span>' if label else ""
        )
        return (
            f'<section class="special-passage{review_class}">'
            f"{label_html}<div class=\"block-text\">{text}</div></section>"
        )

    if kind == "overlay_fragment":
        label_html = (
            f'<span class="fragment-label">{label}</span>' if label else ""
        )
        review_message = (
            "Reconstructed · reviewed"
            if accepted
            else "Reconstructed · check this text"
        )
        return (
            f'<aside class="overlay-fragment{review_class}{reconstruction_class}">'
            f'<span class="review-badge">{review_message}</span>'
            f"{label_html}<div class=\"block-text\">{text}</div></aside>"
        )

    return f'<p class="body-paragraph{review_class}">{text}</p>'


def _render_footnotes(blocks: Sequence[Any]) -> str:
    if not blocks:
        return ""
    entries: list[str] = []
    for block in blocks:
        marker = _escaped_text(
            _field(block, "label", _field(block, "marker", ""))
        )
        text = _escaped_text(_field(block, "text", ""))
        needs_review = " needs-review" if _field(block, "needs_review", False) else ""
        marker_html = (
            f'<sup class="footnote-marker">{marker}</sup>' if marker else ""
        )
        entries.append(
            f'<li class="footnote{needs_review}">{marker_html}'
            f'<span class="block-text">{text}</span></li>'
        )
    return (
        '<section class="footnotes" aria-label="Footnotes">'
        '<div class="footnote-rule"></div><ol>'
        f"{''.join(entries)}</ol></section>"
    )


def render_facsimile_html(
    document: "LayoutDocument",
    *,
    title: str | None = None,
    embedded: bool = True,
    dark_frame: bool = False,
    include_unaccepted: bool = False,
) -> str:
    """Return a self-contained, script-free digital book-page document.

    ``embedded`` changes only the outer spacing. Unaccepted reconstructed
    wording is omitted by default so the clean page contains canonical text
    only. The returned value is always a complete HTML document, making the
    same output suitable for a Streamlit component and a formatted HTML
    download.
    """

    page_title = _document_title(document, title)
    language = _language(document)
    all_blocks = [
        block
        for block in _blocks(document)
        if not (
            _kind(block) == "overlay_fragment"
            and bool(_field(block, "reconstructed", False))
            and not bool(_field(block, "accepted", True))
            and not include_unaccepted
        )
    ]
    footnotes = [block for block in all_blocks if _kind(block) == "footnote"]
    flow_blocks = [block for block in all_blocks if _kind(block) != "footnote"]

    flow: list[str] = []
    heading_count = 0
    for block in flow_blocks:
        if _kind(block) == "page_header":
            heading_count += 1
        flow.append(
            _render_block(
                block,
                heading_level=1 if heading_count == 1 else 2,
            )
        )
    if not flow and not footnotes:
        flow.append(
            '<div class="empty-page">No reconstructed text is available yet.</div>'
        )
    flow.append(_render_footnotes(footnotes))

    frame_background = "#171915" if dark_frame else "#F6F6F2"
    frame_padding = "18px" if embedded else "40px 20px"
    escaped_title = html.escape(page_title, quote=True)
    escaped_language = html.escape(language, quote=True)

    return f"""<!doctype html>
<html lang="{escaped_language}" translate="no">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="google" content="notranslate">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
<title>{escaped_title}</title>
<style>
:root {{
  color-scheme: light;
  --paper:#F7F0DC;
  --paper-edge:#DED2B7;
  --ink:#262318;
  --muted:#6F6654;
  --repair:#8B5E18;
  --repair-bg:#FFF1CF;
  --manuscript-serif:"Noto Serif","Charis SIL","Doulos SIL","DejaVu Serif","Arial Unicode MS",Georgia,"Iowan Old Style","Palatino Linotype","Book Antiqua",serif;
}}
* {{ box-sizing:border-box; }}
html,body {{ margin:0; min-height:100%; }}
body {{
  background:{frame_background};
  color:var(--ink);
  padding:{frame_padding};
  font-family:var(--manuscript-serif);
}}
.facsimile-page {{
  width:min(100%,760px);
  min-height:980px;
  margin:0 auto;
  padding:clamp(42px,7vw,78px) clamp(34px,8vw,84px) 58px;
  background:
    radial-gradient(circle at 18% 12%,rgba(255,255,255,.55),transparent 34%),
    linear-gradient(102deg,rgba(125,100,55,.035),transparent 23%,rgba(255,255,255,.16) 70%),
    var(--paper);
  border:1px solid var(--paper-edge);
  border-radius:3px;
  box-shadow:0 20px 48px rgba(22,20,14,.22);
}}
.page-header {{
  color:var(--ink);
  text-align:center;
  text-wrap:balance;
  letter-spacing:.055em;
}}
h1.page-header {{
  margin:0 0 2.15rem;
  font-size:clamp(1.2rem,2.5vw,1.62rem);
  line-height:1.25;
}}
h2.page-header {{
  margin:2rem 0 1rem;
  font-size:clamp(1rem,2vw,1.24rem);
  line-height:1.35;
}}
.body-paragraph,.block-text {{
  white-space:pre-wrap;
  overflow-wrap:anywhere;
}}
.body-paragraph {{
  margin:.2rem 0 .82rem;
  font-size:clamp(1rem,1.65vw,1.12rem);
  line-height:1.62;
  text-align:justify;
  text-indent:1.55em;
  -webkit-hyphens:none;
  hyphens:none;
}}
.special-passage {{
  display:grid;
  grid-template-columns:minmax(2.2rem,auto) 1fr;
  gap:.7rem;
  margin:1rem 0 1.15rem 1.45rem;
  padding:.15rem 0 .15rem 1rem;
  border-left:2px solid #A79A7D;
  font-size:clamp(.98rem,1.6vw,1.08rem);
  font-style:italic;
  line-height:1.58;
}}
.page-number {{
  margin:2.1rem 0 0;
  font-size:.82rem;
  line-height:1.3;
  text-align:center;
}}
.passage-label,.fragment-label {{
  font-style:normal;
  font-weight:700;
  white-space:nowrap;
}}
.overlay-fragment {{
  margin:1rem 0;
  padding:.75rem .9rem;
  border:1px dotted var(--repair);
  border-radius:3px;
  background:var(--repair-bg);
  color:#352918;
  line-height:1.55;
}}
.overlay-fragment .fragment-label {{
  display:inline-block;
  margin-right:.55rem;
}}
.review-badge {{
  display:block;
  width:max-content;
  max-width:100%;
  margin:0 0 .45rem;
  color:var(--repair);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
  font-size:.68rem;
  font-weight:800;
  letter-spacing:.055em;
  text-transform:uppercase;
}}
.needs-review:not(.overlay-fragment) {{
  text-decoration-line:underline;
  text-decoration-style:dotted;
  text-decoration-color:var(--repair);
  text-underline-offset:.18em;
}}
.footnotes {{ margin-top:2.3rem; color:#3F392D; }}
.footnote-rule {{
  width:34%;
  min-width:120px;
  margin-bottom:.8rem;
  border-top:1px solid #766D5C;
}}
.footnotes ol {{
  margin:0;
  padding:0;
  list-style:none;
  font-size:.8rem;
  line-height:1.42;
}}
.footnote {{ display:flex; gap:.42rem; margin:.3rem 0; }}
.footnote-marker {{ min-width:1.15rem; font-weight:700; }}
.empty-page {{
  display:grid;
  min-height:720px;
  place-items:center;
  color:var(--muted);
  font-style:italic;
  text-align:center;
}}
@media (max-width:620px) {{
  body {{ padding:8px; }}
  .facsimile-page {{ min-height:820px; padding:38px 27px 46px; }}
  .special-passage {{ margin-left:.25rem; }}
}}
@media print {{
  @page {{ size:A4; margin:0; }}
  body {{ padding:0; background:white; }}
  .facsimile-page {{
    width:100%; min-height:100vh; border:0; box-shadow:none;
    print-color-adjust:exact; -webkit-print-color-adjust:exact;
  }}
}}
</style>
</head>
<body>
<main class="facsimile-page" aria-label="Digitally reconstructed manuscript page" translate="no">
{''.join(flow)}
</main>
</body>
</html>"""


def facsimile_html_bytes(
    document: "LayoutDocument",
    *,
    title: str | None = None,
) -> bytes:
    """Return a UTF-8 standalone facsimile suitable for download."""

    return render_facsimile_html(
        document,
        title=title,
        embedded=False,
        dark_frame=False,
    ).encode("utf-8")


def render_zoomable_image_html(
    image_bytes: bytes,
    *,
    mime_type: str,
    alt_text: str = "Original manuscript photograph",
    dark_frame: bool = False,
) -> str:
    """Return a self-contained zoom-and-pan viewer for a validated raster image.

    Callers should pass a browser-sized display derivative rather than the
    archival upload.  SVG is intentionally unsupported because it can contain
    active content.
    """

    normalized_mime = mime_type.strip().lower()
    if normalized_mime not in _RASTER_MIME_TYPES:
        raise ValueError("Only safe raster image formats can be displayed.")
    if not image_bytes:
        raise ValueError("The image is empty.")

    encoded = base64.b64encode(image_bytes).decode("ascii")
    escaped_alt = html.escape(_normal_text(alt_text), quote=True)
    frame_background = "#171915" if dark_frame else "#ECEDE7"
    toolbar_background = "#22251F" if dark_frame else "#FFFFFF"
    toolbar_text = "#F2F3ED" if dark_frame else "#20221E"
    toolbar_border = "#464836" if dark_frame else "#D8DAD2"

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Original manuscript image</title>
<style>
* {{ box-sizing:border-box; }}
html,body {{ width:100%; height:100%; margin:0; overflow:hidden; }}
body {{
  display:grid;
  grid-template-rows:auto 1fr;
  background:{frame_background};
  color:{toolbar_text};
  font:14px/1.4 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
}}
.toolbar {{
  z-index:2;
  display:flex;
  align-items:center;
  gap:.4rem;
  min-height:48px;
  padding:.45rem .6rem;
  background:{toolbar_background};
  border-bottom:1px solid {toolbar_border};
}}
button {{
  min-width:38px;
  min-height:34px;
  padding:.35rem .65rem;
  border:1px solid {toolbar_border};
  border-radius:6px;
  background:{toolbar_background};
  color:{toolbar_text};
  font:inherit;
  font-weight:700;
  cursor:pointer;
}}
button:hover {{ border-color:#A6AC80; }}
button:focus-visible {{ outline:3px solid #A6AC80; outline-offset:1px; }}
.zoom-status {{ margin-left:auto; color:{toolbar_text}; opacity:.75; }}
.viewport {{
  position:relative;
  overflow:hidden;
  touch-action:none;
  cursor:grab;
  user-select:none;
}}
.viewport.dragging {{ cursor:grabbing; }}
img {{
  position:absolute;
  inset:0;
  width:100%;
  height:100%;
  object-fit:contain;
  transform-origin:center center;
  will-change:transform;
  pointer-events:none;
}}
</style>
</head>
<body>
<div class="toolbar" aria-label="Image controls">
  <button id="zoom-out" type="button" aria-label="Zoom out">−</button>
  <button id="zoom-in" type="button" aria-label="Zoom in">+</button>
  <button id="reset" type="button">Reset</button>
  <span class="zoom-status" id="zoom-status" aria-live="polite">100%</span>
</div>
<div class="viewport" id="viewport" aria-label="Zoomable original manuscript image">
  <img id="page-image" draggable="false"
       src="data:{normalized_mime};base64,{encoded}" alt="{escaped_alt}">
</div>
<script>
(() => {{
  "use strict";
  const viewport = document.getElementById("viewport");
  const image = document.getElementById("page-image");
  const status = document.getElementById("zoom-status");
  let scale = 1;
  let offsetX = 0;
  let offsetY = 0;
  let startX = 0;
  let startY = 0;
  let dragging = false;

  function render() {{
    image.style.transform =
      `translate(${{offsetX}}px, ${{offsetY}}px) scale(${{scale}})`;
    status.textContent = `${{Math.round(scale * 100)}}%`;
  }}
  function setScale(nextScale) {{
    scale = Math.min(5, Math.max(1, nextScale));
    if (scale === 1) {{
      offsetX = 0;
      offsetY = 0;
    }}
    render();
  }}
  document.getElementById("zoom-in").addEventListener("click", () => {{
    setScale(scale * 1.25);
  }});
  document.getElementById("zoom-out").addEventListener("click", () => {{
    setScale(scale / 1.25);
  }});
  document.getElementById("reset").addEventListener("click", () => {{
    scale = 1;
    offsetX = 0;
    offsetY = 0;
    render();
  }});
  viewport.addEventListener("wheel", (event) => {{
    event.preventDefault();
    setScale(scale * (event.deltaY < 0 ? 1.12 : 1 / 1.12));
  }}, {{ passive:false }});
  viewport.addEventListener("pointerdown", (event) => {{
    if (scale <= 1) return;
    dragging = true;
    startX = event.clientX - offsetX;
    startY = event.clientY - offsetY;
    viewport.classList.add("dragging");
    viewport.setPointerCapture(event.pointerId);
  }});
  viewport.addEventListener("pointermove", (event) => {{
    if (!dragging) return;
    offsetX = event.clientX - startX;
    offsetY = event.clientY - startY;
    render();
  }});
  function stopDragging(event) {{
    dragging = false;
    viewport.classList.remove("dragging");
    if (viewport.hasPointerCapture(event.pointerId)) {{
      viewport.releasePointerCapture(event.pointerId);
    }}
  }}
  viewport.addEventListener("pointerup", stopDragging);
  viewport.addEventListener("pointercancel", stopDragging);
  render();
}})();
</script>
</body>
</html>"""


def render_character_diff_html(
    baseline: str,
    current: str,
    *,
    baseline_label: str = "First extraction",
    current_label: str = "Current text",
    dark_mode: bool = False,
) -> str:
    """Return an escaped, side-by-side character-level diff fragment."""

    baseline = _normal_text(baseline)
    current = _normal_text(current)
    matcher = SequenceMatcher(None, baseline, current, autojunk=False)
    left: list[str] = []
    right: list[str] = []

    for tag, left_start, left_end, right_start, right_end in matcher.get_opcodes():
        left_text = html.escape(baseline[left_start:left_end], quote=True)
        right_text = html.escape(current[right_start:right_end], quote=True)
        if tag == "equal":
            left.append(f'<span class="same">{left_text}</span>')
            right.append(f'<span class="same">{right_text}</span>')
        elif tag == "delete":
            left.append(f'<del class="removed">{left_text}</del>')
        elif tag == "insert":
            right.append(f'<ins class="added">{right_text}</ins>')
        else:
            left.append(f'<del class="removed">{left_text}</del>')
            right.append(f'<ins class="added">{right_text}</ins>')

    left_content = "".join(left) or '<span class="empty">No text</span>'
    right_content = "".join(right) or '<span class="empty">No text</span>'
    escaped_left_label = html.escape(_normal_text(baseline_label), quote=True)
    escaped_right_label = html.escape(_normal_text(current_label), quote=True)

    # Taken from the one palette rather than copied out of it. These four
    # were hand-duplicated here and the two diff colours below were not
    # duplicated at all — they were fixed light pastels, so the pane went
    # dark around them and left pale pink and pale green chips glowing on
    # it. A second copy of a palette only stays right until one of them
    # changes.
    from mdcs.styles import palette

    colors = palette(dark_mode)
    surface = colors["surface"]
    text_color = colors["text"]
    muted = colors["muted"]
    border = colors["border"]
    removed_tint = colors["danger_tint"]
    removed_rule = colors["danger"]
    added_tint = colors["success_tint"]
    added_rule = colors["success"]

    return f"""
<style>
.mdcs-character-diff {{
  display:grid;
  grid-template-columns:minmax(0,1fr) minmax(0,1fr);
  gap:14px;
  color:{text_color};
  font:15px/1.65 "Noto Serif","Charis SIL","Doulos SIL","DejaVu Serif",
    "Arial Unicode MS",-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
}}
.mdcs-diff-pane {{
  min-height:180px;
  max-height:520px;
  overflow:auto;
  padding:14px 16px;
  border:1px solid {border};
  border-radius:10px;
  background:{surface};
}}
.mdcs-diff-label {{
  display:block;
  margin-bottom:9px;
  color:{muted};
  font-size:.72rem;
  font-weight:800;
  letter-spacing:.075em;
  text-transform:uppercase;
}}
.mdcs-diff-text {{
  white-space:pre-wrap;
  overflow-wrap:anywhere;
}}
.mdcs-character-diff .removed {{
  border-radius:3px;
  background:{removed_tint};
  color:{text_color};
  text-decoration-color:{removed_rule};
}}
.mdcs-character-diff .added {{
  border-radius:3px;
  background:{added_tint};
  color:{text_color};
  text-decoration:none;
  border-bottom:2px solid {added_rule};
}}
.mdcs-character-diff .empty {{ color:{muted}; font-style:italic; }}
@media (max-width:700px) {{
  .mdcs-character-diff {{ grid-template-columns:1fr; }}
}}
</style>
<div class="mdcs-character-diff" translate="no">
  <section class="mdcs-diff-pane" aria-label="{escaped_left_label}">
    <span class="mdcs-diff-label">{escaped_left_label}</span>
    <div class="mdcs-diff-text">{left_content}</div>
  </section>
  <section class="mdcs-diff-pane" aria-label="{escaped_right_label}">
    <span class="mdcs-diff-label">{escaped_right_label}</span>
    <div class="mdcs-diff-text">{right_content}</div>
  </section>
</div>"""


def _escape_markdown(value: Any) -> str:
    text = _normal_text(value)
    replacements = {
        "\\": r"\\",
        "`": r"\`",
        "*": r"\*",
        "_": r"\_",
        "[": r"\[",
        "]": r"\]",
        "<": "&lt;",
        ">": "&gt;",
        "&": "&amp;",
    }
    return "".join(replacements.get(character, character) for character in text)


def _quote_markdown(text: str) -> str:
    lines = text.splitlines() or [""]
    return "\n".join(f"> {line}" if line else ">" for line in lines)


def layout_to_markdown(
    document: "LayoutDocument",
    *,
    title: str | None = None,
    include_unaccepted: bool = False,
) -> str:
    """Render a structured page as safe, clean Markdown.

    Reconstructed fragments remain explicitly labelled so inferred wording
    cannot be mistaken for confirmed transcription.
    """

    pieces: list[str] = []
    if title is not None:
        resolved_title = _document_title(document, title)
        pieces.append(f"# {_escape_markdown(resolved_title)}")

    all_blocks = _blocks(document)
    footnotes = [block for block in all_blocks if _kind(block) == "footnote"]
    flow_blocks = [block for block in all_blocks if _kind(block) != "footnote"]
    heading_count = 0

    for block in flow_blocks:
        kind = _kind(block)
        if (
            kind == "overlay_fragment"
            and bool(_field(block, "reconstructed", False))
            and not bool(_field(block, "accepted", True))
            and not include_unaccepted
        ):
            continue
        text = _escape_markdown(_field(block, "text", "")).strip()
        label = _escape_markdown(
            _field(block, "label", _field(block, "marker", ""))
        ).strip()

        if kind == "page_header":
            heading_count += 1
            level = "#" if title is None and heading_count == 1 else "##"
            pieces.append(f"{level} {text}".rstrip())
        elif kind == "page_number":
            pieces.append(text)
        elif kind == "special_passage":
            prefix = f"**{label}** " if label else ""
            pieces.append(_quote_markdown(f"{prefix}{text}".rstrip()))
        elif kind == "overlay_fragment":
            prefix = "Reconstructed fragment — review needed"
            if label:
                prefix = f"{prefix} ({label})"
            pieces.append(
                _quote_markdown(f"**{prefix}:** {text}".rstrip())
            )
        elif text:
            pieces.append(text)

    if footnotes:
        pieces.append("---")
        for block in footnotes:
            marker = _escape_markdown(
                _field(block, "label", _field(block, "marker", ""))
            ).strip()
            text = _escape_markdown(_field(block, "text", "")).strip()
            prefix = f"**{marker}** " if marker else ""
            pieces.append(f"{prefix}{text}".rstrip())

    result = "\n\n".join(piece for piece in pieces if piece.strip()).strip()
    return f"{result}\n" if result else ""


def markdown_bytes(
    document: "LayoutDocument",
    *,
    title: str | None = None,
    include_unaccepted: bool = False,
) -> bytes:
    """Return a UTF-8 Markdown download."""

    return layout_to_markdown(
        document,
        title=title,
        include_unaccepted=include_unaccepted,
    ).encode("utf-8")
