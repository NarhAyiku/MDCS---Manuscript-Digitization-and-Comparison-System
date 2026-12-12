"""Read and write the shared Claude/Codex session log.

The log itself is ``docs/SESSION_LOG.md``. This script exists so that every
entry carries the same repository facts, gathered from git rather than from an
assistant's memory, and so that reading the log costs one command at the start
of a session.

    python3 scripts/mdcs_session_log.py brief          # what happened before now
    python3 scripts/mdcs_session_log.py brief --json   # same, as a hook payload
    python3 scripts/mdcs_session_log.py facts          # repository state only
    python3 scripts/mdcs_session_log.py sweep          # the delta nobody has logged
    python3 scripts/mdcs_session_log.py find "words"   # the past entries that bear on a task
    python3 scripts/mdcs_session_log.py append ...     # write one entry
    python3 scripts/mdcs_session_log.py autolog ...    # write one only if none covers now

More than one window is often open on this repository at once — a Claude
session and a Codex session, or two of either. Two consequences are handled
here rather than left to whoever is typing:

* ``append`` takes an exclusive lock and re-reads the file inside it, so two
  windows finishing together produce two entries with two numbers instead of
  one entry silently overwriting the other.
* ``brief`` and ``sweep`` report work that is *in flight* — files another
  window changed minutes ago and has not committed — because a window that
  starts editing those same files is about to collide with somebody.

Nothing here contacts a network, reads a credential, or touches manuscript
material.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterator
from zoneinfo import ZoneInfo

try:  # POSIX only; a platform without it simply writes unlocked.
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

ROOT = Path(__file__).resolve().parent.parent
LOG_PATH = ROOT / "docs" / "SESSION_LOG.md"
LOCK_PATH = ROOT / "docs" / ".session_log.lock"
# The three records, in the order their answers are worth reading.
RECORDS = ("ERROR_LEARNING.md", "BUILD_STATUS.md", "SESSION_LOG.md")
ENTRY_MARKER = "<!-- entries below, newest first -->"
TIMEZONE = ZoneInfo("Africa/Accra")

TRIGGERS = ("session-start", "session-end", "reconnect", "checkpoint", "handoff")
ASSISTANTS = ("Claude", "Codex", "owner")

# A change younger than this is treated as possibly still being written by
# another window. It is deliberately generous: the cost of a false positive is
# one extra line of context, and the cost of a false negative is two windows
# editing the same file.
IN_FLIGHT_MINUTES = 20
LOCK_TIMEOUT_SECONDS = 10
# An entry heading names the minute, not the second, so it can only place
# itself within one.
STAMP_RESOLUTION_SECONDS = 60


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


@dataclass(frozen=True)
class Change:
    """One path git reports as changed, and when it was last written."""

    status: str
    path: str
    mtime: float

    @property
    def age_minutes(self) -> float:
        return max(0.0, (time.time() - self.mtime) / 60.0)

    @property
    def in_flight(self) -> bool:
        return self.age_minutes < IN_FLIGHT_MINUTES


def _repo_relative(path: Path) -> str:
    """The path as git would name it, or its bare name if it lies outside."""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return path.name


def changed_paths() -> list[Change]:
    """Every uncommitted path, newest first.

    ``-z`` rather than the plain porcelain because a path with a space in it
    is quoted in the default output and would need unquoting to stat.
    """
    raw = _git("status", "--porcelain", "-z", strip=False)
    changes: list[Change] = []
    fields = [field for field in raw.split("\0") if field]
    index = 0
    while index < len(fields):
        field = fields[index]
        index += 1
        if len(field) < 4:
            continue
        status, path = field[:2], field[3:]
        # A rename reports its origin as the following field; the new name is
        # the one that exists on disk, so the origin is skipped.
        if status[0] in ("R", "C"):
            index += 1
        try:
            mtime = (ROOT / path).stat().st_mtime
        except OSError:
            mtime = 0.0
        changes.append(Change(status=status, path=path, mtime=mtime))
    return sorted(changes, key=lambda change: change.mtime, reverse=True)


def in_flight_changes(changes: list[Change] | None = None) -> list[Change]:
    return [change for change in (changes or changed_paths()) if change.in_flight]


def read_log() -> str:
    return LOG_PATH.read_text(encoding="utf-8") if LOG_PATH.exists() else ""


@contextmanager
def log_lock() -> Iterator[None]:
    """Hold an exclusive lock for the duration of a read-modify-write.

    The lock is a sidecar file rather than the log itself, so that the write
    can be an atomic rename: a window that dies mid-write leaves the previous
    log intact rather than a truncated one. Without a lock, two windows that
    finish at the same moment both read the same text, both compute the same
    entry number, and the second write erases the first entry entirely.
    """
    if fcntl is None:  # pragma: no cover - Windows
        yield
        return
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    handle = open(LOCK_PATH, "a+", encoding="utf-8")
    deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
    try:
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        f"another window has held {LOCK_PATH.name} for "
                        f"{LOCK_TIMEOUT_SECONDS}s"
                    ) from None
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


def write_log(text: str) -> None:
    """Replace the log in one step, so no reader ever sees a partial file."""
    temporary = LOG_PATH.with_suffix(LOG_PATH.suffix + f".{os.getpid()}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, LOG_PATH)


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
    match = re.search(r"\bat `([0-9a-f]{7,40})`", entries[0])
    if match:
        return match.group(1)
    # Entries written before the Repository line settled into its present
    # shape are still readable: take the first thing that looks like a hash.
    match = re.search(r"`([0-9a-f]{7,40})`", entries[0])
    return match.group(1) if match else ""


def last_stamp(entries: list[str]) -> datetime | None:
    """When the most recent entry was written, read back from its heading."""
    if not entries:
        return None
    match = re.search(r"— (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) ", entries[0].splitlines()[0])
    if not match:
        return None
    try:
        naive = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    return naive.replace(tzinfo=TIMEZONE)


def work_since_newest_entry() -> list[Change]:
    """Uncommitted paths written after the newest entry was.

    Not a count of dirty files: an entry is written *while* the tree is dirty,
    and the act of writing it dirties the log itself, so comparing counts
    would report movement every single time. What matters is whether anything
    was touched after somebody last gave an account of the work — so the
    records that logging necessarily writes are excluded, and the question is
    asked of the clock.
    """
    stamp = last_stamp(split_entries(read_log()))
    if stamp is None:
        return []
    # An entry's heading carries minutes, not seconds, so it timestamps the
    # start of the minute it was written in. Anything touched during that same
    # minute is treated as covered by it; the alternative reports every file
    # the session was working on when it wrote its own entry.
    written_at = stamp.timestamp() + STAMP_RESOLUTION_SECONDS
    excluded = {_repo_relative(LOG_PATH), _repo_relative(LOCK_PATH)}
    return [
        change
        for change in changed_paths()
        if change.path not in excluded and change.mtime > written_at
    ]


def repository_has_moved(facts: Facts, entries: list[str]) -> bool:
    """Is there anything the newest entry does not already account for?

    Asked of git and of the filesystem rather than of anyone's memory, so it
    answers the same way for Claude, for Codex, and for the owner. It errs
    towards silence: a session that only read leaves nothing behind, and gets
    no entry.
    """
    if not entries:
        return True
    if commits_since(last_head(entries)):
        return True
    if facts.head != last_head(entries):
        return True
    return bool(work_since_newest_entry())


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

    live = in_flight_changes()
    if live:
        lines += [
            "",
            f"Another window may be working right now: {len(live)} path(s) changed"
            f" in the last {IN_FLIGHT_MINUTES} minutes.",
        ]
        lines += [
            f"  {change.status} {change.path} ({change.age_minutes:.0f}m ago)"
            for change in live[:8]
        ]
        if len(live) > 8:
            lines.append(f"  ... and {len(live) - 8} more")
        lines.append("Ask before editing those files, and log what you find there.")

    lines += ["", f"Newest {min(count, len(entries))} of {len(entries)} entries:", ""]
    lines += ["\n".join(entries[:count]).strip()]
    lines += [
        "",
        "Before new work: read \"Work in flight\" in docs/BUILD_STATUS.md, then pull up",
        "the lessons that bear on the task instead of reading the records whole:",
        "  python3 scripts/mdcs_session_log.py find \"two or three words\"",
        "  python3 scripts/mdcs_session_log.py find EL-115 --full",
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


def build_sweep() -> str:
    """Everything the log does not yet account for, gathered from git.

    The brief says *that* there is unlogged work. This says *what* it was, in
    the shape an entry needs, so that reconstructing an interrupted window's
    work is one command rather than an archaeology session over diffs.
    """
    facts = gather_facts()
    entries = split_entries(read_log())
    head = last_head(entries)
    lines = [
        f"Unlogged work in {facts.branch} as of {facts.stamp}.",
        f"Newest entry: {entries[0].splitlines()[0] if entries else 'none'}",
        "",
    ]

    unlogged = commits_since(head)
    if unlogged:
        lines.append(f"Commits since that entry ({len(unlogged)}):")
        for line in unlogged:
            sha = line.split(" ", 1)[0]
            stat = _git("show", "--stat", "--format=", sha).strip().splitlines()
            summary = stat[-1].strip() if stat else "no file changes"
            lines.append(f"  {line}")
            lines.append(f"      {summary}")
        lines.append("")
    else:
        lines += ["No commits since that entry.", ""]

    changes = changed_paths()
    if changes:
        live = [change for change in changes if change.in_flight]
        lines.append(f"Uncommitted paths ({len(changes)}), newest first:")
        for change in changes:
            marker = "  <- still being written" if change.in_flight else ""
            lines.append(
                f"  {change.status} {change.path}"
                f" ({change.age_minutes:.0f}m ago){marker}"
            )
        if live:
            lines += [
                "",
                f"{len(live)} of those changed within {IN_FLIGHT_MINUTES} minutes."
                " Another window is probably still holding them:",
                "  ask before editing, and describe the work rather than claiming it.",
            ]
        lines.append("")
    else:
        lines += ["Working tree clean.", ""]

    lines.append("Write what this shows with: mdcs_session_log.py append ...")
    return "\n".join(lines)


def cmd_sweep(_args: argparse.Namespace) -> int:
    print(build_sweep())
    return 0


def record_passages(directory: Path) -> Iterator[tuple[str, str]]:
    """Every separately readable passage of the three records, with its file.

    A passage is what a person would quote on its own: one lesson, one
    session, one section of the build status — and each numbered row of its
    step table, because that table is longer than most files.
    """
    for name in RECORDS:
        path = directory / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for chunk in re.split(r"^(?=#{2,3} )", text, flags=re.MULTILINE):
            rows = re.findall(r"^\| \d+ \|.*$", chunk, flags=re.MULTILINE)
            for row in rows:
                yield name, row
                chunk = chunk.replace(row, "", 1)
            if chunk.strip():
                yield name, chunk.strip()


def find_passages(query: str, directory: Path) -> list[tuple[str, str]]:
    """The passages holding every word of the query, best first.

    A passage whose first line holds the words is about them; one that only
    mentions them in passing comes after. Ties keep the records' own order.
    """
    words = [word.casefold() for word in query.split()]
    if not words:
        return []
    # A number asked for by name must not bring back the longer ones it
    # begins: EL-11 is not EL-115.
    patterns = [
        re.compile(re.escape(word) + (r"(?!\d)" if word[-1].isdigit() else ""))
        for word in words
    ]
    scored = []
    for name, passage in record_passages(directory):
        folded = passage.casefold()
        if not all(pattern.search(folded) for pattern in patterns):
            continue
        title = folded.split("\n", 1)[0][:160]
        in_title = sum(bool(pattern.search(title)) for pattern in patterns)
        mentions = sum(min(len(pattern.findall(folded)), 5) for pattern in patterns)
        scored.append(((-in_title, -mentions), (name, passage)))
    scored.sort(key=lambda item: item[0])
    return [found for _score, found in scored]


def cmd_find(args: argparse.Namespace) -> int:
    found = find_passages(" ".join(args.words), ROOT / "docs")
    if not found:
        print("Nothing in the records holds all of those words. Try fewer.")
        return 1
    shown = found[: args.count]
    for name, passage in shown:
        text = passage
        if not args.full and len(text) > args.width:
            text = text[: args.width].rstrip() + " […]"
        print(f"--- docs/{name}\n{text}\n")
    print(f"{len(shown)} of {len(found)} passages. --count N for more, --full for whole text.")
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


def insert_entry(
    assistant: str,
    trigger: str,
    done: list[str],
    verified: list[str],
    open_items: list[str],
    records: list[str],
    dry_run: bool = False,
    only_if_moved: bool = False,
) -> tuple[int, str]:
    """Write one entry under an exclusive lock.

    The whole read-modify-write happens inside the lock, so the entry number
    is allocated against the file as it is at the moment of writing rather
    than as it was when this window started thinking.
    """
    if not LOG_PATH.exists():
        return 1, f"missing {LOG_PATH.relative_to(ROOT)}"

    with log_lock():
        text = read_log()
        if ENTRY_MARKER not in text:
            return 1, f"{LOG_PATH.relative_to(ROOT)} has no entry marker"

        facts = gather_facts()
        entries = split_entries(text)
        if only_if_moved and not repository_has_moved(facts, entries):
            return 0, ""

        entry = render_entry(
            next_id(entries),
            facts,
            assistant,
            trigger,
            done,
            verified,
            open_items,
            records,
        )
        if dry_run:
            return 0, entry

        head, tail = text.split(ENTRY_MARKER, 1)
        write_log(f"{head}{ENTRY_MARKER}\n\n{entry}\n{tail.lstrip()}")
    return 0, entry


def cmd_append(args: argparse.Namespace) -> int:
    code, output = insert_entry(
        args.assistant,
        args.trigger,
        args.done,
        args.verified,
        args.open,
        args.records,
        dry_run=args.dry_run,
    )
    if code:
        print(output, file=sys.stderr)
        return code
    print(output, end="")
    return 0


def machine_entry_body() -> tuple[list[str], list[str]]:
    """What an unattended entry can honestly say: git's account, and nothing else."""
    entries = split_entries(read_log())
    unlogged = commits_since(last_head(entries))
    changes = changed_paths()
    done = [
        "Written automatically when the window ended, because the repository"
        " moved and no entry described it. Nobody has read this work back;"
        " treat every line below as a pointer, not an account."
    ]
    if unlogged:
        done.append(f"Commits nobody logged: {'; '.join(unlogged[:6])}")
    if changes:
        named = ", ".join(change.path for change in changes[:8])
        more = f" (+{len(changes) - 8} more)" if len(changes) > 8 else ""
        done.append(f"Uncommitted when the window ended: {named}{more}")
    open_items = [
        "Reconstruct what this was: `python3 scripts/mdcs_session_log.py sweep`,"
        " then replace this entry's account with a real one."
    ]
    return done, open_items


