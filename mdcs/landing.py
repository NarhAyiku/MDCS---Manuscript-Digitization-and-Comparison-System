from __future__ import annotations

import base64
import os
from functools import lru_cache
from pathlib import Path

import streamlit as st

from mdcs.core import PRODUCT_EBOOK, PRODUCT_MANUSCRIPT
from mdcs.styles import BRAND, BRAND_MARK, BRAND_SERIF, brand_logo_uri


#: The landing is a three-panel walk, ordered around the app's defining
#: choice: select the right workspace, understand its process, then try one
#: representative task from each side before entering.
LANDING_STEPS = ("Choose a path", "See the process", "Try the review")
_ASSETS = Path(__file__).resolve().parent.parent / "assets" / "landing"
# The demo sentence carries one visible mistake so a visitor can experience a
# correction without any manuscript photograph, AI call, or saved state.
_DEMO_SENTENCE = "The scribe wr0te each line with care."
_DEMO_MISTAKE = "wr0te"
_ATTRIBUTION = (
    "Page images: J. G. Christaller, *A Grammar of the Asante and Fante "
    "Language called Tshi (Chwee, Twi)*, Basel 1875 — public domain, "
    "Internet Archive. Backdrop: Adinkra cloth collected in 1825, the "
    "earliest known dated example — public domain, Wikimedia Commons."
)
def should_show_landing() -> bool:
    """The landing greets each new browser session until the visitor enters.

    Automated tests and power users skip it with MDCS_SKIP_LANDING=1 so the
    workspace remains directly scriptable.
    """
    if os.environ.get("MDCS_SKIP_LANDING") == "1":
        return False
    return not bool(st.session_state.get("workspace_entered"))


@lru_cache(maxsize=8)
def _asset_uri(name: str) -> str | None:
    """Landing images ship in the repository and are embedded as data URIs.

    Streamlit only serves files it knows about, and the landing must keep
    working from any install path, so the bytes travel inside the page. A
    missing asset degrades to text rather than a broken image.
    """
    path = _ASSETS / name
    try:
        payload = path.read_bytes()
    except OSError:
        return None
    return "data:image/jpeg;base64," + base64.b64encode(payload).decode()


def _enter_workspace(destination: str | None = None) -> None:
    """Leave the landing for the Manuscript Workspace.

    Every landing button runs this as an on_click callback, so the state is
    already set when the script body next runs. Rerunning from inside the
    script instead would abandon a half-drawn page and leave the previous
    panel's widgets stranded in the element tree.

    The product is named explicitly rather than left to whatever was open
    before: this landing is the home chooser both products exit to, so a
    door must always open the product it is labelled with.
    """
    st.session_state["workspace_entered"] = True
    st.session_state["pending_app_mode"] = "manuscript"
    st.session_state["pending_app_mode"] = PRODUCT_MANUSCRIPT
    if destination:
        # app.py applies pending_navigation before the sidebar radio is
        # created, so entering from the landing can open any section.
        st.session_state["pending_navigation"] = destination


def _enter_ebook_studio() -> None:
    """Enter the app on its E-Book Studio side, skipping the workspace.

    The studio is MDCS's other product: photographs of a hard-copy book in,
    a finished e-book out. app.py applies pending_app_mode before either
    shell is drawn.
    """
    st.session_state["workspace_entered"] = True
    st.session_state["pending_app_mode"] = PRODUCT_EBOOK


def _go_to_step(step: int) -> None:
    st.session_state["landing_step"] = step


def _apply_landing_styles(active_step: int) -> None:
    logo = brand_logo_uri()
    brand_mark = logo or BRAND_MARK.format(stroke=BRAND.replace("#", "%23"))
    mark_background = "transparent" if logo else "#F7F7F2"
    mark_size = "100% 100%" if logo else "2.1rem 2.1rem"
    cloth = _asset_uri("adinkra_1825.jpg")
    hero_layers = (
        f"linear-gradient(115deg, rgba(52,54,40,.94), rgba(70,72,54,.86)), "
        f'url("{cloth}")'
        if cloth
        else f"linear-gradient(115deg, #343628, {BRAND})"
    )
    st.markdown(
        f"""
        <style>
        /* The workspace sidebar carries batch and navigation controls that
           mean nothing before the visitor enters, so the landing hides the
           whole panel and the arrow that would reopen it. */
        [data-testid="stSidebar"],
        [data-testid="stExpandSidebarButton"] {{
          display: none !important;
        }}
        [data-testid="stMainBlockContainer"] {{
          max-width: 1080px;
          padding-top: 1.6rem;
        }}

        /* ---- Hero ------------------------------------------------------ */
        .mdcs-landing-hero {{
          position: relative;
          border-radius: 1.1rem;
          padding: 1.8rem 2.1rem 1.7rem;
          margin-bottom: 1.1rem;
          background: {hero_layers};
          background-size: cover;
          background-position: center;
          box-shadow: 0 18px 44px var(--mdcs-shadow);
          overflow: hidden;
        }}
        .mdcs-landing-hero__mark {{
          display: block;
          width: 3.15rem;
          height: 3.15rem;
          border-radius: .85rem;
          margin-bottom: .8rem;
          background-color: {mark_background};
          background-image: url("{brand_mark}");
          background-repeat: no-repeat;
          background-position: center;
          background-size: {mark_size};
          box-shadow: 0 2px 12px rgba(0,0,0,.35);
        }}
        .mdcs-landing-hero strong {{
          display: block;
          font-family: {BRAND_SERIF};
          font-size: 2.25rem;
          line-height: 1.05;
          letter-spacing: .12em;
          color: #F9F9F4;
        }}
        .mdcs-landing-hero em {{
          display: block;
          margin-top: .45rem;
          font-style: normal;
          font-size: .74rem;
          font-weight: 700;
          letter-spacing: .12em;
          text-transform: uppercase;
          color: rgba(247,247,242,.78);
        }}
        /* The claim the whole page has to defend, set larger than the body
           copy so it reads before anything else. */
        .mdcs-landing-hero .mdcs-claim {{
          margin: .95rem 0 0;
          max-width: 640px;
          font-family: {BRAND_SERIF};
          font-size: 1.55rem;
          line-height: 1.24;
          color: #FFFDF5 !important;
        }}
        .mdcs-landing-hero p {{
          margin: .65rem 0 0;
          max-width: 620px;
          font-size: 1.04rem;
          line-height: 1.55;
          color: rgba(249,249,244,.92) !important;
        }}
        .mdcs-landing-hero__pills {{
          display: flex;
          flex-wrap: wrap;
          gap: .45rem;
          margin-top: 1.15rem;
        }}
        .mdcs-landing-hero__pills span {{
          padding: .3rem .7rem;
          border-radius: 999px;
          border: 1px solid rgba(247,247,242,.38);
          background: rgba(247,247,242,.10);
          color: #F7F7F2;
          font-size: .8rem;
          font-weight: 700;
        }}

        /* ---- Section headings ------------------------------------------ */
        .mdcs-eyebrow {{
          margin: 1.9rem 0 .35rem;
          font-size: .72rem;
          font-weight: 800;
          letter-spacing: .16em;
          text-transform: uppercase;
          color: var(--mdcs-muted);
        }}
        .mdcs-section-title {{
          margin: 0 0 .9rem;
          font-family: {BRAND_SERIF};
          font-size: 1.5rem;
          line-height: 1.2;
        }}

        /* ---- The two doors --------------------------------------------- */
        /* The app has two unrelated sides. A visitor should be able to pick
           theirs without reading a paragraph, so each door states the thing
           it takes in and the thing it hands back. */
        .mdcs-door {{
          background: var(--mdcs-surface);
          border: 1px solid var(--mdcs-border);
          border-radius: 1rem;
          border-top: 4px solid {BRAND};
          padding: 1.3rem 1.35rem 1.1rem;
          min-height: 21.5rem;
          box-shadow: 0 10px 28px var(--mdcs-shadow);
        }}
        .mdcs-door--gold {{ border-top-color: #B98A2C; }}
        .mdcs-door__kicker {{
          font-size: .72rem;
          font-weight: 800;
          letter-spacing: .14em;
          text-transform: uppercase;
          color: var(--mdcs-muted);
        }}
        .mdcs-door h4 {{
          margin: .35rem 0 .55rem;
          font-family: {BRAND_SERIF};
          font-size: 1.28rem;
          line-height: 1.2;
        }}
        .mdcs-door p {{
          margin: 0 0 .75rem;
          color: var(--mdcs-muted);
          font-size: .93rem;
          line-height: 1.5;
        }}
        .mdcs-door ul {{
          margin: .75rem 0 1rem;
          padding-left: 1.15rem;
          color: var(--mdcs-text);
          font-size: .88rem;
          line-height: 1.55;
        }}
        .mdcs-door li {{ margin-bottom: .35rem; }}
        .mdcs-door__output {{
          margin-top: 1rem !important;
          padding-top: .8rem;
          border-top: 1px solid var(--mdcs-border);
          color: var(--mdcs-text) !important;
          font-weight: 700;
        }}
        .mdcs-door__flow {{
          display: flex;
          align-items: center;
          gap: .5rem;
          flex-wrap: wrap;
          font-size: .82rem;
          font-weight: 700;
        }}
        .mdcs-door__flow i {{
          font-style: normal;
          padding: .22rem .6rem;
          border-radius: 999px;
          border: 1px solid var(--mdcs-border);
          background: var(--mdcs-surface-alt);
        }}
        .mdcs-door__flow u {{
          text-decoration: none;
          color: var(--mdcs-muted);
        }}

        /* ---- Comparison table ------------------------------------------ */
        .mdcs-compare {{
          width: 100%;
          border-collapse: separate;
          border-spacing: 0;
          font-size: .9rem;
          background: var(--mdcs-surface);
          border: 1px solid var(--mdcs-border);
          border-radius: .9rem;
          overflow: hidden;
          box-shadow: 0 8px 24px var(--mdcs-shadow);
        }}
        .mdcs-compare th, .mdcs-compare td {{
          padding: .7rem .9rem;
          text-align: left;
          vertical-align: top;
          border-bottom: 1px solid var(--mdcs-border);
        }}
        .mdcs-compare tr:last-child th,
        .mdcs-compare tr:last-child td {{ border-bottom: 0; }}
        .mdcs-compare thead th {{
          font-size: .72rem;
          letter-spacing: .12em;
          text-transform: uppercase;
          color: var(--mdcs-muted);
          background: var(--mdcs-surface-alt);
        }}
        .mdcs-compare tbody th {{
          font-weight: 700;
          width: 26%;
          color: var(--mdcs-text);
        }}
        .mdcs-compare td.mdcs-manuscript {{
          background: color-mix(in srgb, {BRAND} 7%, transparent);
        }}
        .mdcs-compare td.mdcs-ebook {{
          background: color-mix(in srgb, #B98A2C 7%, transparent);
        }}
        .mdcs-compare-wrap {{ overflow-x: auto; }}

        /* ---- Cards ------------------------------------------------------ */
        .mdcs-landing-card {{
          background: var(--mdcs-surface);
          border: 1px solid var(--mdcs-border);
          border-radius: .9rem;
          padding: 1.1rem 1.2rem;
          min-height: 10.5rem;
          box-shadow: 0 8px 24px var(--mdcs-shadow);
        }}
        .mdcs-landing-card strong {{
          display: block;
          margin-bottom: .3rem;
        }}
        .mdcs-landing-card span {{
          color: var(--mdcs-muted);
          font-size: .92rem;
          line-height: 1.5;
        }}
        .mdcs-process-step {{
          display: grid;
          grid-template-columns: 2.2rem 1fr;
          gap: .8rem;
          align-items: start;
          margin-bottom: .7rem;
          padding: .9rem 1rem;
          border: 1px solid var(--mdcs-border);
          border-radius: .8rem;
          background: var(--mdcs-surface);
        }}
        .mdcs-process-step b {{
          display: grid;
          place-items: center;
          width: 2.2rem;
          height: 2.2rem;
          border-radius: 999px;
          background: {BRAND};
          color: #FFFFFF;
        }}
        .mdcs-process-step--gold b {{ background: #B98A2C; }}
        .mdcs-process-step strong {{ display: block; margin-bottom: .2rem; }}
        .mdcs-process-step span {{
          color: var(--mdcs-muted);
          font-size: .88rem;
          line-height: 1.45;
        }}
        .mdcs-landing-photo {{
          display: block;
          width: 100%;
          max-width: 330px;
          margin: 0 auto;
          border: 10px solid #FDFDFB;
          border-bottom-width: 2.6rem;
          border-radius: .3rem;
          box-shadow: 0 16px 38px var(--mdcs-shadow);
          transform: rotate(-2.2deg);
        }}
        .mdcs-landing-photo--right {{ transform: rotate(1.8deg); }}
        .mdcs-landing-photo-caption {{
          text-align: center;
          margin-top: .8rem;
          color: var(--mdcs-muted);
          font-size: .82rem;
        }}

        /* ---- Buttons ---------------------------------------------------- */
        /* The E-Book Studio door is the gold path throughout. */
        .st-key-landing_door_ebook button,
        .st-key-landing_how_ebook button,
        .st-key-landing_try_ebook button {{
          border-radius: 999px !important;
          background: linear-gradient(115deg, #B98A2C, #9A6F1E) !important;
          border: 1px solid rgba(185,138,44,.65) !important;
          font-weight: 700 !important;
        }}
        .st-key-landing_door_ebook button *,
        .st-key-landing_how_ebook button *,
        .st-key-landing_try_ebook button * {{
          color: #FFFDF5 !important;
        }}
        .st-key-landing_door_ebook button:hover,
        .st-key-landing_how_ebook button:hover,
        .st-key-landing_try_ebook button:hover {{
          filter: brightness(1.07);
        }}
        .st-key-landing_door_manuscript button,
        .st-key-landing_how_manuscript button,
        .st-key-landing_try_manuscript button {{
          border-radius: 999px !important;
          font-weight: 700 !important;
        }}
        /* Stepper buttons: the active page keeps the brand fill so the
           1 · 2 · 3 position always reads at a glance. */
        .st-key-landing_step_{active_step} button {{
          background: {BRAND} !important;
          border-color: {BRAND} !important;
        }}
        .st-key-landing_step_{active_step} button * {{
          color: #FFFFFF !important;
        }}

        /* ---- Motion ------------------------------------------------------ */
        /* Content glides up as each landing page appears, the hero mark
           floats gently, and cards lift under the pointer. Every animation
           is confined to visitors who allow motion. */
        @media (prefers-reduced-motion: no-preference) {{
          @keyframes mdcs-fade-up {{
            from {{ opacity: 0; transform: translateY(14px); }}
            to {{ opacity: 1; transform: translateY(0); }}
          }}
          @keyframes mdcs-drift {{
            from {{ transform: translateY(0); }}
            to {{ transform: translateY(-6px); }}
          }}
          .mdcs-landing-hero,
          [data-testid="stMainBlockContainer"] h1,
          .mdcs-subtitle,
          .mdcs-door,
          .mdcs-compare-wrap,
          .mdcs-landing-photo-frame {{
            animation: mdcs-fade-up .55s ease-out both;
          }}
          .mdcs-landing-card {{
            animation: mdcs-fade-up .55s ease-out both;
            transition: transform .22s ease, box-shadow .22s ease;
          }}
          .mdcs-landing-card:hover,
          .mdcs-door:hover {{
            transform: translateY(-4px);
            box-shadow: 0 16px 34px var(--mdcs-shadow);
          }}
          .mdcs-door {{ transition: transform .22s ease, box-shadow .22s ease; }}
          .mdcs-anim-1 {{ animation-delay: .08s; }}
          .mdcs-anim-2 {{ animation-delay: .18s; }}
          .mdcs-anim-3 {{ animation-delay: .28s; }}
          .mdcs-anim-4 {{ animation-delay: .38s; }}
          .mdcs-landing-hero__mark {{
            animation: mdcs-drift 3.2s ease-in-out infinite alternate;
          }}
          .mdcs-landing-photo {{
            transition: transform .3s ease;
          }}
          .mdcs-landing-photo:hover {{
            transform: rotate(0deg) scale(1.02);
          }}
        }}

        @media (max-width: 760px) {{
          .mdcs-landing-hero {{ padding: 1.2rem 1.05rem 1.1rem; }}
          .mdcs-landing-hero__mark {{
            width: 2.55rem;
            height: 2.55rem;
            margin-bottom: .6rem;
          }}
          .mdcs-landing-hero strong {{ font-size: 1.75rem; }}
          .mdcs-landing-hero em {{ font-size: .62rem; }}
          .mdcs-landing-hero .mdcs-claim {{
            margin-top: .7rem;
            font-size: 1.18rem;
          }}
          .mdcs-landing-hero p {{
            margin-top: .5rem;
            font-size: .88rem;
            line-height: 1.42;
          }}
          .mdcs-landing-hero__pills {{ gap: .3rem; margin-top: .75rem; }}
          .mdcs-landing-hero__pills span {{
            padding: .22rem .5rem;
            font-size: .7rem;
          }}
          div[data-testid="stHorizontalBlock"]:has(.st-key-landing_step_0) {{
            flex-wrap: nowrap !important;
            gap: .3rem !important;
          }}
          div[data-testid="stHorizontalBlock"]:has(.st-key-landing_step_0)
          > div[data-testid="stColumn"] {{
            flex: 1 1 0 !important;
            width: auto !important;
            min-width: 0 !important;
          }}
          div[data-testid="stHorizontalBlock"]:has(.st-key-landing_step_0)
          button {{
            min-height: 2.6rem;
            padding: .32rem .25rem !important;
          }}
          div[data-testid="stHorizontalBlock"]:has(.st-key-landing_step_0)
          button p {{ font-size: .7rem !important; }}
          .mdcs-door {{ min-height: 0; }}
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_hero() -> None:
    st.markdown(
        """
        <div class="mdcs-landing-hero">
          <span class="mdcs-landing-hero__mark"></span>
          <strong>MDCS</strong>
          <em>Manuscript Digitization &amp; Comparison System</em>
          <p class="mdcs-claim">One home. Two independent products.</p>
          <p>Choose the path that matches the pages in front of you. Turn a
          printed book into a clean e-book, or preserve and compare a
          manuscript where every word and mark matters.</p>
          <div class="mdcs-landing-hero__pills">
            <span>📜 Manuscript Workspace</span>
            <span>📖 E-Book Studio</span>
            <span>🔎 Human review before final use</span>
            <span>🌍 Source characters preserved</span>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_stepper(active_step: int) -> None:
    columns = st.columns(len(LANDING_STEPS))
    for index, (column, title) in enumerate(zip(columns, LANDING_STEPS)):
        with column:
            st.button(
                f"{index + 1} · {title}",
                key=f"landing_step_{index}",
                width="stretch",
                on_click=_go_to_step,
                args=(index,),
            )


def _feature_cards(cards: tuple[tuple[str, str], ...]) -> None:
    columns = st.columns(len(cards))
    for index, (column, (title, message)) in enumerate(zip(columns, cards)):
        column.markdown(
            f"""
            <div class="mdcs-landing-card mdcs-anim-{index + 1}">
              <strong>{title}</strong>
              <span>{message}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )


def _process_steps(
    cards: tuple[tuple[str, str], ...], *, gold: bool = False
) -> None:
    """Compact vertical steps for one of the two workspace paths."""
    modifier = " mdcs-process-step--gold" if gold else ""
    for index, (title, message) in enumerate(cards, start=1):
        st.markdown(
            f"""
            <div class="mdcs-process-step{modifier} mdcs-anim-{index}">
              <b>{index}</b>
              <div><strong>{title}</strong><span>{message}</span></div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def _section(eyebrow: str, title: str) -> None:
    """A labelled section heading, used to keep the page scannable."""
    st.markdown(
        f'<p class="mdcs-eyebrow">{eyebrow}</p>'
        f'<p class="mdcs-section-title">{title}</p>',
        unsafe_allow_html=True,
    )


def _render_doors() -> None:
    """Two unrelated jobs, side by side, each with its own entrance."""
    manuscript_column, book_column = st.columns(2, gap="large")
    with manuscript_column:
        st.markdown(
            """
            <div class="mdcs-door mdcs-anim-1">
              <p class="mdcs-door__kicker">Manuscript Workspace</p>
              <h4>Preserve and compare a manuscript</h4>
              <p>Choose this path when the exact wording, spelling, symbol,
              or difference from another edition matters.</p>
              <ul>
                <li>Review every section beside its photograph.</li>
                <li>Keep uncertain repairs separate from accepted text.</li>
                <li>Compare your transcription with a published version.</li>
              </ul>
              <p class="mdcs-door__output">You get: reviewed text, a
              difference report, and publication-ready exports.</p>
              <div class="mdcs-door__flow">
                <i>Source photographs</i><u>→</u><i>Verified edition</i>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.button(
            "📜 Open the Manuscript Workspace",
            key="landing_door_manuscript",
            width="stretch",
            on_click=_enter_workspace,
        )
    with book_column:
        st.markdown(
            """
            <div class="mdcs-door mdcs-door--gold mdcs-anim-1">
              <p class="mdcs-door__kicker">E-Book Studio</p>
              <h4>Turn a printed book into an e-book</h4>
              <p>Choose this path when you want an accessible digital copy
              of a hard-copy book, without manuscript comparison tools.</p>
              <ul>
                <li>Upload a whole run of photographed pages.</li>
                <li>Check page order, printed numbers, and missing pages.</li>
                <li>Assemble chapters and a fresh table of contents.</li>
              </ul>
              <p class="mdcs-door__output">You get: an ordered Word or PDF
              e-book that follows the printed original.</p>
              <div class="mdcs-door__flow">
                <i>Book photographs</i><u>→</u><i>Word or PDF</i>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.button(
            "📖 Open the E-Book Studio",
            key="landing_door_ebook",
            width="stretch",
            on_click=_enter_ebook_studio,
        )


def _render_comparison() -> None:
    """Make the boundary between the two workspaces explicit."""
    rows = (
        (
            "Best for",
            "Unique, handwritten, fragile, annotated, or historically "
            "important pages.",
            "Printed books that need a clean, searchable digital copy.",
        ),
        (
            "Primary goal",
            "Preserve the exact source and make every editorial difference "
            "reviewable.",
            "Rebuild the book in the correct order and format it for reading.",
        ),
        (
            "Human review",
            "Character-by-character checking and explicit decisions between "
            "the manuscript and a published edition.",
            "Page-order, heading, missing-page, and final-format checks.",
        ),
        (
            "Main outputs",
            "Verified transcription, comparison report, Word, PDF, HTML, "
            "Markdown, and text.",
            "An assembled Word or PDF e-book with page order and structure.",
        ),
        (
            "Use this when",
            "The page itself is the authority and silent rewriting would be "
            "a serious error.",
            "The content is already a printed book and the goal is a usable "
            "digital edition.",
        ),
        (
            "What leaves this machine",
            "Reading starts only when you choose it, and only the selected "
            "photographs are sent to the reading service.",
            "The same: only the selected photographs are sent, and only "
            "once you start the reading.",
        ),
    )
    body = "".join(
        f"<tr><th>{label}</th>"
        f'<td class="mdcs-manuscript">{them}</td>'
        f'<td class="mdcs-ebook">{us}</td></tr>'
        for label, them, us in rows
    )
    st.markdown(
        f"""
        <div class="mdcs-compare-wrap mdcs-anim-2">
          <table class="mdcs-compare">
            <thead>
              <tr><th></th><th>Manuscript Workspace</th>
              <th>E-Book Studio</th></tr>
            </thead>
            <tbody>{body}</tbody>
          </table>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _framed_photo(name: str, caption: str, *, right: bool = False) -> bool:
    uri = _asset_uri(name)
    if uri is None:
        return False
    tilt = " mdcs-landing-photo--right" if right else ""
    st.markdown(
        f"""
        <div class="mdcs-landing-photo-frame mdcs-anim-2">
          <img class="mdcs-landing-photo{tilt}" src="{uri}"
               alt="{caption}" />
          <p class="mdcs-landing-photo-caption">{caption}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    return True


def _render_what_we_do() -> None:
    st.title("Choose your path")
    st.markdown(
        '<p class="mdcs-subtitle">MDCS contains two separate workspaces. '
        "Start with the kind of source you have and the result you need; "
        "each path keeps its own batches, tools, and outputs.</p>",
        unsafe_allow_html=True,
    )

    _section("Start here", "What is in front of you?")
    _render_doors()

    _section("At a glance", "The difference between the two workspaces")
    _render_comparison()

    _section("Clear boundary", "What each product protects on its own")
    text_column, photo_column = st.columns((7, 4), gap="large")
    with text_column:
        st.markdown(
            "Each product keeps its own batches, page selection, progress, "
            "review checks, and downloads. A manuscript batch never appears "
            "inside E-Book Studio, and an e-book never appears in manuscript "
            "comparison or export. To leave either product, return to this "
            "home chooser; there is no direct switch between them."
        )
        st.markdown(
            "Both products protect source characters. MDCS began with Twi, "
            "Ga, and Ewe material, so distinctions such "
            "as **Ɔ/O, ɛ/e, and ŋ/n** are treated as meaningful from reading "
            "through export. The same source-faithful rule applies to every "
            "language and alphabet."
        )
    with photo_column:
        _framed_photo(
            "title_1875.jpg",
            "Christaller's Twi grammar, Basel 1875 — the kind of printed "
            "text MDCS brings back as a soft copy.",
        )


def _render_how_it_works() -> None:
    st.title("See the process")
    st.markdown(
        '<p class="mdcs-subtitle">Both paths begin with page photographs, '
        "then separate because a manuscript whose exact wording matters "
        "needs different decisions from a printed book.</p>",
        unsafe_allow_html=True,
    )

    manuscript_column, book_column = st.columns(2, gap="large")
    with manuscript_column:
        _section("Manuscript Workspace", "From source page to reviewed edition")
        _process_steps(
            (
                (
                    "Read the source",
                    "Import photographs in a batch and create a structured "
                    "reading without replacing earlier human work.",
                ),
                (
                    "Verify every section",
                    "Check every section beside the source; uncertain or "
                    "reconstructed wording remains a proposal.",
                ),
                (
                    "Compare and publish",
                    "Review each difference against a published edition, "
                    "then export only the wording you accepted.",
                ),
            )
        )
        st.button(
            "📜 Start manuscript work",
            key="landing_how_manuscript",
            width="stretch",
            on_click=_enter_workspace,
        )
    with book_column:
        _section("E-Book Studio", "From printed pages to a digital book")
        _process_steps(
            (
                (
                    "Read the book",
                    "Upload the photographed pages of one printed book and "
                    "read them as a batch.",
                ),
                (
                    "Restore its structure",
                    "Use printed page numbers, headings, and gap checks to "
                    "restore the book's order and structure.",
                ),
                (
                    "Build the e-book",
                    "Create an ordered Word or PDF e-book with a fresh table "
                    "of contents.",
                ),
            ),
            gold=True,
        )
        st.button(
            "📖 Start an e-book",
            key="landing_how_ebook",
            width="stretch",
            on_click=_enter_ebook_studio,
        )

    # This sentence is a disclosure, not marketing: it must keep saying that
    # page photographs leave this machine, and when. Reading is the only step
    # that transmits anything, and it never starts on its own.
    st.info(
        "Reading starts only when you choose it, and only the selected "
        "photographs are sent to the reading service. A failed reading "
        "leaves saved text untouched, and the final wording remains yours "
        "to review.",
        icon="🔎",
    )


def _render_try_it() -> None:
    st.title("Try the review")
    st.markdown(
        '<p class="mdcs-subtitle">Try one representative decision from '
        "each workspace. Nothing here is uploaded or saved.</p>",
        unsafe_allow_html=True,
    )

    manuscript_column, book_column = st.columns(2, gap="large")
    with manuscript_column:
        st.markdown("#### 📜 Manuscript: protect the wording")
        st.caption(
            "The reader drafted this line with one mistake. Correct it the "
            "way the source page requires."
        )
        demo_text = st.text_area(
            "Drafted line",
            value=_DEMO_SENTENCE,
            key="landing_demo_edit",
            label_visibility="collapsed",
        )
        if _DEMO_MISTAKE in demo_text:
            st.info(
                "Hint: look closely at “wr0te” — a zero has slipped in "
                "where the letter o belongs.",
                icon="🔍",
            )
        else:
            st.success(
                "Fixed. In the workspace this correction is saved with the "
                "page's history, next to the photograph it came from.",
                icon="✅",
            )

        st.markdown("#### Try it: decide a difference")
        st.caption(
            "The manuscript and the published book disagree on one word. "
            "You decide which wording the reviewed text keeps."
        )
        decision = st.radio(
            "Which wording should the reviewed text keep?",
            (
                "Manuscript: “The lamp was lit at dusk.”",
                "Book: “The lamp was lighted at dusk.”",
            ),
            key="landing_demo_decision",
        )
        kept = "lit" if decision.startswith("Manuscript") else "lighted"
        st.markdown(
            f"Reviewed text now reads: **The lamp was {kept} at dusk.**"
        )
        st.caption(
            "Every difference in a real comparison is decided this way — "
            "one at a time, by you."
        )
        st.button(
            "📜 Open the Manuscript Workspace",
            key="landing_try_manuscript",
            width="stretch",
            on_click=_enter_workspace,
        )

    with book_column:
        st.markdown("#### 📖 E-book: restore the page order")
        st.caption(
            "Three photographs arrived out of order. Their printed page "
            "numbers are 42, 40, and 41. Choose the finished reading order."
        )
        order = st.radio(
            "Which order should the e-book use?",
            (
                "40 → 41 → 42",
                "42 → 40 → 41",
            ),
            key="landing_demo_order",
        )
        if order.startswith("40"):
            st.success(
                "Correct. E-Book Studio follows the printed sequence and "
                "flags gaps before export.",
                icon="✅",
            )
        else:
            st.info(
                "That is upload order. E-Book Studio uses the printed page "
                "numbers to restore 40 → 41 → 42.",
                icon="🔢",
            )
        _framed_photo(
            "alphabet_1875.jpg",
            "Printed order and printed characters both remain visible for "
            "review.",
            right=True,
        )
        st.button(
            "📖 Open the E-Book Studio",
            key="landing_try_ebook",
            width="stretch",
            on_click=_enter_ebook_studio,
        )

    _section("Manuscript shortcuts", "Jump to a specific review stage")
    jump_columns = st.columns(3)
    jumps = (
        ("landing_try_import", "📥 Import pages", "Import & Review"),
        ("landing_try_compare", "📖 Compare with the book", "Compare & Review"),
        ("landing_try_export", "📄 Download copies", "Export"),
    )
    for column, (key, label, destination) in zip(jump_columns, jumps):
        with column:
            st.button(
                label,
                key=key,
                width="stretch",
                on_click=_enter_workspace,
                args=(destination,),
            )


def render_landing() -> None:
    if "landing_step" not in st.session_state:
        st.session_state["landing_step"] = 0
    active_step = int(st.session_state["landing_step"])

    _apply_landing_styles(active_step)

    _render_hero()
    _render_stepper(active_step)

    renderers = (_render_what_we_do, _render_how_it_works, _render_try_it)
    renderers[active_step]()

    st.divider()
    back_column, spacer, next_column = st.columns((1, 4, 1))
    with back_column:
        if active_step > 0:
            st.button(
                "← Back",
                key="landing_back",
                width="stretch",
                on_click=_go_to_step,
                args=(active_step - 1,),
            )
    with next_column:
        if active_step < len(LANDING_STEPS) - 1:
            st.button(
                "Next →",
                key="landing_next",
                width="stretch",
                on_click=_go_to_step,
                args=(active_step + 1,),
            )
        else:
            st.button(
                "Enter MDCS",
                key="landing_enter",
                type="primary",
                width="stretch",
                on_click=_enter_workspace,
            )
    st.caption(_ATTRIBUTION)
