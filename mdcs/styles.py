from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path

import streamlit as st


BRAND = "#464836"
_BRANDING = Path(__file__).resolve().parent.parent / "assets" / "branding"
# The sidebar keeps the brand colour in both appearances, so the logotype mark
# is drawn once as a CSS data URI. Streamlit sanitizes inline SVG out of
# markdown, and a background image also keeps the mark out of the text layer
# and out of copied page text.
BRAND_MARK = (
    "data:image/svg+xml,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'"
    " fill='none' stroke='{stroke}' stroke-width='1.7'"
    " stroke-linecap='round' stroke-linejoin='round'%3E"
    "%3Cpath d='M12 6.6C10 5.2 7.7 4.5 5.4 4.5H4v13.1h1.4c2.3 0 4.6.7 6.6 2.1'/%3E"
    "%3Cpath d='M12 6.6c2-1.4 4.3-2.1 6.6-2.1H20v13.1h-1.4c-2.3 0-4.6.7-6.6 2.1'/%3E"
    "%3Cpath d='M12 6.6v13.1'/%3E"
    "%3C/svg%3E"
)
# A wide serif reads as a scholarly imprint and needs no bundled font file.
BRAND_SERIF = (
    "'Iowan Old Style', 'Palatino Linotype', Palatino, 'Book Antiqua', "
    "Georgia, 'Times New Roman', serif"
)


@lru_cache(maxsize=1)
def brand_logo_uri() -> str | None:
    """The seal-and-scroll logo ships in assets/branding as the master SVG.

    It is embedded as a data URI for the same reason the landing images are:
    Streamlit only serves files it knows about. When the asset is missing the
    caller falls back to the legacy book mark, so a partial checkout still
    renders a branded sidebar.
    """
    try:
        payload = (_BRANDING / "mdcs_logo.svg").read_bytes()
    except OSError:
        return None
    return "data:image/svg+xml;base64," + base64.b64encode(payload).decode()


def palette(dark_mode: bool) -> dict[str, str]:
    """The appearance's colours, as one dictionary.

    Lifted out of ``apply_theme`` so that the parts of the studio which are
    not Streamlit widgets can be painted from the same values instead of
    guessing. The upload panel is the case that forced it: it runs in an
    iframe, which asks the *operating system* what the appearance is, while
    the page around it asks the reader's own Dark mode switch. A Mac set to
    dark with the studio in its light appearance put a black slab in the
    middle of a cream page.
    """
    if dark_mode:
        colors = {
            "page": "#171915",
            "surface": "#22251F",
            "surface_alt": "#2B2E27",
            "text": "#F2F3ED",
            "muted": "#B9BCAF",
            "border": "#464836",
            "input": "#1D1F1B",
            "success": "#86B896",
            "warning": "#D5B16D",
            "danger": "#DF8B84",
            "info": "#8FB6D9",
            # The filled half of a progress rail and anything else that has
            # to read as "this is the live colour" on its own background.
            # The dark appearance needs the light olive: the brand olive is
            # a shade of the page there, not a mark on it.
            "accent": "#A6AC80",
            "shadow": "rgba(0,0,0,.22)",
            "scheme": "dark",
            # Alert surfaces are tinted from the status colours so the body
            # text can stay --mdcs-text in both appearances.
            "success_tint": "rgba(134,184,150,.14)",
            "warning_tint": "rgba(213,177,109,.14)",
            "danger_tint": "rgba(223,139,132,.14)",
            "info_tint": "rgba(143,182,217,.13)",
            "success_edge": "rgba(134,184,150,.45)",
            "warning_edge": "rgba(213,177,109,.45)",
            "danger_edge": "rgba(223,139,132,.45)",
            "info_edge": "rgba(143,182,217,.42)",
        }
    else:
        colors = {
            "page": "#F6F6F2",
            "surface": "#FFFFFF",
            "surface_alt": "#ECEDE7",
            "text": "#20221E",
            # 4.5:1 on every light surface, including the tinted alt panels.
            "muted": "#5F6359",
            "border": "#D8DAD2",
            "input": "#FFFFFF",
            "success": "#2E6A45",
            "warning": "#916A24",
            "danger": "#9B3D36",
            "info": "#2F5D80",
            "accent": "#464836",
            "shadow": "rgba(34,37,31,.08)",
            "scheme": "light",
            "success_tint": "rgba(46,106,69,.09)",
            "warning_tint": "rgba(145,106,36,.10)",
            "danger_tint": "rgba(155,61,54,.09)",
            "info_tint": "rgba(47,93,128,.08)",
            "success_edge": "rgba(46,106,69,.38)",
            "warning_edge": "rgba(145,106,36,.40)",
            "danger_edge": "rgba(155,61,54,.38)",
            "info_edge": "rgba(47,93,128,.36)",
        }
    return colors