def cmd_autolog(args: argparse.Namespace) -> int:
    """Append an entry only if the repository moved past the newest one.

    This is the safety net under the rule in AGENTS.md, not a replacement for
    it: a window that ends properly writes its own entry first, and this then
    finds nothing to do. It exists for the window that does not get to finish
    — a dropped connection, an exhausted context, a closed terminal — because
    that is exactly the window whose work is otherwise lost.
    """
    done, open_items = machine_entry_body()
    try:
        code, output = insert_entry(
            args.assistant,
            args.trigger,
            done,
            [],
            open_items,
            ["none — machine-written, records untouched"],
            dry_run=args.dry_run,
            only_if_moved=True,
        )
    except TimeoutError as error:
        # Never hold up a closing session for a lock another window owns.
        print(f"session log busy, entry not written: {error}", file=sys.stderr)
        return 0
    if code:
        print(output, file=sys.stderr)
        return code
    if output:
        print(output, end="")
    else:
        print("nothing to log: the newest entry already covers this state")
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

    sweep = subs.add_parser("sweep", help="show the work no entry accounts for yet")
    sweep.set_defaults(func=cmd_sweep)

    find = subs.add_parser("find", help="print only the past entries that hold these words")
    find.add_argument("words", nargs="+", help="every word must appear; an id such as EL-115 works")
    find.add_argument("--count", type=int, default=5, help="how many passages to show")
    find.add_argument("--width", type=int, default=900, help="characters of each, without --full")
    find.add_argument("--full", action="store_true", help="print each passage whole")
    find.set_defaults(func=cmd_find)

    append = subs.add_parser("append", help="add one entry to the top of the log")
    append.add_argument("--assistant", required=True, choices=ASSISTANTS)
    append.add_argument("--trigger", required=True, choices=TRIGGERS)
    append.add_argument("--done", action="append", default=[], help="repeatable")
    append.add_argument("--verified", action="append", default=[], help="command and result")
    append.add_argument("--open", action="append", default=[], help="what is unfinished")
    append.add_argument("--records", action="append", default=[], help="BUILD_STATUS / EL updates")
    append.add_argument("--dry-run", action="store_true", help="print without writing")
    append.set_defaults(func=cmd_append)

    autolog = subs.add_parser(
        "autolog",
        help="write a machine entry only if the repository moved past the newest one",
    )
    autolog.add_argument("--assistant", default="Claude", choices=ASSISTANTS)
    autolog.add_argument("--trigger", default="session-end", choices=TRIGGERS)
    autolog.add_argument("--dry-run", action="store_true", help="print without writing")
    autolog.set_defaults(func=cmd_autolog)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
