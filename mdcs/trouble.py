"""What a person sees when MDCS itself goes wrong, and what the log keeps.

Until this existed, an uncaught error drew Streamlit's own red box: the
exception's type, a Python traceback, and a sentence about "Streamlit Cloud"
and "Manage app" that means nothing to the owner of a book. A person who
had just uploaded 1,104 photographs read ``psycopg.errors.UndefinedColumn``
where their book should have been (EL-154).

Everyone who does this well does the same thing, and the GOV.UK Design
System wrote it down after testing it: one calm page for every unexpected
problem, saying sorry, saying what has happened to the person's work, saying
what to do, and nothing else — no status codes, no framework names, no red
walls of text. The detail goes to the log, under a short reference the
person can quote, so that the one who fixes it can find exactly this
failure and the one who hit it never has to understand it.

That is the whole of this module. ``draw_or_report`` wraps the page draw;
``record`` writes the traceback to the log under a reference; ``render``
draws the apology. Control-flow exceptions — ``st.stop``, ``st.rerun`` —
derive from ``BaseException``, not ``Exception``, so they pass straight
through the wrapper untouched.
"""

from __future__ import annotations

import logging
import secrets
import traceback
from typing import Any, Callable

import streamlit as st

_LOG = logging.getLogger("mdcs.trouble")

#: The characters a reference is made of. No 0/O or 1/I, because a person
#: reads the reference off a screen and types it into a message.
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_REFERENCE_LENGTH = 4

#: What the person reads. Three parts, in the order the GOV.UK pattern and
#: NN/g's guidelines both arrive at: what happened, what it means for their
#: work, what to do. The reference is last and in brackets — a code only
#: earns its place when the person can use it.
TITLE = "Sorry, MDCS could not show this page."
BODY = (
    "Nothing you uploaded or read is lost — your books and their pages are "
    "kept on the server, not in this tab. Try again in a moment. If it keeps "
    "happening, tell us and quote the reference"
)
TRY_AGAIN = "Try again"


def reference() -> str:
    """A short code that names one failure in the log and nowhere else."""
    return "".join(secrets.choice(_ALPHABET) for _ in range(_REFERENCE_LENGTH))


def record(exc: BaseException) -> str:
    """Write the whole traceback to the log under a fresh reference.

    The log is the one place the detail lives from now on. ``ERROR`` level
    with no handler of its own reaches the process's stderr — which on the
    hosted deployment is the service log — so nothing has to be configured
    for the reference to be findable.
    """
    ref = reference()
    _LOG.error(
        "MDCS could not draw the page [reference %s]\n%s",
        ref,
        "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
    )
    return ref


def render(ref: str) -> None:
    """Draw the apology, in MDCS's own voice, with the reference and a way on."""
    st.error(f"**{TITLE}** {BODY} ({ref}).", icon="📖")
    if st.button(TRY_AGAIN, key=f"mdcs_try_again_{ref}", type="primary"):
        st.rerun()


def draw_or_report(draw: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
    """Run the page draw; if it fails, log it under a reference and apologise.

    Only ``Exception`` is caught. Streamlit's own ``StopException`` and
    ``RerunException`` are ``BaseException``s and must reach the runtime.
    """
    try:
        draw(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 — this is the last line of defence
        render(record(exc))


__all__ = ["BODY", "TITLE", "TRY_AGAIN", "draw_or_report", "record", "reference", "render"]
