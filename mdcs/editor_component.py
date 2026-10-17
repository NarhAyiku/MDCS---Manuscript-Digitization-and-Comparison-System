"""Local structured editor used by the Import & Review studio.

The component registration strings are trusted application code. Manuscript
content is passed separately as JSON data and is inserted into the browser DOM
with ``textContent``/``value`` only. The canonical source remains a validated
``LayoutDocument``; the browser sends one complete, atomic submission when the
reviewer presses Save.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from typing import Any

import streamlit as st

from mdcs.layout import (
    BlockKind,
    LayoutBlock,
    LayoutDocument,
    apply_document_edits,
    document_fingerprint,
    join_printed_lines,
    printed_lines,
)


MAX_BLOCK_CHARACTERS = 250_000
MAX_LABEL_CHARACTERS = 500
MAX_DOCUMENT_CHARACTERS = 2_000_000
ALLOWED_EDITABLE_KINDS: tuple[BlockKind, ...] = (
    "page_header",
    "page_number",
    "body_paragraph",
    "special_passage",
    "footnote",
)


_EDITOR_HTML = """
<section id="mdcs-studio-root" aria-label="Source-faithful manuscript editor" translate="no"></section>
"""


_EDITOR_CSS = """
:host {
  display:block;
  width:100%;
  color-scheme:light;
}
* {
  box-sizing:border-box;
}
button, select, input {
  font:inherit;
}
.studio {
  --brand:#464836;
  --panel:#FFFFFF;
  --toolbar:#F2F2ED;
  --paper:#FCFCF8;
  --text:#24251F;
  --muted:#6C7066;
  --border:#D9DBD2;
  --focus:#7F875E;
  --warning:#9A671B;
  --warning-bg:#FFF5DB;
  --verified:#2E6A45;
  --danger:#A5423A;
  --manuscript-serif:"Noto Serif","Charis SIL","Doulos SIL","DejaVu Serif","Arial Unicode MS",Georgia,"Iowan Old Style","Palatino Linotype",serif;
  --manuscript-sans:"Noto Sans","DejaVu Sans","Arial Unicode MS",-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
  width:100%;
  overflow:hidden;
  container-type:inline-size;
  border:1px solid var(--border);
  border-radius:22px;
  background:var(--panel);
  color:var(--text);
  box-shadow:0 18px 52px rgba(32,34,30,.10);
}
.studio.dark {
  color-scheme:dark;
  --panel:#20221E;
  --toolbar:#292B26;
  --paper:#20221E;
  --text:#F1F2EC;
  --muted:#B6B9AE;
  --border:#41443B;
  --focus:#AAB385;
  --warning:#E1B86F;
  --warning-bg:#3A3120;
  --verified:#8BC49A;
  --danger:#ED9690;
  box-shadow:0 20px 58px rgba(0,0,0,.24);
}
.studio-header {
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:18px;
  padding:18px 22px;
  border-bottom:1px solid var(--border);
  background:var(--panel);
}
.studio-heading {
  min-width:0;
}
.studio-title {
  margin:0;
  overflow:hidden;
  color:var(--text);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
  font-size:1.02rem;
  font-weight:700;
  text-overflow:ellipsis;
  white-space:nowrap;
}
.studio-file {
  display:block;
  margin-top:3px;
  overflow:hidden;
  color:var(--muted);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
  font-size:.76rem;
  text-overflow:ellipsis;
  white-space:nowrap;
}
.header-actions {
  display:flex;
  flex:0 0 auto;
  align-items:center;
  gap:8px;
}
.studio button,
.studio select {
  min-height:38px;
  border:1px solid var(--border);
  border-radius:10px;
  background:transparent;
  color:var(--text);
}
.studio button {
  display:inline-flex;
  align-items:center;
  justify-content:center;
  gap:6px;
  padding:7px 11px;
  cursor:pointer;
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
  font-size:.79rem;
  font-weight:650;
}
.studio button:hover {
  background:var(--toolbar);
}
.studio button:focus-visible,
.studio select:focus-visible,
.studio input:focus-visible,
.editable:focus-visible {
  outline:3px solid var(--focus);
  outline-offset:2px;
}
.studio button.primary {
  border-color:var(--brand);
  background:var(--brand);
  color:#FFFFFF;
}
.studio button.primary:hover {
  background:#5A5D48;
}
.studio button[disabled] {
  cursor:not-allowed;
  opacity:.55;
}
.editor-toolbar {
  display:flex;
  align-items:center;
  gap:8px;
  min-height:56px;
  padding:9px 22px;
  border-bottom:1px solid var(--border);
  background:var(--toolbar);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
}
.editor-toolbar select {
  min-width:148px;
  padding:6px 34px 6px 10px;
  background:var(--panel);
  font-size:.8rem;
}
.type-control {
  display:block;
}
.toolbar-divider {
  align-self:stretch;
  width:1px;
  margin:2px 4px;
  background:var(--border);
}
.character-palette {
  display:flex;
  align-items:center;
  flex-wrap:wrap;
  gap:4px;
}
.character-palette button {
  min-width:36px;
  padding:5px 7px;
  font-family:var(--manuscript-serif);
  font-size:1rem;
}
.toolbar-spacer {
  flex:1;
}
.reset-button {
  white-space:nowrap;
}
.status-strip {
  display:flex;
  align-items:center;
  gap:8px;
  min-height:39px;
  padding:7px 24px;
  border-bottom:1px solid var(--border);
  background:var(--panel);
  color:var(--muted);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
  font-size:.75rem;
}
.status-dot {
  width:8px;
  height:8px;
  flex:0 0 auto;
  border-radius:999px;
  background:var(--verified);
  box-shadow:0 0 0 3px color-mix(in srgb,var(--verified) 16%,transparent);
}
.status-strip.dirty {
  color:var(--warning);
}
.status-strip.dirty .status-dot {
  background:var(--warning);
  box-shadow:0 0 0 3px color-mix(in srgb,var(--warning) 16%,transparent);
}
.document-scroll {
  max-height:850px;
  overflow:auto;
  overscroll-behavior:contain;
  background:var(--paper);
  scrollbar-color:var(--border) transparent;
}
.document-page {
  width:min(100%,990px);
  min-height:820px;
  margin:0 auto;
  padding:clamp(42px,6vw,76px) clamp(34px,7vw,86px) 74px;
  /* The page is set as the finished page is: the book's serif face, the
     printed lines kept, the fragments printed in italic or bold shown
     so, so what is edited here is what the finished page shows. */
  font-family:"Liberation Serif","Times New Roman",Times,var(--manuscript-serif);
}
.lines {
  display:block;
}
.line.editable {
  min-height:1.25em;
  margin:0;
  padding:1px 3px;
  border-radius:3px;
  line-height:1.34;
  text-align:justify;
  text-align-last:justify;
  white-space:pre-wrap;
}
.line.editable[data-last="true"] {
  text-align-last:left;
}
.block-shell[data-indent="yes"] .line.editable:first-child {
  padding-left:1.5em;
}
.block-shell[data-indent="yes"] .editable:not(.line) {
  text-indent:1.5em;
}
.block-shell[data-align="center"] .editable {
  text-align:center;
  text-align-last:center;
}
.block-shell[data-align="right"] .editable {
  text-align:right;
  text-align-last:right;
}
.block-shell[data-align="left"] .editable {
  text-align:left;
  text-align-last:left;
}
.editable i {
  font-style:italic;
}
.editable b {
  font-weight:700;
}
.block-shell {
  position:relative;
  margin:0 0 7px;
  border-radius:8px;
}
.block-shell:hover {
  background:color-mix(in srgb,var(--toolbar) 52%,transparent);
}
.block-shell.active {
  background:color-mix(in srgb,var(--toolbar) 72%,transparent);
}
.editable {
  min-height:1.55em;
  padding:5px 7px;
  border:1px solid transparent;
  border-radius:7px;
  color:var(--text);
  caret-color:var(--focus);
  outline:none;
  white-space:pre-wrap;
  overflow-wrap:anywhere;
}
.editable:hover {
  border-color:color-mix(in srgb,var(--border) 70%,transparent);
}
.editable:focus {
  border-color:var(--focus);
  background:var(--panel);
}
.block-shell[data-kind="page_header"] {
  margin:0 0 12px;
}
.block-shell[data-kind="page_header"] .editable {
  font-family:inherit;
  font-size:clamp(1.04rem,1.7vw,1.14rem);
  font-weight:700;
  line-height:1.3;
  text-align:left;
  text-align-last:left;
}
.block-shell[data-kind="page_number"] {
  margin-top:22px;
}
.block-shell[data-kind="page_number"] .editable {
  font-family:var(--manuscript-serif);
  font-size:.84rem;
  line-height:1.4;
  text-align:center;
}
.block-shell[data-kind="body_paragraph"] .editable {
  font-family:inherit;
  font-size:clamp(1rem,1.6vw,1.08rem);
  line-height:1.34;
  text-align:justify;
}
.block-shell[data-kind="special_passage"] {
  margin:8px 0 10px 27px;
  padding-left:13px;
  border-left:2px solid var(--border);
}
.block-shell[data-kind="special_passage"] .editable {
  font-family:inherit;
  font-size:clamp(.98rem,1.55vw,1.05rem);
  line-height:1.34;
}
.block-shell[data-kind="footnote"] {
  margin-top:10px;
  padding-top:10px;
  border-top:1px solid var(--border);
}
.block-shell[data-kind="footnote"] .editable {
  font-family:inherit;
  font-size:.86rem;
  line-height:1.3;
  text-align:justify;
}
.block-shell[data-kind="overlay_fragment"] {
  margin:13px 0;
  padding:10px;
  border:1px dashed var(--warning);
  background:var(--warning-bg);
}
.block-label {
  width:min(190px,42%);
  min-height:31px;
  margin:0 7px 2px;
  padding:5px 8px;
  border:0;
  border-bottom:1px solid var(--border);
  border-radius:0;
  background:transparent;
  color:var(--text);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
  font-size:.76rem;
  font-weight:700;
}
.block-label[hidden] {
  display:none;
}
.block-meta {
  display:flex;
  align-items:center;
  flex-wrap:wrap;
  gap:6px;
  padding:3px 7px 5px;
  color:var(--muted);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
  font-size:.69rem;
}
.verification {
  display:inline-flex;
  align-items:center;
  gap:4px;
  padding:2px 7px;
  border:1px solid var(--border);
  border-radius:999px;
}
.verification.confirmed {
  color:var(--verified);
}
.verification.disputed,
.verification.unclear,
.verification.cropped_or_missing {
  color:var(--warning);
}
.repair-choice {
  display:flex;
  align-items:center;
  gap:7px;
  color:var(--warning);
}
.repair-choice input {
  width:16px;
  height:16px;
  accent-color:var(--brand);
}
.proposal {
  margin:7px 7px 12px;
  padding:10px 12px;
  border:1px solid var(--border);
  border-radius:10px;
  background:var(--toolbar);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
}
.proposal-title {
  margin:0 0 4px;
  color:var(--warning);
  font-size:.72rem;
  font-weight:800;
  letter-spacing:.04em;
  text-transform:uppercase;
}
.proposal-text {
  margin:0 0 7px;
  color:var(--text);
  font-family:var(--manuscript-serif);
  font-size:.88rem;
  line-height:1.5;
  white-space:pre-wrap;
}
.proposal-note {
  margin:0 0 8px;
  color:var(--muted);
  font-size:.72rem;
  line-height:1.4;
}
.proposal button {
  min-height:32px;
  padding:5px 9px;
  font-size:.72rem;
}
.empty-editor {
  display:grid;
  min-height:650px;
  place-items:center;
  padding:44px;
  color:var(--muted);
  text-align:center;
}
.sr-only {
  position:absolute;
  width:1px;
  height:1px;
  padding:0;
  margin:-1px;
  overflow:hidden;
  clip:rect(0,0,0,0);
  white-space:nowrap;
  border:0;
}
@media (max-width:760px) {
  .studio {
    border-radius:15px;
  }
  .studio-header {
    align-items:flex-start;
    flex-direction:column;
    padding:15px;
  }
  .header-actions {
    width:100%;
    flex-wrap:wrap;
  }
  .header-actions button {
    flex:1;
    min-width:92px;
  }
  .editor-toolbar {
    flex-wrap:wrap;
    padding:9px 14px;
  }
  .editor-toolbar select {
    flex:1;
  }
  .toolbar-spacer,
  .toolbar-divider {
    display:none;
  }
  .reset-button {
    flex:1;
  }
  .document-scroll {
    max-height:none;
    overflow:visible;
  }
  .document-page {
    min-height:620px;
    padding:38px 18px 50px;
  }
  .block-shell[data-kind="special_passage"] {
    margin-left:8px;
  }
}
@container (max-width:740px) {
  .editor-toolbar {
    flex-wrap:wrap;
  }
  .type-control {
    flex:1;
    min-width:190px;
  }
  .type-control select {
    width:100%;
  }
  .toolbar-divider,
  .toolbar-spacer {
    display:none;
  }
  .character-palette {
    order:3;
    flex:1 0 100%;
  }
  .reset-button {
    margin-left:auto;
  }
}
"""


_EDITOR_JS = """
export default function(component) {
  const data = component.data || {};
  const parent = component.parentElement;
  const root = parent.querySelector("#mdcs-studio-root");
  if (!root) {
    return;
  }

  const existing = root.__mdcsEditorState;
  if (existing && existing.revision === data.sourceRevision) {
    existing.studio.classList.toggle("dark", Boolean(data.darkMode));
    return;
  }

  function element(tag, className, text) {
    const item = document.createElement(tag);
    if (className) {
      item.className = className;
    }
    if (text !== undefined && text !== null) {
      item.textContent = String(text);
    }
    return item;
  }

  function makeButton(label, className, title) {
    const button = element("button", className || "", label);
    button.type = "button";
    if (title) {
      button.title = title;
      button.setAttribute("aria-label", title);
    }
    return button;
  }

  root.replaceChildren();
  const studio = element("div", "studio");
  studio.classList.toggle("dark", Boolean(data.darkMode));
  studio.setAttribute("translate", "no");
  root.appendChild(studio);

  const state = {
    revision: data.sourceRevision,
    studio: studio,
    nodes: new Map(),
    activeId: null,
    activeEditable: null,
    dirty: Boolean(data.serverDirty),
    draftTimer: null,
  };
  root.__mdcsEditorState = state;

  const header = element("header", "studio-header");
  const heading = element("div", "studio-heading");
  heading.appendChild(element("h2", "studio-title", "Manuscript Transcription"));
  heading.appendChild(element("span", "studio-file", data.pageName || ""));
  header.appendChild(heading);

  const headerActions = element("div", "header-actions");
  const compareButton = makeButton("Compare", "", "Compare with the first extraction");
  const exportButton = makeButton("Export", "", "Open manuscript downloads");
  const saveButton = makeButton("Save Corrections", "primary", "Save all corrections locally");
  headerActions.append(compareButton, exportButton, saveButton);
  header.appendChild(headerActions);
  studio.appendChild(header);

  const toolbar = element("div", "editor-toolbar");
  toolbar.setAttribute("role", "toolbar");
  toolbar.setAttribute("aria-label", "Document editing tools");

  const typeLabel = element("label", "type-control");
  typeLabel.appendChild(element("span", "sr-only", "Selected section type"));
  const typeSelect = document.createElement("select");
  typeSelect.title = "Change selected section type";
  const kindLabels = {
    page_header: "Heading",
    page_number: "Printed page number",
    body_paragraph: "Normal text",
    special_passage: "Passage or quotation",
    footnote: "Footnote",
  };
  Object.entries(kindLabels).forEach(function(entry) {
    const option = element("option", "", entry[1]);
    option.value = entry[0];
    typeSelect.appendChild(option);
  });
  typeLabel.appendChild(typeSelect);
  toolbar.appendChild(typeLabel);
  toolbar.appendChild(element("span", "toolbar-divider"));

  const palette = element("div", "character-palette");
  palette.setAttribute("aria-label", "Ghanaian-language and phonetic characters");
  const characters = [
    ["Ɔ", "Ɔ"], ["ɔ", "ɔ"], ["Ɛ", "Ɛ"], ["ɛ", "ɛ"],
    ["Ɖ", "Ɖ"], ["ɖ", "ɖ"], ["Ƒ", "Ƒ"], ["ƒ", "ƒ"],
    ["Ɣ", "Ɣ"], ["ɣ", "ɣ"], ["Ŋ", "Ŋ"], ["ŋ", "ŋ"],
    ["Ɲ", "Ɲ"], ["ɲ", "ɲ"], ["Ɛ́", "Ɛ́"], ["ɔ́", "ɔ́"],
    ["◌́", "\u0301"], ["◌̀", "\u0300"], ["◌̃", "\u0303"],
  ];
  characters.forEach(function(entry) {
    const label = entry[0];
    const character = entry[1];
    const button = makeButton(label, "", "Insert " + label);
    button.dataset.character = character;
    palette.appendChild(button);
  });
  toolbar.appendChild(palette);
  toolbar.appendChild(element("span", "toolbar-spacer"));
  const resetButton = makeButton("Revert draft", "reset-button", "Return this editor to the last saved text");
  toolbar.appendChild(resetButton);
  studio.appendChild(toolbar);

  const status = element("div", "status-strip");
  const statusDot = element("span", "status-dot");
  const statusText = element("span", "status-text");
  status.append(statusDot, statusText);
  studio.appendChild(status);

  function updateStatus(message) {
    status.classList.toggle("dirty", state.dirty);
    if (message) {
      statusText.textContent = message;
    } else if (state.dirty) {
      statusText.textContent = "Draft changes are not saved yet";
    } else {
      statusText.textContent = "All changes saved locally";
    }
  }

  function setActive(blockId) {
    state.activeId = blockId;
    state.nodes.forEach(function(value, key) {
      value.shell.classList.toggle("active", key === blockId);
    });
    const active = state.nodes.get(blockId);
    if (active && active.kind !== "overlay_fragment") {
      typeSelect.disabled = false;
      typeSelect.value = active.kind;
    } else {
      typeSelect.disabled = true;
    }
  }

  function markDirty() {
    state.dirty = true;
    updateStatus();
    if (state.draftTimer) {
      clearTimeout(state.draftTimer);
    }
    state.draftTimer = setTimeout(syncDraft, 450);
  }

  function labelApplies(kind) {
    return kind === "special_passage" || kind === "footnote" || kind === "overlay_fragment";
  }

  function applyKind(node, kind) {
    node.kind = kind;
    node.shell.dataset.kind = kind;
    node.label.hidden = !labelApplies(kind);
    if (kind === "footnote") {
      node.label.placeholder = "Footnote number";
    } else {
      node.label.placeholder = "Label (optional)";
    }
  }

  function joinPrintedLines(lines) {
    // The same rule as mdcs.layout.join_printed_lines: a wrap becomes a
    // space; a hyphen at a line's end before a lower-case start is a
    // broken word, joined back without it.
    let text = "";
    lines.forEach(function(raw) {
      const piece = String(raw || "").trim();
      if (!piece) {
        return;
      }
      if (!text) {
        text = piece;
      } else if (/[-\\u2010\\u00ad]$/.test(text) && /^[a-z\\u00df-\\u00ff\\u0250-\\u02af]/.test(piece)) {
        text = text.slice(0, -1) + piece;
      } else {
        text = text + " " + piece;
      }
    });
    return text;
  }

  function renderRuns(target, text, emphasis, isLine) {
    // The fragments printed in italic or bold, shown so. Every piece is
    // a text node or an <i>/<b> made with createElement; no markup from
    // the page ever reaches innerHTML.
    while (target.firstChild) {
      target.removeChild(target.firstChild);
    }
    const spans = Array.isArray(emphasis) ? emphasis : [];
    let cursor = 0;
    const pieces = [];
    spans.forEach(function(span) {
      const fragment = String(span.text || "").replace(/\\s+/g, " ").trim();
      if (!fragment) {
        return;
      }
      let found = null;
      const whole = text.indexOf(fragment, cursor);
      if (whole >= 0) {
        found = [whole, whole + fragment.length];
      } else if (isLine) {
        // A fragment that wrapped: the longest run of it that ends this
        // line, or the longest that opens it.
        const breaks = [];
        for (let i = 1; i < fragment.length; i += 1) {
          if (fragment[i] === " " || (/[-\\u2010]/.test(fragment[i - 1]) && i > 1)) {
            breaks.push(i);
          }
        }
        breaks.sort(function(a, b) { return b - a; });
        for (const at of breaks) {
          const head = fragment.slice(0, at).trim();
          const tail = fragment.slice(at).trim();
          const endsHere = head && text.trimEnd().endsWith(head);
          const opensHere = tail && text.trimStart().startsWith(tail);
          if (endsHere) {
            const start = text.lastIndexOf(head);
            found = [start, start + head.length];
            break;
          }
          if (opensHere) {
            const start = text.indexOf(tail);
            found = [start, start + tail.length];
            break;
          }
        }
      }
      if (!found || found[0] < cursor) {
        return;
      }
      if (found[0] > cursor) {
        pieces.push({text: text.slice(cursor, found[0]), style: ""});
      }
      pieces.push({text: text.slice(found[0], found[1]), style: String(span.style || "")});
      cursor = found[1];
    });
    if (cursor < text.length) {
      pieces.push({text: text.slice(cursor), style: ""});
    }
    if (pieces.length === 0) {
      target.appendChild(document.createTextNode(text));
      return;
    }
    pieces.forEach(function(piece) {
      let holder = null;
      if (piece.style === "bold_italic") {
        holder = document.createElement("b");
        const inner = document.createElement("i");
        inner.textContent = piece.text;
        holder.appendChild(inner);
      } else if (piece.style === "bold") {
        holder = document.createElement("b");
        holder.textContent = piece.text;
      } else if (piece.style === "italic") {
        holder = document.createElement("i");
        holder.textContent = piece.text;
      }
      target.appendChild(holder || document.createTextNode(piece.text));
    });
  }

  function keepPastePlain(event, editable, isLine) {
    event.preventDefault();
    const clipboard = event.clipboardData;
    let value = clipboard ? clipboard.getData("text/plain") : "";
    if (isLine) {
      value = value.replace(/\\s*\\n\\s*/g, " ");
    }
    const selection = document.getSelection();
    if (selection && selection.rangeCount > 0) {
      const range = selection.getRangeAt(0);
      if (editable.contains(range.commonAncestorContainer)) {
        range.deleteContents();
        const textNode = document.createTextNode(value);
        range.insertNode(textNode);
        range.setStartAfter(textNode);
        range.collapse(true);
        selection.removeAllRanges();
        selection.addRange(range);
      } else {
        editable.appendChild(document.createTextNode(value));
      }
    } else {
      editable.appendChild(document.createTextNode(value));
    }
    editable.dispatchEvent(new Event("input", {bubbles:true}));
  }

  function insertAtCaret(editable, value) {
    editable.focus();
    const selection = document.getSelection();
    if (selection && selection.rangeCount > 0) {
      const range = selection.getRangeAt(0);
      if (editable.contains(range.commonAncestorContainer)) {
        range.deleteContents();
        const textNode = document.createTextNode(value);
        range.insertNode(textNode);
        range.setStartAfter(textNode);
        range.collapse(true);
        selection.removeAllRanges();
        selection.addRange(range);
      } else {
        editable.appendChild(document.createTextNode(value));
      }
    } else {
      editable.appendChild(document.createTextNode(value));
    }
    editable.dispatchEvent(new Event("input", {bubbles:true}));
  }

  const scroll = element("div", "document-scroll");
  const page = element("article", "document-page");
  page.setAttribute("aria-label", "Editable reconstructed page");
  scroll.appendChild(page);
  studio.appendChild(scroll);

  const blocks = Array.isArray(data.blocks) ? data.blocks : [];
  if (blocks.length === 0) {
    page.appendChild(element("div", "empty-editor", "No reconstructed text is available yet. Read the page with AI first."));
  }

  blocks.forEach(function(block) {
    const shell = element("section", "block-shell");
    shell.dataset.blockId = String(block.id);
    shell.dataset.kind = String(block.kind);

    const label = document.createElement("input");
    label.className = "block-label";
    label.type = "text";
    label.maxLength = 500;
    label.value = block.label || "";
    label.hidden = !labelApplies(block.kind);
    label.spellcheck = false;
    label.setAttribute("spellcheck", "false");
    label.setAttribute("autocorrect", "off");
    label.setAttribute("autocapitalize", "off");
    label.setAttribute("autocomplete", "off");
    label.setAttribute("translate", "no");
    label.setAttribute("writingsuggestions", "false");
    label.setAttribute("data-gramm", "false");
    label.setAttribute("data-gramm_editor", "false");
    label.lang = "und";
    label.setAttribute("aria-label", "Section label or footnote number");
    label.oninput = markDirty;
    label.onblur = function(event) {
      if (!studio.contains(event.relatedTarget)) {
        syncDraft();
      }
    };
    shell.appendChild(label);

    shell.dataset.align = String(block.alignment || "");
    shell.dataset.indent = block.firstLineIndent ? "yes" : "no";
    const emphasis = Array.isArray(block.emphasis) ? block.emphasis : [];

    function prepareEditable(editable, isLine) {
      editable.contentEditable = "plaintext-only";
      editable.spellcheck = false;
      editable.setAttribute("spellcheck", "false");
      editable.setAttribute("autocorrect", "off");
      editable.setAttribute("autocapitalize", "off");
      editable.setAttribute("autocomplete", "off");
      editable.setAttribute("translate", "no");
      editable.setAttribute("writingsuggestions", "false");
      editable.setAttribute("data-gramm", "false");
      editable.setAttribute("data-gramm_editor", "false");
      editable.lang = "und";
      editable.setAttribute("role", "textbox");
      editable.setAttribute("aria-multiline", isLine ? "false" : "true");
      editable.setAttribute("aria-label", block.displayName || "Manuscript section");
      editable.onfocus = function() {
        state.activeEditable = editable;
        setActive(String(block.id));
      };
      editable.oninput = markDirty;
      editable.onblur = function(event) {
        if (!studio.contains(event.relatedTarget)) {
          syncDraft();
        }
      };
      editable.onpaste = function(event) {
        keepPastePlain(event, editable, isLine);
      };
      editable.ondrop = function(event) {
        event.preventDefault();
        const value = event.dataTransfer ? event.dataTransfer.getData("text/plain") : "";
        insertAtCaret(editable, isLine ? value.replace(/\\n/g, " ") : value);
      };
      editable.onkeydown = function(event) {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
          event.preventDefault();
          saveButton.click();
          return;
        }
        if (isLine && event.key === "Enter") {
          // A printed line is one line: the line endings are the
          // photograph's, not the keyboard's.
          event.preventDefault();
        }
      };
    }

    const lineTexts = Array.isArray(block.lines) && block.lines.length > 0 ? block.lines : null;
    let editable;
    let lineNodes = null;
    if (lineTexts) {
      const linesBox = element("div", "lines");
      lineNodes = lineTexts.map(function(lineText, index) {
        const line = element("div", "line editable");
        line.dataset.last = index === lineTexts.length - 1 ? "true" : "false";
        renderRuns(line, String(lineText), emphasis, true);
        prepareEditable(line, true);
        linesBox.appendChild(line);
        return line;
      });
      editable = lineNodes[0];
      shell.appendChild(linesBox);
    } else {
      editable = element("div", "editable");
      renderRuns(editable, String(block.text || ""), emphasis, false);
      prepareEditable(editable, false);
      shell.appendChild(editable);
    }

    const meta = element("div", "block-meta");
    if (block.verificationStatus && block.verificationStatus !== "not_checked") {
      const verificationLabels = {
        confirmed: "Checked twice",
        disputed: "Readings differ",
        unclear: "Still unclear",
        cropped_or_missing: "Missing from photo",
      };
      const verification = element(
        "span",
        "verification " + block.verificationStatus,
        verificationLabels[block.verificationStatus] || "Needs checking"
      );
      if (block.verificationNote) {
        verification.title = String(block.verificationNote);
      }
      meta.appendChild(verification);
    }
    if (block.reconstructed) {
      const repairChoice = element("label", "repair-choice");
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = Boolean(block.accepted);
      checkbox.onchange = markDirty;
      repairChoice.appendChild(checkbox);
      repairChoice.appendChild(document.createTextNode("Include this repaired fragment"));
      meta.appendChild(repairChoice);
    }
    if (meta.childNodes.length > 0) {
      shell.appendChild(meta);
    }

    const node = {
      shell: shell,
      editable: editable,
      lineNodes: lineNodes,
      emphasis: emphasis,
      label: label,
      checkbox: shell.querySelector(".repair-choice input"),
      kind: String(block.kind),
      reconstructed: Boolean(block.reconstructed),
    };
    state.nodes.set(String(block.id), node);
    applyKind(node, String(block.kind));

    const suggestions = Array.isArray(block.suggestions) ? block.suggestions : [];
    suggestions.forEach(function(suggestion) {
      const proposal = element("aside", "proposal");
      proposal.appendChild(element("p", "proposal-title", "Proposed close-up reading"));
      proposal.appendChild(element("p", "proposal-text", suggestion.text || ""));
      if (suggestion.explanation) {
        proposal.appendChild(element("p", "proposal-note", suggestion.explanation));
      }
      const useButton = makeButton("Use this proposal", "", "Place this proposal in the editor");
      useButton.onclick = function() {
        setNodeText(node, suggestion.text || "", null);
        if (suggestion.label !== null && suggestion.label !== undefined) {
          label.value = String(suggestion.label);
          label.hidden = !labelApplies(node.kind);
        }
        setActive(String(block.id));
        markDirty();
        editable.focus();
      };
      proposal.appendChild(useButton);
      shell.appendChild(proposal);
    });

    page.appendChild(shell);
  });

  if (blocks.length > 0) {
    const firstParagraph = blocks.find(function(block) {
      return block.kind === "body_paragraph";
    });
    const initialBlock = firstParagraph || blocks[0];
    setActive(String(initialBlock.id));
    const initialNode = state.nodes.get(String(initialBlock.id));
    if (initialNode) {
      initialNode.shell.classList.remove("active");
    }
  }
  updateStatus();

  typeSelect.onchange = function() {
    const active = state.nodes.get(state.activeId);
    if (!active || active.reconstructed) {
      return;
    }
    applyKind(active, typeSelect.value);
    markDirty();
  };

  palette.querySelectorAll("button").forEach(function(button) {
    button.onclick = function() {
      const active = state.nodes.get(state.activeId);
      if (!active) {
        return;
      }
      const target = (
        state.activeEditable && active.shell.contains(state.activeEditable)
      ) ? state.activeEditable : active.editable;
      insertAtCaret(target, button.dataset.character || "");
    };
  });

  function nodeLines(node) {
    if (!node.lineNodes) {
      return null;
    }
    return node.lineNodes.map(function(line) {
      return String(line.innerText || "").replace(/\\n/g, " ").trim();
    });
  }

  function nodeText(node) {
    const lines = nodeLines(node);
    if (lines === null) {
      return node.editable.innerText;
    }
    if (node.kind === "special_passage") {
      return lines.filter(Boolean).join("\\n");
    }
    return joinPrintedLines(lines);
  }

  function setNodeText(node, text, lines) {
    if (node.lineNodes && Array.isArray(lines) && lines.length === node.lineNodes.length) {
      node.lineNodes.forEach(function(line, index) {
        renderRuns(line, String(lines[index] || ""), node.emphasis, true);
      });
      return;
    }
    if (node.lineNodes) {
      renderRuns(node.lineNodes[0], String(text || ""), node.emphasis, true);
      node.lineNodes.slice(1).forEach(function(line) {
        line.textContent = "";
      });
      return;
    }
    renderRuns(node.editable, String(text || ""), node.emphasis, false);
  }

  function serializedBlocks() {
    const values = [];
    state.nodes.forEach(function(node, blockId) {
      values.push({
        id: blockId,
        kind: node.kind,
        text: nodeText(node),
        lines: nodeLines(node),
        label: node.label.value,
        accepted: node.reconstructed && node.checkbox ? node.checkbox.checked : true,
      });
    });
    return values;
  }

  function draftPayload() {
    return {
      nonce: "draft-" + String(Date.now()),
      page_id: data.pageId,
      extraction_id: data.extractionId,
      base_fingerprint: data.sourceRevision,
      blocks: serializedBlocks(),
    };
  }

  function syncDraft() {
    if (state.draftTimer) {
      clearTimeout(state.draftTimer);
      state.draftTimer = null;
    }
    if (!state.dirty) {
      return;
    }
    component.setStateValue("draft", draftPayload());
  }

  function newNonce() {
    if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") {
      return globalThis.crypto.randomUUID();
    }
    return String(Date.now()) + "-" + String(Math.random()).slice(2);
  }

  saveButton.onclick = function() {
    if (state.draftTimer) {
      clearTimeout(state.draftTimer);
      state.draftTimer = null;
    }
    updateStatus("Saving corrections locally…");
    component.setStateValue("submission", {
      nonce: newNonce(),
      page_id: data.pageId,
      extraction_id: data.extractionId,
      base_fingerprint: data.sourceRevision,
      blocks: serializedBlocks(),
    });
  };

  resetButton.onclick = function() {
    const savedBlocks = Array.isArray(data.savedBlocks) ? data.savedBlocks : [];
    const savedById = new Map(savedBlocks.map(function(block) {
      return [String(block.id), block];
    }));
    state.nodes.forEach(function(node, blockId) {
      const saved = savedById.get(blockId);
      if (!saved) {
        return;
      }
      setNodeText(node, saved.text || "", Array.isArray(saved.lines) ? saved.lines : null);
      node.label.value = saved.label || "";
      if (node.checkbox) {
        node.checkbox.checked = Boolean(saved.accepted);
      }
      applyKind(node, String(saved.kind));
    });
    state.dirty = false;
    component.setStateValue("draft", draftPayload());
    updateStatus("Last saved text restored");
  };

  compareButton.onclick = function() {
    if (state.dirty) {
      updateStatus("Save this draft before comparing it");
      saveButton.focus();
      return;
    }
    component.setTriggerValue("compare", newNonce());
  };

  exportButton.onclick = function() {
    if (state.dirty) {
      updateStatus("Save this draft before opening downloads");
      saveButton.focus();
      return;
    }
    component.setTriggerValue("export", newNonce());
  };
}
"""


def _renderer() -> Any:
    # Register against the active Streamlit component manager. This is
    # intentionally repeated: separate AppTest instances use separate
    # managers while Python modules remain cached between runs.
    return st.components.v2.component(
        "mdcs_structured_document_editor",
        html=_EDITOR_HTML,
        css=_EDITOR_CSS,
        js=_EDITOR_JS,
        isolate_styles=True,
    )


def _ordered_blocks(document: LayoutDocument) -> list[LayoutBlock]:
    return sorted(document.blocks, key=lambda block: (block.order, block.id))


def _block_payload(
    block: LayoutBlock,
    suggestions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    names = {
        "page_header": "Heading",
        "page_number": "Printed page number",
        "body_paragraph": "Paragraph",
        "special_passage": "Passage or quotation",
        "footnote": "Footnote",
        "overlay_fragment": "Reconstructed fragment",
    }
    lines = list(block.lines) if block.lines else None
    if lines is None and block.kind == "special_passage" and "\n" in block.text:
        lines = [line for line in block.text.split("\n") if line.strip()]
    return {
        "id": block.id,
        "kind": block.kind,
        "text": block.text,
        "label": block.label or "",
        "accepted": block.accepted,
        "reconstructed": block.reconstructed,
        "needsReview": block.needs_review,
        "verificationStatus": block.verification_status,
        "verificationNote": block.verification_note or "",
        "displayName": names[block.kind],
        "suggestions": suggestions or [],
        # How the page sets the block, so the editor looks like the
        # finished page: its printed lines (edited line by line), the
        # fragments printed in italic or bold, its alignment and indent.
        "lines": lines,
        "emphasis": [
            {"text": span.text, "style": span.style} for span in block.emphasis
        ],
        "alignment": block.alignment or "",
        "firstLineIndent": (block.style or "") == "first-line-indent:yes",
    }


def editor_data(
    document: LayoutDocument,
    draft: LayoutDocument,
    *,
    page_name: str,
    dark_mode: bool,
) -> dict[str, Any]:
    """Build JSON-safe editor data without creating executable markup."""

    document_ids = {block.id for block in document.blocks}
    draft_ids = {block.id for block in draft.blocks}
    if document_ids != draft_ids:
        raise ValueError("The editor draft does not match the loaded page.")

    suggestions: dict[str, list[dict[str, Any]]] = {}
    for suggestion in document.suggestions:
        suggestions.setdefault(suggestion.block_id, []).append(
            {
                "id": suggestion.id,
                "text": suggestion.proposed_text,
                "label": suggestion.proposed_label,
                "explanation": suggestion.explanation,
            }
        )
    return {
        "pageId": document.page_id,
        "extractionId": document.extraction_id,
        "pageName": page_name,
        "darkMode": bool(dark_mode),
        "sourceRevision": document_fingerprint(document),
        "draftRevision": document_fingerprint(draft),
        "serverDirty": (
            document_fingerprint(document) != document_fingerprint(draft)
        ),
        "blocks": [
            _block_payload(block, suggestions.get(block.id))
            for block in _ordered_blocks(draft)
        ],
        "savedBlocks": [
            _block_payload(block) for block in _ordered_blocks(document)
        ],
    }


def mount_editor(
    document: LayoutDocument,
    draft: LayoutDocument,
    *,
    page_name: str,
    dark_mode: bool,
    key: str,
) -> Any:
    """Mount the editor and return its state/trigger result."""

    return _renderer()(
        key=key,
        data=editor_data(
            document,
            draft,
            page_name=page_name,
            dark_mode=dark_mode,
        ),
        default={"submission": None, "draft": None},
        width="stretch",
        height="content",
        on_submission_change=lambda: None,
        on_draft_change=lambda: None,
        on_compare_change=lambda: None,
        on_export_change=lambda: None,
    )


def _normalized_text(value: Any, *, field: str, limit: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text.")
    normalized = unicodedata.normalize("NFC", value)
    if len(normalized) > limit:
        raise ValueError(f"{field} is too long.")
    if "\x00" in normalized or "\ufffd" in normalized:
        raise ValueError(f"{field} contains an invalid character.")
    return normalized


def apply_editor_submission(
    document: LayoutDocument,
    submission: Any,
) -> tuple[LayoutDocument, str]:
    """Validate and apply one complete editor submission.

    Unknown, missing, or duplicated block identifiers are rejected so a stale
    browser cannot silently remove or modify another page's content.
    """

    if not isinstance(submission, Mapping):
        raise ValueError("The editor submission is not valid.")
    nonce = _normalized_text(
        submission.get("nonce"),
        field="Save identifier",
        limit=128,
    ).strip()
    if not nonce:
        raise ValueError("The editor submission has no save identifier.")
    if submission.get("page_id") != document.page_id:
        raise ValueError("The editor submission belongs to another page.")
    if submission.get("extraction_id") != document.extraction_id:
        raise ValueError("The page changed while this editor was open.")
    if submission.get("base_fingerprint") != document_fingerprint(document):
        raise ValueError("The saved page changed while this editor was open.")

    raw_blocks = submission.get("blocks")
    if not isinstance(raw_blocks, list):
        raise ValueError("The editor submission has no document sections.")
    expected = {block.id: block for block in document.blocks}
    received: dict[str, Mapping[str, Any]] = {}
    total_characters = 0
    for raw_block in raw_blocks:
        if not isinstance(raw_block, Mapping):
            raise ValueError("A document section is not valid.")
        block_id = raw_block.get("id")
        if not isinstance(block_id, str) or block_id not in expected:
            raise ValueError("The editor submission contains an unknown section.")
        if block_id in received:
            raise ValueError("The editor submission repeats a document section.")
        text = _normalized_text(
            raw_block.get("text"),
            field="Section text",
            limit=MAX_BLOCK_CHARACTERS,
        )
        label = _normalized_text(
            raw_block.get("label", ""),
            field="Section label",
            limit=MAX_LABEL_CHARACTERS,
        )
        # Lines edited line by line: the text is what the lines make, so
        # the two cannot disagree, and the printed line endings survive
        # the edit. A block sent without lines is edited as one text.
        raw_lines = raw_block.get("lines")
        lines: list[str] | None = None
        if isinstance(raw_lines, list) and raw_lines:
            lines = []
            for raw_line in raw_lines:
                if not isinstance(raw_line, str):
                    raise ValueError("A printed line is not valid.")
                line = _normalized_text(raw_line, field="Printed line", limit=MAX_BLOCK_CHARACTERS)
                line = line.replace("\n", " ").strip()
                if line:
                    lines.append(line)
            if not lines:
                lines = None
            elif raw_block.get("kind") == "special_passage":
                text = "\n".join(lines)
            else:
                text = join_printed_lines(lines)
        total_characters += len(text) + len(label)
        if total_characters > MAX_DOCUMENT_CHARACTERS:
            raise ValueError("The editor submission is too large.")
        received[block_id] = {
            **raw_block,
            "text": text,
            "label": label,
            "lines": lines,
        }
    if set(received) != set(expected):
        raise ValueError("The editor submission is missing a document section.")

    values: dict[str, str] = {}
    labels: dict[str, str] = {}
    accepted: dict[str, bool] = {}
    kinds: dict[str, BlockKind] = {}
    for block_id, block in expected.items():
        incoming = received[block_id]
        kind = incoming.get("kind")
        if block.reconstructed:
            if kind != "overlay_fragment":
                raise ValueError("A repaired fragment cannot change section type.")
            accepted_value = incoming.get("accepted")
            if not isinstance(accepted_value, bool):
                raise ValueError("A repaired fragment needs an explicit choice.")
            accepted[block_id] = accepted_value
            kinds[block_id] = "overlay_fragment"
        else:
            if kind not in ALLOWED_EDITABLE_KINDS:
                raise ValueError("A document section has an unsupported type.")
            kinds[block_id] = kind
        values[block_id] = str(incoming["text"])
        labels[block_id] = str(incoming["label"])

    updated = apply_document_edits(document, values, accepted, labels)
    payload = updated.model_dump(mode="json")
    blocks_payload = []
    for block in updated.blocks:
        incoming_lines = received[block.id].get("lines")
        if kinds[block.id] in ("body_paragraph", "footnote"):
            # Lines sent agree with the text by construction; a block
            # whose text was edited whole loses lines it no longer matches.
            kept = printed_lines(incoming_lines, block.text) if incoming_lines else (
                printed_lines(block.lines, block.text) if block.lines else None
            )
        elif kinds[block.id] == "special_passage":
            kept = [line for line in block.text.split("\n") if line.strip()] or None
        else:
            kept = None
        blocks_payload.append(
            LayoutBlock.model_validate(
                {
                    **block.model_dump(mode="json"),
                    "kind": kinds[block.id],
                    "lines": kept,
                }
            ).model_dump(mode="json")
        )
    payload["blocks"] = blocks_payload
    return LayoutDocument.model_validate(payload), nonce
