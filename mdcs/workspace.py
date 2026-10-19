"""Which directory a signed-in account works in.

Until this existed, every account that passed the sign-in gate entered the
same project directory and saw the same batches, while the sign-in page
promised that a person's pages were private to their account (EL-066).
Signing in answered *who* had arrived; nothing answered *what they may
open*. This module is that answer, kept deliberately small: one pure
function from (project directory, signed-in user) to the directory that
account works in, and ``app.py`` builds the ``ProjectStore`` from its
result. Everything downstream already takes its paths from the store, so
nothing else in the application has to know accounts exist.

The shape of the answer:

- **No user** — the gate is open because no account service is configured,
  which is a local, single-person run. The project directory is used as it
  always was.
- **The owner** — the account named by ``MDCS_WORKSPACE_OWNER`` (by id, or
  by email) keeps the project directory itself. That is how the workspace
  that existed before accounts were separated — the owner's pages on the
  mounted disk — stays with its owner without a single file being moved.
- **Anyone else** — ``<project directory>/accounts/<account id>``, created
  on first use by the store, exactly as the root is.

An account id that does not look like an id is refused outright. The id is
part of a path, so it must never be allowed to carry a separator or a
``..``; and a missing id must never quietly place somebody in the shared
root, which is the very failure this module exists to end.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Mapping

from mdcs.core import ProjectDataError

#: The setting that names the account which keeps the original project
#: directory. Its id (Supabase's UUID) or its email, either will do; the
#: comparison ignores case in both. Unset, no account is the owner and
#: every account — the owner's included — gets a directory of its own.
OWNER_SETTING = "MDCS_WORKSPACE_OWNER"

#: The folder under the project directory that holds the other accounts'
#: workspaces, one directory each.
ACCOUNTS_DIRECTORY = "accounts"

#: What an account id may look like. Supabase ids are UUIDs; this is a
#: little wider than that so another identity provider's ids fit, and a
#: great deal narrower than "anything": no separators, no dots, no spaces,
#: nothing that could step outside its own directory.
_ACCOUNT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class WorkspaceError(ProjectDataError):
    """No workspace can be chosen for this account.

    A ``ProjectDataError`` so that the one calm branch in ``app.py`` which
    already handles a store that cannot open handles this too.
    """


def workspace_owner() -> str:
    """The account named as owner by ``MDCS_WORKSPACE_OWNER``, or ``""``."""

    return os.environ.get(OWNER_SETTING, "").strip()


def is_workspace_owner(user: Mapping[str, Any] | None) -> bool:
    """True when this signed-in user is the one who keeps the legacy root.

    Matches on id or on email, ignoring case. An empty owner setting
    matches nobody — including an account with an empty email — so that an
    unset setting can never hand the shared root to a stranger.
    """

    owner = workspace_owner().lower()
    if not owner or not user:
        return False
    for key in ("id", "email"):
        value = user.get(key)
        if isinstance(value, str) and value.strip() and value.strip().lower() == owner:
            return True
    return False


def account_directory_name(user: Mapping[str, Any] | None) -> str:
    """The directory name for this account under ``accounts/``: its id.

    Raises ``WorkspaceError`` when the id is missing or does not look like
    an id. There is no fallback — not to the email, not to the shared root.
    """

    account_id = (user or {}).get("id")
    if not isinstance(account_id, str) or not account_id.strip():
        raise WorkspaceError(
            "MDCS could not open a workspace for this account because the "
            "sign-in did not carry an account id. Sign out and sign in again; "
            "if this happens again, tell the person who runs MDCS."
        )
    account_id = account_id.strip()
    if not _ACCOUNT_ID.match(account_id):
        raise WorkspaceError(
            "MDCS could not open a workspace for this account because its "
            "account id is not in a form MDCS accepts. Sign out and sign in "
            "again; if this happens again, tell the person who runs MDCS."
        )
    return account_id


def workspace_root(project_dir: Path | str, user: Mapping[str, Any] | None) -> Path:
    """The directory this visitor's ``ProjectStore`` is built on.

    ``user`` is what ``mdcs.auth.current_user()`` returns once the gate has
    been passed: ``None`` when no account service is configured, otherwise
    a mapping with ``id`` and ``email``. See the module docstring for the
    three cases.
    """

    root = Path(project_dir)
    if user is None:
        return root
    if is_workspace_owner(user):
        return root
    return root / ACCOUNTS_DIRECTORY / account_directory_name(user)


__all__ = [
    "ACCOUNTS_DIRECTORY",
    "OWNER_SETTING",
    "WorkspaceError",
    "account_directory_name",
    "is_workspace_owner",
    "workspace_owner",
    "workspace_root",
]
