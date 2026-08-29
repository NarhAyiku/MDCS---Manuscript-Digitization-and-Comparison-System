"""Small, non-sensitive runtime configuration helpers for MDCS."""

from __future__ import annotations

import os
from pathlib import Path


FALSE_VALUES = {"0", "false", "no", "off"}


def load_project_environment(path: Path | str) -> bool:
    """Load one explicit project ``.env`` file without replacing process values.

    The helper never returns or logs a setting value.  ``MDCS_LOAD_DOTENV=0``
    provides a hermetic opt-out for tests and managed deployments.
    """

    enabled = os.environ.get("MDCS_LOAD_DOTENV", "1").strip().lower()
    if enabled in FALSE_VALUES:
        return False

    environment_path = Path(path)
    if not environment_path.is_file():
        return False

    try:
        from dotenv import load_dotenv
    except ImportError:
        return False

    return bool(load_dotenv(dotenv_path=environment_path, override=False))


__all__ = ["FALSE_VALUES", "load_project_environment"]
