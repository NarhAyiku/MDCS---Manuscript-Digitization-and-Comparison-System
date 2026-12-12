"""What a failure may say on the page.

MDCS's own errors are written to be read: they name the file, the page or the
next step. A library's are not: a storage error carries the bucket's address
and a database error the statement and the host. Those go to the server log
under a short reference, and the page shows the reference.
"""

from __future__ import annotations

import logging
import os
import secrets

_log = logging.getLogger("mdcs.errors")


def _public_deployment() -> bool:
    return (os.environ.get("MDCS_REQUIRE_AUTH") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def explain(exc: BaseException) -> str:
    """The sentence to show for ``exc``; the full error goes to the log."""
    from mdcs.cloud.db import DatabaseUnreachable

    ours = type(exc).__module__.split(".")[0] == "mdcs" or type(exc) is ValueError
    if ours and not (isinstance(exc, DatabaseUnreachable) and _public_deployment()):
        return str(exc)
    if not _public_deployment():
        # On the owner's own machine the raw text is the useful one.
        return str(exc)
    reference = secrets.token_hex(4)
    _log.error("reference %s", reference, exc_info=exc)
    return f"something failed on our side. Please try again. (Reference {reference}.)"


__all__ = ["explain"]