def apply_theme(dark_mode: bool) -> None:
    colors = palette(dark_mode)

    logo = brand_logo_uri()
    brand_mark = logo or BRAND_MARK.format(stroke=BRAND.replace("#", "%23"))
    # The seal logo carries its own dark tile, so it fills the mark span
    # edge to edge; the legacy book glyph still needs its cream backing.
    mark_background = "transparent" if logo else "#F7F7F2"
    mark_size = "100% 100%" if logo else "1.45rem 1.45rem"
    brand_serif = BRAND_SERIF

    st.markdown(
        f"""
        <style>
        :root {{
          --mdcs-brand: {BRAND};
          --mdcs-page: {colors["page"]};
          --mdcs-surface: {colors["surface"]};
          --mdcs-surface-alt: {colors["surface_alt"]};
          --mdcs-text: {colors["text"]};
          --mdcs-muted: {colors["muted"]};
          --mdcs-border: {colors["border"]};
          --mdcs-input: {colors["input"]};
          --mdcs-success: {colors["success"]};
          --mdcs-warning: {colors["warning"]};
          --mdcs-danger: {colors["danger"]};
          --mdcs-info: {colors["info"]};
          --mdcs-accent: {colors["accent"]};
          --mdcs-shadow: {colors["shadow"]};
          /* The tinted status surfaces and their edges. Used by the alert
             rules below, and exposed here because the parts of the studio
             that write their own stylesheet — the comparison sheet, the
             facsimile pane — need the same four meanings (pending, gone,
             added, settled) to survive both appearances. Without them a
             panel has no choice but to invent a pastel, which is how the
             comparison sheet came to stay parchment-white on a dark page. */
          --mdcs-success-tint: {colors["success_tint"]};
          --mdcs-warning-tint: {colors["warning_tint"]};
          --mdcs-danger-tint: {colors["danger_tint"]};
          --mdcs-info-tint: {colors["info_tint"]};
          --mdcs-success-edge: {colors["success_edge"]};
          --mdcs-warning-edge: {colors["warning_edge"]};
          --mdcs-danger-edge: {colors["danger_edge"]};
          --mdcs-info-edge: {colors["info_edge"]};
          /* Native scrollbars, form widgets, and popups follow the in-app
             appearance toggle instead of the operating-system preference. */
          color-scheme: {colors["scheme"]};
        }}

        html, body, [data-testid="stAppViewContainer"], .stApp {{
          background: var(--mdcs-page);
          color: var(--mdcs-text);
        }}
        /* Streamlit's own chrome (header buttons, the arrow that reopens a
           collapsed sidebar, menus) is themed by Streamlit from the browser
           preference, not by this toggle. Restate its colours from the MDCS
           tokens so switching appearance can never strand a light icon on a
           light page or a dark icon on a dark page. */
        /* The header is invisible and lets clicks pass straight through, so
           scrolled content underneath it stays visible and interactive. Its
           own controls (toolbar, sidebar arrow) still receive the pointer. */
        [data-testid="stHeader"] {{
          background: transparent;
          backdrop-filter: none;
          -webkit-backdrop-filter: none;
          pointer-events: none;
        }}
        [data-testid="stHeader"] * {{
          pointer-events: auto;
        }}
        [data-testid="stHeader"] button,
        [data-testid="stHeader"] button *,
        [data-testid="stMainMenu"] button,
        [data-testid="stMainMenu"] button *,
        [data-testid="stExpandSidebarButton"],
        [data-testid="stExpandSidebarButton"] * {{
          color: var(--mdcs-text) !important;
          fill: var(--mdcs-text) !important;
        }}
        [data-testid="stHeader"] button,
        [data-testid="stExpandSidebarButton"] {{
          border-radius: .5rem;
        }}
        [data-testid="stHeader"] button:hover,
        [data-testid="stExpandSidebarButton"]:hover {{
          background: var(--mdcs-surface-alt) !important;
        }}
        /* The development status widget ("File change. Rerun") and its
           material icon also keep Streamlit's browser-preference colours. */
        [data-testid="stHeader"] [data-testid="stStatusWidget"],
        [data-testid="stHeader"] [data-testid="stStatusWidget"] label,
        [data-testid="stHeader"] [data-testid="stStatusWidget"] * {{
          color: var(--mdcs-muted) !important;
          fill: var(--mdcs-muted) !important;
        }}
        [data-testid="stHeader"] [data-testid="stIconMaterial"] {{
          color: var(--mdcs-muted) !important;
        }}
        /* The top-right toolbar (status widget and the ⋮ menu) stays invisible
           until the pointer reaches it, so the workspace keeps a clear view.
           focus-within keeps it visible while the menu is open or focused. */
        [data-testid="stToolbar"] {{
          opacity: 0;
          transition: opacity .18s ease;
        }}
        [data-testid="stToolbar"]:hover,
        [data-testid="stToolbar"]:focus-within {{
          opacity: 1;
        }}
        /* The collapse control inside the sidebar always sits on the brand
           panel, which stays dark in both appearances. */
        [data-testid="stSidebarCollapseButton"],
        [data-testid="stSidebarCollapseButton"] * {{
          color: #F7F7F2 !important;
          fill: #F7F7F2 !important;
        }}
        /* Streamlit hides this control until the pointer is over the
           sidebar — the wrapper is `visibility: hidden` and only the
           sidebar's own mouseover reveals it. A control nobody can see is
           a control nobody has: the owner asked for a way to collapse the
           sidebar while looking straight at the one that was already
           there. It is also unreachable that way by touch, which has no
           hover at all. So it stays visible, always. */
        [data-testid="stSidebarCollapseButton"] {{
          visibility: visible !important;
        }}
        [data-testid="stSidebarCollapseButton"] button {{
          border-radius: .5rem;
        }}
        [data-testid="stSidebarCollapseButton"] button:hover {{
          background: rgba(255,255,255,.14) !important;
        }}
        [data-testid="stMainBlockContainer"] {{
          max-width: 1760px;
          padding-top: 2.4rem;
          padding-bottom: 4rem;
        }}
        [data-testid="stSidebar"] {{
          background: {BRAND};
          border-right: 0;
        }}
        [data-testid="stSidebar"] h1,
        [data-testid="stSidebar"] h2,
        [data-testid="stSidebar"] h3,
        [data-testid="stSidebar"] p,
        [data-testid="stSidebar"] label,
        [data-testid="stSidebar"] small {{
          color:#F7F7F2 !important;
        }}
        [data-testid="stSidebar"] [data-testid="stRadio"] label {{
          padding: .64rem .72rem;
          border-radius: .55rem;
          margin: .12rem 0;
        }}
        [data-testid="stSidebar"] [data-testid="stRadio"] label:hover {{
          background: rgba(255,255,255,.10);
        }}
        [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) {{
          background: rgba(255,255,255,.18);
          font-weight: 700;
        }}
        /* Unselected navigation dots were nearly invisible on the brand
           panel. BaseWeb draws the radio ring as a background-filled circle
           (outer div = ring, inner div = hole), so lift the unchecked ring;
           the checked dot already renders bright. */
        [data-testid="stSidebar"] [data-testid="stRadio"] div[role="radiogroup"]
        label:not(:has(input:checked)) > div > div > div:first-child {{
          background: rgba(255,255,255,.5) !important;
        }}
        /* Sidebar logotype: mark, wordmark, and descriptor as one lockup. */
        .mdcs-brand {{
          display:flex; align-items:center; gap:.7rem;
          padding:.15rem 0 1rem;
          margin:.1rem 0 1rem;
          border-bottom:1px solid rgba(255,255,255,.16);
        }}
        .mdcs-brand__mark {{
          flex:0 0 auto;
          display:block;
          width:2.3rem; height:2.3rem;
          border-radius:.65rem;
          background-color:{mark_background};
          background-image:url("{brand_mark}");
          background-repeat:no-repeat;
          background-position:center;
          background-size:{mark_size};
          box-shadow:0 2px 8px rgba(0,0,0,.18);
        }}
        .mdcs-brand__type {{ min-width:0; }}
        .mdcs-brand__type strong {{
          display:block;
          font-family:{brand_serif};
          font-size:1.62rem; line-height:1;
          font-weight:600; letter-spacing:.13em;
          color:#F9F9F4 !important;
        }}
        .mdcs-brand__type em {{
          display:block;
          margin-top:.3rem;
          font-style:normal;
          font-size:.62rem; font-weight:700;
          letter-spacing:.11em; text-transform:uppercase;
          line-height:1.42;
          color:rgba(247,247,242,.72) !important;
        }}

        h1, h2, h3, p, label, li, [data-testid="stMarkdownContainer"] {{
          color: var(--mdcs-text);
        }}
        h1 {{ letter-spacing:-.035em; margin-bottom:.25rem !important; }}
        .mdcs-eyebrow {{
          color: var(--mdcs-muted) !important;
          font-size:.74rem; font-weight:800; letter-spacing:.13em;
          text-transform:uppercase; margin:0 0 .25rem;
        }}
        .mdcs-subtitle {{
          color: var(--mdcs-muted) !important;
          font-size:1.02rem; max-width:800px; margin:.2rem 0 1.5rem;
        }}
        .mdcs-section-label {{
          font-size:.78rem; font-weight:800; letter-spacing:.08em;
          text-transform:uppercase; color:var(--mdcs-muted) !important;
          margin-bottom:.45rem;
        }}
        .mdcs-pill {{
          display:inline-flex; align-items:center; gap:.35rem;
          padding:.28rem .62rem; border-radius:999px;
          border:1px solid var(--mdcs-border);
          background:var(--mdcs-surface-alt);
          color:var(--mdcs-text); font-size:.8rem; font-weight:700;
        }}
        .mdcs-empty {{
          text-align:center; padding:3.5rem 1.5rem;
          background:var(--mdcs-surface);
          border:1px dashed var(--mdcs-border); border-radius:1rem;
        }}
        .mdcs-empty-mark {{
          width:3rem; height:3rem; border-radius:.75rem; margin:0 auto 1rem;
          display:grid; place-items:center; color:#fff; background:{BRAND};
          font-size:1.4rem;
        }}
        .mdcs-empty h3 {{ margin-bottom:.35rem; }}
        .mdcs-empty p {{ color:var(--mdcs-muted); margin:0 auto; max-width:520px; }}
        .mdcs-step {{
          background:var(--mdcs-surface);
          border:1px solid var(--mdcs-border);
          border-radius:.9rem; padding:1rem; min-height:138px;
          box-shadow:0 8px 24px var(--mdcs-shadow);
        }}
        .mdcs-step-number {{
          width:1.75rem; height:1.75rem; display:grid; place-items:center;
          border-radius:50%; color:#fff; background:{BRAND};
          font-size:.78rem; font-weight:800; margin-bottom:.75rem;
        }}
        .mdcs-step strong {{ display:block; margin-bottom:.25rem; }}
        .mdcs-step span {{ color:var(--mdcs-muted); font-size:.9rem; }}
        .mdcs-ready {{
          background:var(--mdcs-surface);
          border:1px solid var(--mdcs-border); border-radius:.9rem;
          padding:1rem 1.1rem;
        }}

        [data-testid="stMetric"] {{
          background:var(--mdcs-surface);
          border:1px solid var(--mdcs-border);
          border-radius:.9rem;
          padding:1rem 1.1rem;
          box-shadow:0 8px 24px var(--mdcs-shadow);
        }}
        [data-testid="stMetricLabel"] {{ color:var(--mdcs-muted); }}
        [data-testid="stMetricValue"] {{ color:var(--mdcs-text); }}
        [data-testid="stVerticalBlockBorderWrapper"] {{
          background:var(--mdcs-surface);
          border-color:var(--mdcs-border) !important;
          border-radius:.9rem;
        }}
        [data-testid="stFileUploaderDropzone"] {{
          background:var(--mdcs-surface-alt);
          border-color:var(--mdcs-border);
        }}
        [data-baseweb="input"] > div,
        [data-baseweb="textarea"] > div,
        [data-baseweb="select"] > div {{
          background:var(--mdcs-input);
          color:var(--mdcs-text);
          border-color:var(--mdcs-border);
        }}
        [data-testid="stTextAreaRootElement"],
        [data-testid="stTextInputRootElement"],
        [data-testid="stNumberInputContainer"],
        [data-testid="stSelectbox"] .react-aria-ComboBox [role="group"] {{
          background:var(--mdcs-input) !important;
          border-color:var(--mdcs-border) !important;
          color:var(--mdcs-text) !important;
        }}
        [data-testid="stSelectbox"] .react-aria-ComboBox input,
        [data-testid="stSelectbox"] .react-aria-ComboBox button {{
          color:var(--mdcs-text) !important;
          -webkit-text-fill-color:var(--mdcs-text) !important;
        }}
        [data-baseweb="popover"],
        [data-baseweb="menu"],
        [role="listbox"] {{
          background:var(--mdcs-surface) !important;
          color:var(--mdcs-text) !important;
        }}
        /* The selectbox options open in a react-aria popover portalled to the
           page body, so Streamlit styles it from the browser theme, not the
           in-app appearance toggle. Restate the card colours here or the open
           dropdown keeps a stock white outline over the dark workspace. */
        .react-aria-Popover,
        [data-testid="stSelectboxVirtualDropdown"] {{
          background:var(--mdcs-surface) !important;
          color:var(--mdcs-text) !important;
          border:1px solid var(--mdcs-border) !important;
          border-radius:.6rem;
          box-shadow:0 14px 34px var(--mdcs-shadow) !important;
          overflow:hidden;
        }}
        [data-testid="stSelectboxVirtualDropdown"] [role="option"] {{
          background:var(--mdcs-surface) !important;
          color:var(--mdcs-text) !important;
        }}
        /* Option labels are markdown <p> elements, and the sidebar's
           white-text rule targets <p> directly, beating the option colour
           above (set only by inheritance). Restate the token on the
           descendants or light mode shows white-on-white options. */
        [data-testid="stSelectboxVirtualDropdown"] [role="option"] *,
        .react-aria-Popover [role="option"] * {{
          color:var(--mdcs-text) !important;
        }}
        [data-testid="stSelectboxVirtualDropdown"] [role="option"]:hover,
        [data-testid="stSelectboxVirtualDropdown"] [role="option"][data-hovered],
        [data-testid="stSelectboxVirtualDropdown"] [role="option"][data-focused],
        [data-testid="stSelectboxVirtualDropdown"] [role="option"][data-focus-visible],
        [data-testid="stSelectboxVirtualDropdown"] [role="option"][data-selected],
        [data-testid="stSelectboxVirtualDropdown"] [role="option"][aria-selected="true"] {{
          background:var(--mdcs-surface-alt) !important;
          color:var(--mdcs-text) !important;
        }}
        textarea, input {{
          color:var(--mdcs-text) !important;
          -webkit-text-fill-color:var(--mdcs-text) !important;
        }}
        [data-testid="stFileUploaderDropzoneInstructions"] * {{
          color:var(--mdcs-muted) !important;
        }}
        [data-testid="stFileUploaderDropzone"] button {{
          background:var(--mdcs-surface) !important;
          border-color:var(--mdcs-border) !important;
        }}
        [data-testid="stFileUploaderDropzone"] button * {{
          color:var(--mdcs-text) !important;
        }}
        .st-key-enhance_extract button {{
          min-height:3.25rem;
          font-size:1.03rem;
          font-weight:800;
        }}
        .st-key-original_image_panel [data-testid="stImage"],
        .st-key-cleaned_image_panel [data-testid="stImage"] {{
          width:100%;
        }}
        .st-key-original_image_panel [data-testid="stImage"] img,
        .st-key-cleaned_image_panel [data-testid="stImage"] img {{
          display:block;
          width:100%;
          height:auto;
          border-radius:.55rem;
        }}
        .st-key-clean_text_panel textarea {{
          line-height:1.6;
          font-size:1rem;
        }}
        .st-key-mdcs_source_pane {{
          position:sticky;
          top:1rem;
          align-self:start;
          padding:1rem;
          border:1px solid var(--mdcs-border);
          border-radius:1rem;
          background:var(--mdcs-surface);
          box-shadow:0 12px 34px var(--mdcs-shadow);
        }}
        .st-key-mdcs_source_pane h3 {{
          margin-top:0 !important;
        }}
        .st-key-mdcs_source_pane iframe,
        .st-key-mdcs_document_pane iframe {{
          display:block;
          border-radius:.75rem;
        }}
        .st-key-mdcs_source_pane [data-testid="stRadio"],
        .st-key-mdcs_document_pane [data-testid="stRadio"] {{
          margin-bottom:.3rem;
        }}
        .st-key-mdcs_source_pane [data-testid="stRadio"] > label,
        .st-key-mdcs_document_pane [data-testid="stRadio"] > label {{
          color:var(--mdcs-muted) !important;
          font-size:.78rem;
          font-weight:800;
          letter-spacing:.05em;
          text-transform:uppercase;
        }}
        .st-key-mdcs_source_pane [data-testid="stRadio"] div[role="radiogroup"],
        .st-key-mdcs_document_pane [data-testid="stRadio"] div[role="radiogroup"] {{
          gap:.35rem;
        }}
        .st-key-mdcs_source_pane [data-testid="stRadio"] div[role="radiogroup"] label,
        .st-key-mdcs_document_pane [data-testid="stRadio"] div[role="radiogroup"] label {{
          min-height:2.35rem;
          padding:.35rem .6rem;
          border:1px solid var(--mdcs-border);
          border-radius:999px;
          background:var(--mdcs-surface);
        }}
        .st-key-mdcs_source_pane [data-testid="stRadio"] div[role="radiogroup"] label:has(input:checked),
        .st-key-mdcs_document_pane [data-testid="stRadio"] div[role="radiogroup"] label:has(input:checked) {{
          background:var(--mdcs-surface-alt);
          border-color:{BRAND};
        }}
        .st-key-mdcs_document_pane {{
          min-width:0;
        }}
        .st-key-mdcs_document_pane [data-testid="stCustomComponentV2"],
        .st-key-mdcs_document_pane [data-testid="stBidiComponent"] {{
          width:100%;
          overflow:visible;
        }}
        [class*="st-key-native_block_"] {{
          margin:.4rem 0 .85rem;
          padding:.75rem;
          border:1px solid transparent;
          border-radius:.75rem;
        }}
        [class*="st-key-native_block_"]:hover {{
          border-color:var(--mdcs-border);
          background:var(--mdcs-surface-alt);
        }}
        [class*="st-key-native_block_"] textarea {{
          font-family:"Noto Serif","Charis SIL","Doulos SIL","DejaVu Serif",
            "Arial Unicode MS",Georgia,"Iowan Old Style",serif;
        }}
        [class*="st-key-native_block_page_header_"] textarea {{
          font-size:1.2rem;
          font-weight:700;
          line-height:1.35;
        }}
        [class*="st-key-native_block_body_paragraph_"] textarea {{
          line-height:1.62;
        }}
        [class*="st-key-native_block_page_number_"] textarea {{
          font-size:.86rem;
          line-height:1.4;
          text-align:center;
        }}
        [class*="st-key-native_block_special_passage_"] {{
          margin-left:1rem;
          border-left:3px solid var(--mdcs-border);
        }}
        [class*="st-key-native_block_special_passage_"] textarea {{
          font-style:italic;
          line-height:1.58;
        }}
        [class*="st-key-native_block_footnote_"] {{
          border-top:1px solid var(--mdcs-border);
          border-radius:0;
        }}
        [class*="st-key-native_block_footnote_"] textarea {{
          font-size:.88rem;
          line-height:1.48;
        }}
        [class*="st-key-native_block_overlay_fragment_"] {{
          border:1px dashed var(--mdcs-warning);
        }}
        .mdcs-image-placeholder {{
          min-height:260px;
          display:flex;
          flex-direction:column;
          align-items:center;
          justify-content:center;
          gap:.45rem;
          padding:2rem;
          border:1px dashed var(--mdcs-border);
          border-radius:.65rem;
          background:var(--mdcs-surface-alt);
          text-align:center;
        }}
        .mdcs-image-placeholder strong {{
          color:var(--mdcs-text);
        }}
        .mdcs-image-placeholder span {{
          max-width:360px;
          color:var(--mdcs-muted);
          font-size:.9rem;
        }}
        [data-testid="stExpander"] {{
          background:var(--mdcs-surface);
          border-color:var(--mdcs-border);
        }}
        [data-testid="stExpander"] details,
        [data-testid="stExpander"] summary,
        [data-testid="stExpanderDetails"] {{
          background:var(--mdcs-surface) !important;
          color:var(--mdcs-text) !important;
        }}
        [data-testid="stExpander"] summary {{
          border-radius:.65rem;
        }}
        [data-testid="stExpander"] summary:hover {{
          background:var(--mdcs-surface-alt) !important;
        }}
        [data-testid="stExpander"] summary *,
        [data-testid="stExpander"] summary svg {{
          color:var(--mdcs-text) !important;
          fill:var(--mdcs-text) !important;
        }}
        /* Streamlit paints alert backgrounds from its own theme, while the
           body text above takes the MDCS text colour. When the two systems
           disagree (OS-dark browser, light appearance here, or the reverse)
           that pairing measured as low as 2.6:1. Restate both halves from
           the same tokens: tinted status surface, ordinary page text. */
        [data-testid="stAlert"] {{ border-radius:.7rem; }}
        [data-testid="stAlertContainer"] {{
          border-radius:.7rem;
          border:1px solid var(--mdcs-border);
          background:var(--mdcs-surface-alt);
        }}
        [data-testid="stAlertContainer"] p,
        [data-testid="stAlertContainer"] li,
        [data-testid="stAlertContainer"] [data-testid="stMarkdownContainer"] {{
          color: var(--mdcs-text) !important;
        }}
        [data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"]) {{
          background: {colors["info_tint"]};
          border-color: {colors["info_edge"]};
        }}
        [data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) {{
          background: {colors["success_tint"]};
          border-color: {colors["success_edge"]};
        }}
        [data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {{
          background: {colors["warning_tint"]};
          border-color: {colors["warning_edge"]};
        }}
        [data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) {{
          background: {colors["danger_tint"]};
          border-color: {colors["danger_edge"]};
        }}
        [data-testid="stAlertContentInfo"] svg {{ fill: var(--mdcs-info) !important; }}
        [data-testid="stAlertContentSuccess"] svg {{ fill: var(--mdcs-success) !important; }}
        [data-testid="stAlertContentWarning"] svg {{ fill: var(--mdcs-warning) !important; }}
        [data-testid="stAlertContentError"] svg {{ fill: var(--mdcs-danger) !important; }}
        [data-testid="stButton"] button[kind="primary"],
        [data-testid="stDownloadButton"] button[kind="primary"],
        [data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"] {{
          background:{BRAND};
          border-color:{BRAND};
          color:#fff;
        }}
        [data-testid="stButton"] button[kind="primary"] *,
        [data-testid="stDownloadButton"] button[kind="primary"] *,
        [data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"] * {{
          color:#fff !important;
        }}
        [data-testid="stButton"] button[kind="primary"]:hover,
        [data-testid="stDownloadButton"] button[kind="primary"]:hover,
        [data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"]:hover {{
          background:#5A5D48;
          border-color:#5A5D48;
          color:#fff;
        }}
        /* The keyboard focus ring was the dark appearance's light olive,
           hardcoded, so on the cream page it outlined a control in a
           colour barely separable from it. The accent token is this
           colour in dark and the brand olive in light, which is the
           distinction the ring exists to make. */
        button:focus-visible, input:focus-visible, textarea:focus-visible,
        [role="radio"]:focus-visible {{
          outline:3px solid var(--mdcs-accent) !important;
          outline-offset:2px;
        }}
        [data-testid="stButton"] button[kind="secondary"],
        [data-testid="stDownloadButton"] button[kind="secondary"] {{
          background:var(--mdcs-surface);
          border-color:var(--mdcs-border);
          color:var(--mdcs-text);
        }}
        [data-testid="stButton"] button:disabled,
        [data-testid="stDownloadButton"] button:disabled,
        [data-testid="stFormSubmitButton"] button:disabled {{
          background:var(--mdcs-surface-alt) !important;
          border-color:var(--mdcs-border) !important;
          color:var(--mdcs-muted) !important;
          opacity:.72;
        }}
        [data-testid="stButton"] button:disabled *,
        [data-testid="stDownloadButton"] button:disabled *,
        [data-testid="stFormSubmitButton"] button:disabled * {{
          color:var(--mdcs-muted) !important;
        }}
        /* Sidebar controls sit on the brand panel, so they use a translucent
           outline instead of the light page surface. */
        [data-testid="stSidebar"] [data-testid="stButton"] button:not(:disabled),
        [data-testid="stSidebar"] [data-testid="stPopover"] button:not(:disabled) {{
          background:rgba(255,255,255,.09) !important;
          border:1px solid rgba(255,255,255,.30) !important;
          color:#F7F7F2 !important;
          font-weight:650;
        }}
        [data-testid="stSidebar"] [data-testid="stButton"] button:not(:disabled) *,
        [data-testid="stSidebar"] [data-testid="stPopover"] button:not(:disabled) * {{
          color:#F7F7F2 !important;
          fill:#F7F7F2 !important;
        }}
        [data-testid="stSidebar"] [data-testid="stButton"] button:not(:disabled):hover,
        [data-testid="stSidebar"] [data-testid="stPopover"] button:not(:disabled):hover {{
          background:rgba(255,255,255,.19) !important;
          border-color:rgba(255,255,255,.48) !important;
        }}
        [data-testid="stSidebar"] .st-key-delete_batch_trigger
        button:not(:disabled) {{
          background:transparent !important;
          border-color:rgba(255,255,255,.24) !important;
        }}
        [data-testid="stSidebar"] .st-key-delete_batch_trigger
        button:not(:disabled):hover {{
          background:rgba(155,61,54,.42) !important;
          border-color:rgba(255,214,210,.60) !important;
        }}
        /* A popover opened from a sidebar widget is portalled to the page
           body, where it keeps the sidebar's brand background but the main
           dark text colour. Restyle it as a normal page-surface card so the
           confirmation stays readable. */
        [data-testid="stPopoverBody"] {{
          background:var(--mdcs-surface) !important;
          border:1px solid var(--mdcs-border) !important;
          border-radius:.85rem;
          box-shadow:0 18px 44px var(--mdcs-shadow);
          width:min(23rem, 92vw) !important;
          max-width:min(23rem, 92vw) !important;
        }}
        /* A popover trigger in the main column is not an
           [data-testid="stButton"], so not one of the button rules above
           reaches it. Left to Streamlit it took the theme's dark primary
           as its background and kept the page's near-black text colour for
           its label: a solid dark patch beside the book's title with an
           invisible word in it. Deleting a book is also not an action that
           should be the loudest thing on the page, so it is drawn as the
           quiet twin of the button next to it and only turns dangerous
           under the hand that is reaching for it.
        */
        [data-testid="stMainBlockContainer"] [data-testid="stPopover"] button,
        [data-testid="stMainBlockContainer"] [data-testid="stPopoverButton"] {{
          background:var(--mdcs-surface) !important;
          border:1px solid var(--mdcs-border) !important;
          color:var(--mdcs-text) !important;
          font-weight:600;
        }}
        [data-testid="stMainBlockContainer"] [data-testid="stPopover"] button * {{
          color:var(--mdcs-text) !important;
          fill:var(--mdcs-text) !important;
        }}
        [data-testid="stMainBlockContainer"] [data-testid="stPopover"]
        button:hover,
        [data-testid="stMainBlockContainer"] [data-testid="stPopover"]
        button[aria-expanded="true"] {{
          background:{colors["danger_tint"]} !important;
          border-color:{colors["danger_edge"]} !important;
          color:var(--mdcs-danger) !important;
        }}
        [data-testid="stMainBlockContainer"] [data-testid="stPopover"]
        button:hover *,
        [data-testid="stMainBlockContainer"] [data-testid="stPopover"]
        button[aria-expanded="true"] * {{
          color:var(--mdcs-danger) !important;
          fill:var(--mdcs-danger) !important;
        }}
        /* The same omission drew the progress rail. A book that has not
           been counted yet is at zero, and an unstyled rail took a dark
           fill for its empty track — so "Counting the pages…" sat above a
           bar that looked completely full. The track is the page's quiet
           surface and only the read part carries the accent, which is what
           makes nought look like nought.
        */
        [data-testid="stProgressBarTrack"] {{
          background:var(--mdcs-surface-alt) !important;
          border:1px solid var(--mdcs-border) !important;
          border-radius:999px !important;
          overflow:hidden !important;
        }}
        /* The filled half is a full-width block slid into view from the
           left, not a box that grows, so it is the track's clipping that
           makes nought read as nought — which is why the rule above keeps
           the overflow it was given. */
        [data-testid="stProgressBarTrack"] > div {{
          background:var(--mdcs-accent) !important;
        }}
        /* The delete confirmation opens over the page, not the sidebar. */
        .st-key-delete_batch_confirm button:not(:disabled) {{
          background:var(--mdcs-danger) !important;
          border-color:var(--mdcs-danger) !important;
        }}
        .st-key-delete_batch_confirm button:not(:disabled) * {{
          color:#FFFFFF !important;
        }}
        /* The cloud pipeline's book deletion commits with a keyed button
           of its own, and that deletion is not recoverable. */
        [class*="st-key-cloud_book_delete_commit_"] button:not(:disabled),
        [class*="st-key-cloud_open_delete_commit_"] button:not(:disabled) {{
          background:var(--mdcs-danger) !important;
          border-color:var(--mdcs-danger) !important;
        }}
        [class*="st-key-cloud_book_delete_commit_"] button:not(:disabled) *,
        [class*="st-key-cloud_open_delete_commit_"] button:not(:disabled) * {{
          color:#FFFFFF !important;
        }}
        .mdcs-danger-note {{
          color:var(--mdcs-danger) !important;
          font-size:.8rem; font-weight:700; margin:0 0 .35rem;
        }}
        [data-testid="stDataFrame"], [data-testid="stTable"] {{
          border:1px solid var(--mdcs-border);
          border-radius:.8rem; overflow:hidden;
        }}
        @media (max-width: 900px) {{
          [data-testid="stMainBlockContainer"] {{
            padding-top:1.25rem;
          }}
          .st-key-mdcs_source_pane {{
            position:static;
          }}
          .st-key-mdcs_source_pane iframe {{
            min-height:520px;
          }}
          [class*="st-key-native_block_special_passage_"] {{
            margin-left:0;
          }}
        }}
        hr {{ border-color:var(--mdcs-border) !important; }}
        small, .stCaption {{ color:var(--mdcs-muted) !important; }}

        /* The appearance switch sits on the always-dark brand panel; give
           its track states enough presence to read at a glance. */
        [data-testid="stSidebar"] [data-baseweb="checkbox"] > div:first-child {{
          background: rgba(255,255,255,.30);
        }}
        [data-testid="stSidebar"] [data-baseweb="checkbox"]:has(input:checked)
        > div:first-child {{
          background: #A6AC80;
        }}
        [data-testid="stTooltipContent"],
        [data-baseweb="tooltip"] {{
          background: var(--mdcs-surface) !important;
          color: var(--mdcs-text) !important;
          border: 1px solid var(--mdcs-border);
          box-shadow: 0 10px 28px var(--mdcs-shadow);
        }}
        [data-testid="stToast"] {{
          background: var(--mdcs-surface) !important;
          color: var(--mdcs-text) !important;
          border: 1px solid var(--mdcs-border);
        }}
        html {{
          scrollbar-color: var(--mdcs-border) transparent;
        }}
        @media (prefers-reduced-motion: no-preference) {{
          .stApp,
          [data-testid="stSidebar"],
          [data-testid="stHeader"],
          [data-testid="stMetric"],
          [data-testid="stVerticalBlockBorderWrapper"],
          [data-testid="stExpander"],
          .mdcs-step, .mdcs-ready, .mdcs-empty {{
            transition: background-color .18s ease, color .18s ease,
                        border-color .18s ease;
          }}
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )
