from __future__ import annotations

import base64
import os
from functools import lru_cache
from pathlib import Path

import streamlit as st

from mdcs.styles import BRAND, BRAND_MARK, BRAND_SERIF, brand_logo_uri


#: The landing is a three-panel walk, ordered the way a visitor decides:
#: what this is, how it works, then a place to try it before entering.
LANDING_STEPS = ("What we do", "How it works", "Try it")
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
#: Published rates of overseas book-scanning services, quoted on the landing
#: so a visitor can weigh the alternative honestly. Both ends of the range
#: come from public price lists (per page, before per-book and freight fees).
_OUTSOURCED_PAGE_RATE = "$0.06 – $0.26 a page"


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
    """Leave the landing for the manuscript workspace.

    Every landing button runs this as an on_click callback, so the state is
    already set when the script body next runs. Rerunning from inside the
    script instead would abandon a half-drawn page and leave the previous
    panel's widgets stranded in the element tree.
    """
    st.session_state["workspace_entered"] = True
    if destination:
        # app.py applies pending_navigation before the sidebar radio is
        # created, so entering from the landing can open any section.
        st.session_state["pending_navigation"] = destination


def _enter_ebook_studio() -> None:
    """Enter the app on its E-Book Studio side, skipping the workspace.

    The studio is the second side of the app: photographs of a hard-copy
    book in, a finished e-book out. app.py applies pending_app_mode before
    either sidebar is created.
    """
    st.session_state["workspace_entered"] = True
    st.session_state["pending_app_mode"] = "ebook"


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
          padding: 2.6rem 2.4rem 2.4rem;
          margin-bottom: 1.1rem;
          background: {hero_layers};
          background-size: cover;
          background-position: center;
          box-shadow: 0 18px 44px var(--mdcs-shadow);
          overflow: hidden;
        }}
        .mdcs-landing-hero__mark {{
          display: block;
          width: 3.7rem;
          height: 3.7rem;
          border-radius: .85rem;
          margin-bottom: 1.1rem;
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
          font-size: 2.5rem;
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
          margin: 1.25rem 0 0;
          max-width: 640px;
          font-family: {BRAND_SERIF};
          font-size: 1.72rem;
          line-height: 1.24;
          color: #FFFDF5 !important;
        }}
        .mdcs-landing-hero p {{
          margin: .8rem 0 0;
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

        /* ---- The three zeros ------------------------------------------- */
        /* One committed claim per figure. These are the three things a
           visitor is actually afraid of when handing over a book. */
        .mdcs-stat-band {{
          display: grid;
          grid-template-columns: repeat(3, 1fr);
          gap: .9rem;
          margin: 0 0 1.4rem;
        }}
        .mdcs-stat {{
          background: var(--mdcs-surface);
          border: 1px solid var(--mdcs-border);
          border-radius: .9rem;
          padding: 1.1rem 1.2rem;
          box-shadow: 0 8px 24px var(--mdcs-shadow);
        }}
        .mdcs-stat b {{
          display: block;
          font-family: {BRAND_SERIF};
          font-size: 2.6rem;
          line-height: 1;
          color: {BRAND};
        }}
        .mdcs-stat strong {{
          display: block;
          margin: .5rem 0 .2rem;
          font-size: .95rem;
        }}
        .mdcs-stat span {{
          color: var(--mdcs-muted);
          font-size: .86rem;
          line-height: 1.45;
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
        .mdcs-compare td.mdcs-them {{ color: var(--mdcs-muted); }}
        .mdcs-compare td.mdcs-us {{
          font-weight: 600;
          background: color-mix(in srgb, {BRAND} 7%, transparent);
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
        /* The E-Book Studio door is the gold path throughout: the corner
           entry and the door button below read as the same action. */
        .st-key-landing_ebook_entry button,
        .st-key-landing_door_ebook button {{
          border-radius: 999px !important;
          background: linear-gradient(115deg, #B98A2C, #9A6F1E) !important;
          border: 1px solid rgba(185,138,44,.65) !important;
          font-weight: 700 !important;
        }}
        .st-key-landing_ebook_entry button *,
        .st-key-landing_door_ebook button * {{
          color: #FFFDF5 !important;
        }}
        .st-key-landing_ebook_entry button:hover,
        .st-key-landing_door_ebook button:hover {{
          filter: brightness(1.07);
        }}
        .st-key-landing_door_manuscript button {{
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
          .mdcs-stat,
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
          .mdcs-landing-hero {{ padding: 1.8rem 1.4rem; }}
          .mdcs-landing-hero strong {{ font-size: 1.9rem; }}
          .mdcs-landing-hero .mdcs-claim {{ font-size: 1.32rem; }}
          .mdcs-stat-band {{ grid-template-columns: 1fr; }}
          .mdcs-stat b {{ font-size: 2.1rem; }}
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
          <p class="mdcs-claim">Your book never leaves your hands.</p>
          <p>Photograph a printed book or a handwritten manuscript on the
          desk in front of you. Leave with a clean, correctly ordered
          soft copy you can download — every word checked against the page
          it came from.</p>
          <div class="mdcs-landing-hero__pills">
            <span>📖 Printed books → Word &amp; PDF</span>
            <span>📜 Manuscripts → verified text</span>
            <span>💻 Nothing leaves this computer</span>
            <span>🌍 Any language — we started with three</span>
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


def _section(eyebrow: str, title: str) -> None:
    """A labelled section heading, used to keep the page scannable."""
    st.markdown(
        f'<p class="mdcs-eyebrow">{eyebrow}</p>'
        f'<p class="mdcs-section-title">{title}</p>',
        unsafe_allow_html=True,
    )


def _render_stat_band() -> None:
    """Three figures, each one a promise the rest of the page defends."""
    stats = (
        (
            "0",
            "books posted away",
            "Overseas scanning bureaux want the physical book in a crate. "
            "MDCS wants a photograph.",
        ),
        (
            "0",
            "spines cut",
            "The cheap tier of commercial scanning saws the binding off. "
            "Your copy is never opened flat, let alone cut.",
        ),
        (
            "0",
            "pages stored online",
            "The project folder lives on this computer. Photographs reach "
            "an AI reader only when you press the button.",
        ),
    )
    cells = "".join(
        f'<div class="mdcs-stat mdcs-anim-{index + 1}"><b>{figure}</b>'
        f"<strong>{label}</strong><span>{detail}</span></div>"
        for index, (figure, label, detail) in enumerate(stats)
    )
    st.markdown(
        f'<div class="mdcs-stat-band">{cells}</div>', unsafe_allow_html=True
    )


def _render_doors() -> None:
    """Two unrelated jobs, side by side, each with its own entrance."""
    book_column, manuscript_column = st.columns(2, gap="large")
    with book_column:
        st.markdown(
            """
            <div class="mdcs-door mdcs-door--gold mdcs-anim-1">
              <p class="mdcs-door__kicker">E-Book Studio</p>
              <h4>I have a printed book</h4>
              <p>A hardcover, a paperback, a book that is falling apart, or
              a title that went out of print and was never typed up. Every
              page is read, the printed page numbers are followed, and a
              fresh table of contents is built to match.</p>
              <div class="mdcs-door__flow">
                <i>Photographs</i><u>→</u><i>Word or PDF e-book</i>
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
    with manuscript_column:
        st.markdown(
            """
            <div class="mdcs-door mdcs-anim-2">
              <p class="mdcs-door__kicker">Manuscript Workspace</p>
              <h4>I have a handwritten manuscript</h4>
              <p>Pages in someone's hand, where the wording itself is the
              thing at stake. Every word can be checked against its
              photograph, and every difference from a published edition is
              decided by you — never silently by software.</p>
              <div class="mdcs-door__flow">
                <i>Photographs</i><u>→</u><i>Verified, compared text</i>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.button(
            "📜 Open the workspace",
            key="landing_door_manuscript",
            width="stretch",
            on_click=_enter_workspace,
        )


def _render_comparison() -> None:
    """The honest case against the alternative a visitor is weighing."""
    rows = (
        (
            "Where the book goes",
            "Into a crate, across a border, out of your hands for weeks.",
            "Nowhere. It stays on the desk you photographed it on.",
        ),
        (
            "What happens to the binding",
            "The cheaper tier removes the spine and the book is not "
            "returned.",
            "Nothing. A photograph does not touch the book.",
        ),
        (
            "What it costs",
            f"{_OUTSOURCED_PAGE_RATE}, plus a fee per book, plus freight "
            "both ways.",
            "A phone, this computer, and AI reading only on the pages you "
            "choose to send.",
        ),
        (
            "Ɔ, ɛ, ŋ and their companions",
            "Routinely flattened into look-alike letters, which quietly "
            "ruins a Twi, Ga, or Ewe text.",
            "Carried through unchanged, from photograph to final export.",
        ),
        (
            "Who settles a doubtful word",
            "Whatever the OCR guessed. You find out when a reader "
            "complains.",
            "You do, with the photograph open beside the word.",
        ),
    )
    body = "".join(
        f"<tr><th>{label}</th>"
        f'<td class="mdcs-them">{them}</td>'
        f'<td class="mdcs-us">{us}</td></tr>'
        for label, them, us in rows
    )
    st.markdown(
        f"""
        <div class="mdcs-compare-wrap mdcs-anim-2">
          <table class="mdcs-compare">
            <thead>
              <tr><th></th><th>Sending it to a scanning bureau</th>
              <th>MDCS</th></tr>
            </thead>
            <tbody>{body}</tbody>
          </table>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.caption(
        "Bureau rates are the published per-page prices of commercial "
        "book-scanning services; the range covers destructive and "
        "non-destructive tiers before per-book and shipping fees."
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
    st.title("What we do")
    st.markdown(
        '<p class="mdcs-subtitle">Two jobs, one method: photograph the '
        "pages, read them carefully, and hand back a soft copy that matches "
        "the original — without the original ever leaving you.</p>",
        unsafe_allow_html=True,
    )

    _render_stat_band()

    _section("Pick your door", "Which one do you have?")
    _render_doors()

    _section("The alternative", "Why not just send the book away?")
    _render_comparison()

    _section("Why it was built this way", "Pages that deserve the attention")
    text_column, photo_column = st.columns((7, 4), gap="large")
    with text_column:
        st.markdown(
            "Old books and manuscripts carry wording, spellings, and marks "
            "that matter. Some of them — like the 1875 Twi grammar pictured "
            "here — fixed a language in print for the first time. MDCS was "
            "built to give those pages the same care a scholar would: every "
            "page read from a photograph, every word checkable against that "
            "photograph, and every difference from a published edition "
            "decided by a person."
        )
        st.markdown(
            "MDCS is for pages in **every language in the world** — we "
            "simply started with three. The system grew around a real "
            "digitization project for a manuscript written in Twi, so "
            "characters most software mishandles — Ɔ, ɛ, ŋ and their "
            "companions — are treated as meaningful everywhere: in reading, "
            "in review, and in export. That same care extends to whatever "
            "alphabet your pages hold."
        )
    with photo_column:
        _framed_photo(
            "title_1875.jpg",
            "Christaller's Twi grammar, Basel 1875 — the kind of printed "
            "text MDCS brings back as a soft copy.",
        )


def _render_how_it_works() -> None:
    st.title("How it works")
    st.markdown(
        '<p class="mdcs-subtitle">Four steps take a folder of photographs '
        "to a finished, downloadable file. All you need is your "
        "photographs and this computer.</p>",
        unsafe_allow_html=True,
    )
    _feature_cards(
        (
            (
                "1 · Photograph & import",
                "Add the pictures in reading order. Uploads are "
                "straightened and rotated automatically; duplicates are "
                "caught for you.",
            ),
            (
                "2 · Read the pages",
                "The reader drafts the text of every page. Big books read "
                "in the background, so a browser refresh cannot strand a "
                "half-finished job.",
            ),
            (
                "3 · Check & assemble",
                "Printed page numbers are followed, gaps where a "
                "photograph is missing are flagged, and a fresh table of "
                "contents is built to match.",
            ),
            (
                "4 · Download",
                "Take the finished text away as Word, PDF, TXT, HTML, or a "
                "book-style facsimile.",
            ),
        )
    )

    _section("What you get back", "Formats and guarantees")
    _feature_cards(
        (
            (
                "📄 A real e-book",
                "Word and PDF that mirror the original: same page order, "
                "same printed numbers, chapter headings where the book has "
                "them.",
            ),
            (
                "🔍 A missing-page check",
                "Breaks in the printed numbering are reported before the "
                "book is bound, so nothing is discovered missing later.",
            ),
            (
                "🔤 Your alphabet intact",
                "Special characters are never flattened into look-alikes — "
                "a Ɔ stays a Ɔ, from photograph to final export.",
            ),
        )
    )

    st.markdown("")
    st.info(
        "No account is needed today — the workspace opens directly. "
        "Sign-in and plans will arrive in a later release, and your local "
        "project will carry over unchanged.",
        icon="🔓",
    )
    st.button(
        "Open the workspace",
        key="landing_open_workspace",
        type="primary",
        width="stretch",
        on_click=_enter_workspace,
    )


def _render_try_it() -> None:
    st.title("Try it")
    st.markdown(
        '<p class="mdcs-subtitle">The two decisions you will make most '
        "often — right here, before entering the app.</p>",
        unsafe_allow_html=True,
    )

    demo_column, photo_column = st.columns((7, 4), gap="large")
    with demo_column:
        st.markdown("#### Try it: fix a reading")
        st.caption(
            "The reader drafted this line with one mistake. Correct it the "
            "way you would in the workspace."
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
    with photo_column:
        _framed_photo(
            "alphabet_1875.jpg",
            "Reading letter by letter: the Twi alphabet as printed in 1875. "
            "MDCS keeps this level of attention on every page.",
            right=True,
        )

    _section("Skip ahead", "Jump straight in")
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

    # Top-right corner: the direct door into the app's second side. No
    # manuscript, no comparison — photographs of a hard-copy book in, a
    # downloadable e-book out.
    corner_spacer, corner = st.columns((5, 3))
    with corner:
        st.button(
            "📖 Make your hard copy book an e-book",
            key="landing_ebook_entry",
            width="stretch",
            on_click=_enter_ebook_studio,
            help=(
                "Open the E-Book Studio: upload the photographs of a "
                "hard-copy book — up to the whole book at once — and "
                "download it as Word or PDF, looking just like the "
                "original."
            ),
        )

    _render_hero()
    _render_stepper(active_step)
    st.divider()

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
