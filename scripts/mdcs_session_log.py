"""Read and write the shared Claude/Codex session log.

The log itself is ``docs/SESSION_LOG.md``. This script exists so that every
entry carries the same repository facts, gathered from git rather than from an
assistant's memory, and so that reading the log costs one command at the start
of a session.

    python3 scripts/mdcs_session_log.py brief          # what happened before now
    python3 scripts/mdcs_session_log.py brief --json   # same, as a hook payload
    python3 scripts/mdcs_session_log.py facts          # repository state only
    python3 scripts/mdcs_session_log.py append ...     # write one entry

Nothing here contacts a network, reads a credential, or touches manuscript
material.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
LOG_PATH = ROOT / "docs" / "SESSION_LOG.md"
ENTRY_MARKER = "<!-- entries below, newest first -->"
TIMEZONE = ZoneInfo("Africa/Accra")

TRIGGERS = ("session-start", "session-end", "reconnect", "checkpoint", "handoff")
ASSISTANTS = ("Claude", "Codex", "owner")


def _git(*args: str, strip: bool = True) -> str:
    """Run a read-only git command inside the repository.

    ``strip`` is off for porcelain output, whose first two columns are
    significant and whose first column is often a space.
    """
    try:
        result = subprocess.run(
            ("git", *args),
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.strip() if strip else result.stdout


@dataclass(frozen=True)
class Facts:
    """What the repository can say about itself right now."""

    stamp: str
    branch: str
    head: str
    subject: str
    modified: int
    untracked: int
    staged: int

    @property
    def tree(self) -> str:
        if not (self.modified or self.untracked or self.staged):
            return "clean"
        parts = []
        if self.staged:
            parts.append(f"{self.staged} staged")
        if self.modified:
            parts.append(f"{self.modified} modified")
        if self.untracked:
            parts.append(f"{self.untracked} untracked")
        return ", ".join(parts)


def gather_facts() -> Facts:
    status = _git("status", "--porcelain", strip=False)
    modified = untracked = staged = 0
    for line in status.splitlines():
        if not line:
            continue
        index, worktree = line[0], line[1]
        if line.startswith("??"):
            untracked += 1
            continue
        if index != " ":
            staged += 1
        if worktree != " ":
            modified += 1
    return Facts(
        stamp=datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M %Z"),
        branch=_git("rev-parse", "--abbrev-ref", "HEAD") or "unknown",
        head=_git("rev-parse", "--short", "HEAD") or "unknown",
        subject=_git("log", "-1", "--pretty=%s") or "no commits",
        modified=modified,
        untracked=untracked,
        staged=staged,
    )


def read_log() -> str:
    return LOG_PATH.read_text(encoding="utf-8") if LOG_PATH.exists() else ""


def split_entries(text: str) -> list[str]:
    """Return the log's entries, newest first, without the preamble."""
    body = text.split(ENTRY_MARKER, 1)[-1] if ENTRY_MARKER in text else text
    chunks = re.split(r"^(?=## S-\d+)", body, flags=re.MULTILINE)
    return [chunk.strip() for chunk in chunks if chunk.strip().startswith("## S-")]


def next_id(entries: list[str]) -> str:
    numbers = [int(m.group(1)) for e in entries if (m := re.match(r"## S-(\d+)", e))]
    return f"S-{(max(numbers) + 1 if numbers else 1):03d}"


def last_head(entries: list[str]) -> str:
    """The commit the most recent entry was written against, if it named one."""
    if not entries:
        return ""
    match = re.search(r"`([0-9a-f]{7,40})`", entries[0])
    return match.group(1) if match else ""


def commits_since(head: str) -> list[str]:
    if not head:
        return []
    log = _git("log", "--oneline", f"{head}..HEAD")
    return log.splitlines() if log else []


