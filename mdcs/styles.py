from __future__ import annotations

import streamlit as st


BRAND = "#464836"


def apply_theme(dark_mode: bool) -> None:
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
            "shadow": "rgba(0,0,0,.22)",
        }
    else:
        colors = {
            "page": "#F6F6F2",
            "surface": "#FFFFFF",
            "surface_alt": "#ECEDE7",
            "text": "#20221E",
            "muted": "#696D64",
            "border": "#D8DAD2",
            "input": "#FFFFFF",
            "success": "#2E6A45",
            "warning": "#916A24",
            "danger": "#9B3D36",
            "shadow": "rgba(34,37,31,.08)",
        }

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
          --mdcs-shadow: {colors["shadow"]};
        }}

        html, body, [data-testid="stAppViewContainer"], .stApp {{
          background: var(--mdcs-page);
          color: var(--mdcs-text);
        }}
        [data-testid="stHeader"] {{ background: transparent; }}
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
        .mdcs-logo {{
          border: 1px solid rgba(255,255,255,.25);
          border-radius: .8rem;
          padding: .85rem .9rem;
          margin: .25rem 0 1.15rem;
        }}
        .mdcs-logo strong {{
          display:block; font-size:1.35rem; letter-spacing:.06em;
          color:#F7F7F2 !important;
        }}
        .mdcs-logo span {{
          opacity:.78; font-size:.8rem; line-height:1.3;
          color:#F7F7F2 !important;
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
        [data-testid="stAlert"] {{ border-radius:.7rem; }}
        [data-testid="stButton"] button[kind="primary"],
        [data-testid="stDownloadButton"] button[kind="primary"] {{
          background:{BRAND};
          border-color:{BRAND};
          color:#fff;
        }}
        [data-testid="stButton"] button[kind="primary"] *,
        [data-testid="stDownloadButton"] button[kind="primary"] * {{
          color:#fff !important;
        }}
        [data-testid="stButton"] button[kind="primary"]:hover,
        [data-testid="stDownloadButton"] button[kind="primary"]:hover {{
          background:#5A5D48;
          border-color:#5A5D48;
          color:#fff;
        }}
        button:focus-visible, input:focus-visible, textarea:focus-visible,
        [role="radio"]:focus-visible {{
          outline:3px solid #A6AC80 !important;
          outline-offset:2px;
        }}
        [data-testid="stButton"] button[kind="secondary"],
        [data-testid="stDownloadButton"] button[kind="secondary"] {{
          background:var(--mdcs-surface);
          border-color:var(--mdcs-border);
          color:var(--mdcs-text);
        }}
        [data-testid="stButton"] button:disabled,
        [data-testid="stDownloadButton"] button:disabled {{
          background:var(--mdcs-surface-alt) !important;
          border-color:var(--mdcs-border) !important;
          color:var(--mdcs-muted) !important;
          opacity:.72;
        }}
        [data-testid="stButton"] button:disabled *,
        [data-testid="stDownloadButton"] button:disabled * {{
          color:var(--mdcs-muted) !important;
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
        </style>
        """,
        unsafe_allow_html=True,
    )