def build_brief(count: int) -> str:
    facts = gather_facts()
    entries = split_entries(read_log())
    lines = [
        "MDCS shared session log (docs/SESSION_LOG.md) — Claude and Codex both write here.",
        "",
        f"Repository now: {facts.stamp}, branch {facts.branch} at {facts.head}"
        f" (\"{facts.subject}\"), working tree {facts.tree}.",
    ]

    if not entries:
        lines += ["", "The log has no entries yet. Open it and write the first one."]
        return "\n".join(lines)

    unlogged = commits_since(last_head(entries))
    if unlogged:
        lines.append(
            f"{len(unlogged)} commit(s) landed since the newest entry was written:"
        )
        lines += [f"  {line}" for line in unlogged[:10]]
        lines.append("Sweep the repository for that work and log it before starting new work.")

    lines += ["", f"Newest {min(count, len(entries))} of {len(entries)} entries:", ""]
    lines += ["\n".join(entries[:count]).strip()]
    lines += [
        "",
        "Before new work: read docs/BUILD_STATUS.md and docs/ERROR_LEARNING.md.",
        "At the end of the session, or on reconnecting after a break, append an entry:",
        "  python3 scripts/mdcs_session_log.py append --assistant Claude --trigger session-end ...",
    ]
    return "\n".join(lines)


def cmd_brief(args: argparse.Namespace) -> int:
    text = build_brief(args.count)
    if args.json:
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "SessionStart",
                        "additionalContext": text,
                    },
                    "suppressOutput": True,
                }
            )
        )
    else:
        print(text)
    return 0


def cmd_facts(_args: argparse.Namespace) -> int:
    facts = gather_facts()
    print(f"{facts.stamp} | {facts.branch} @ {facts.head} | working tree {facts.tree}")
    print(f"last commit: {facts.subject}")
    return 0


def _section(title: str, values: list[str]) -> list[str]:
    if not values:
        return []
    if len(values) == 1:
        return [f"- **{title}:** {values[0]}"]
    return [f"- **{title}:**"] + [f"  - {value}" for value in values]


def render_entry(
    entry_id: str,
    facts: Facts,
    assistant: str,
    trigger: str,
    done: list[str],
    verified: list[str],
    open_items: list[str],
    records: list[str],
) -> str:
    lines = [
        f"## {entry_id} — {facts.stamp} — {assistant} — {trigger}",
        "",
        f"- **Repository:** `{facts.branch}` at `{facts.head}` "
        f"(\"{facts.subject}\"), working tree {facts.tree}",
    ]
    lines += _section("Done", done)
    lines += _section("Verified", verified)
    lines += _section("Open / next", open_items)
    lines += _section("Records updated", records)
    return "\n".join(lines) + "\n"


def cmd_append(args: argparse.Namespace) -> int:
    if not LOG_PATH.exists():
        print(f"missing {LOG_PATH.relative_to(ROOT)}", file=sys.stderr)
        return 1
    text = read_log()
    if ENTRY_MARKER not in text:
        print(f"{LOG_PATH.relative_to(ROOT)} has no entry marker", file=sys.stderr)
        return 1

    facts = gather_facts()
    entry = render_entry(
        next_id(split_entries(text)),
        facts,
        args.assistant,
        args.trigger,
        args.done,
        args.verified,
        args.open,
        args.records,
    )
    if args.dry_run:
        print(entry, end="")
        return 0

    head, tail = text.split(ENTRY_MARKER, 1)
    LOG_PATH.write_text(
        f"{head}{ENTRY_MARKER}\n\n{entry}\n{tail.lstrip()}", encoding="utf-8"
    )
    print(entry, end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    subs = parser.add_subparsers(dest="command", required=True)

    brief = subs.add_parser("brief", help="print the log's newest entries and the repo state")
    brief.add_argument("--count", type=int, default=3, help="how many entries to show")
    brief.add_argument("--json", action="store_true", help="emit a SessionStart hook payload")
    brief.set_defaults(func=cmd_brief)

    facts = subs.add_parser("facts", help="print the repository state one line at a time")
    facts.set_defaults(func=cmd_facts)

    append = subs.add_parser("append", help="add one entry to the top of the log")
    append.add_argument("--assistant", required=True, choices=ASSISTANTS)
    append.add_argument("--trigger", required=True, choices=TRIGGERS)
    append.add_argument("--done", action="append", default=[], help="repeatable")
    append.add_argument("--verified", action="append", default=[], help="command and result")
    append.add_argument("--open", action="append", default=[], help="what is unfinished")
    append.add_argument("--records", action="append", default=[], help="BUILD_STATUS / EL updates")
    append.add_argument("--dry-run", action="store_true", help="print without writing")
    append.set_defaults(func=cmd_append)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
