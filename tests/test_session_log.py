"""The shared session log is the handoff, so its writer is load-bearing.

`docs/SESSION_LOG.md` is how one context window tells the next what happened.
More than one window is routinely open on this repository — a Claude session
and a Codex session, or two of either — and these tests cover what that costs:

* two windows finishing together must produce two entries, not one entry that
  quietly replaced the other;
* a window that ends without writing anything must still leave the next one a
  pointer, rather than silence;
* a window starting up must be told which files another window is holding.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import mdcs_session_log as log  # noqa: E402


PREAMBLE = "# MDCS Session Log\n\nPreamble.\n\n"


def write_log(path: Path, entries: str = "") -> None:
    path.write_text(
        f"{PREAMBLE}{log.ENTRY_MARKER}\n\n{entries}", encoding="utf-8"
    )


def entry(number: int, head: str = "abc1234", tree: str = "clean") -> str:
    return (
        f"## S-{number:03d} — 2026-09-02 10:00 GMT — Claude — session-end\n\n"
        f"- **Repository:** `main` at `{head}` (\"a subject\"),"
        f" working tree {tree}\n- **Done:** something\n\n"
    )


class LogFixture(unittest.TestCase):
    """A throwaway log, with git answering from a stub unless a test says otherwise."""

    def setUp(self) -> None:
        # Registered first so it runs last: every patcher any test starts is
        # stopped here, including bare ``.start()`` calls in the tests below.
        # A leaked patch on ``commits_since`` would otherwise answer for the
        # rest of the run, in a file about not letting state escape its window.
        self.addCleanup(mock.patch.stopall)
        self.directory = Path(tempfile.mkdtemp())
        self.log_path = self.directory / "SESSION_LOG.md"
        self.lock_path = self.directory / ".session_log.lock"
        write_log(self.log_path, entry(1))
        mock.patch.object(log, "LOG_PATH", self.log_path).start()
        mock.patch.object(log, "LOCK_PATH", self.lock_path).start()

    def set_facts(self, head: str = "abc1234", tree: str = "clean") -> log.Facts:
        facts = log.Facts(
            stamp="2026-09-02 11:00 GMT",
            branch="main",
            head=head,
            subject="a subject",
            modified=0,
            untracked=0,
            staged=0,
        )
        if tree != "clean":
            # Facts.tree is derived; build one that renders the wanted string.
            counts = {"modified": 0, "untracked": 0, "staged": 0}
            for part in tree.split(", "):
                number, name = part.split(" ")
                counts[name] = int(number)
            facts = log.Facts(
                stamp=facts.stamp,
                branch="main",
                head=head,
                subject="a subject",
                **counts,
            )
        mock.patch.object(log, "gather_facts", lambda: facts).start()
        return facts


class EntryNumberingTests(LogFixture):
    def test_an_entry_is_added_at_the_top_with_the_next_number(self) -> None:
        self.set_facts()
        mock.patch.object(log, "commits_since", lambda head: []).start()
        code, output = log.insert_entry("Claude", "session-end", ["did a thing"], [], [], [])
        self.assertEqual(code, 0)
        entries = log.split_entries(log.read_log())
        self.assertEqual(len(entries), 2)
        self.assertTrue(entries[0].startswith("## S-002"))
        self.assertIn("did a thing", entries[0])
        self.assertTrue(entries[1].startswith("## S-001"))
        self.assertIn("S-002", output)

    def test_a_dry_run_writes_nothing(self) -> None:
        self.set_facts()
        before = log.read_log()
        code, output = log.insert_entry(
            "Codex", "checkpoint", ["nope"], [], [], [], dry_run=True
        )
        self.assertEqual(code, 0)
        self.assertIn("S-002", output)
        self.assertEqual(log.read_log(), before)


class ConcurrentWindowTests(LogFixture):
    """Two windows finishing at the same moment must not overwrite each other.

    The write is a read-modify-write over the whole file, and the entry number
    is derived from what was read. Without the lock, two windows read the same
    text, both compute S-002, and whichever writes second erases the other's
    entry along with its account of a session nobody can now reconstruct.
    """

    def test_two_simultaneous_appends_both_survive(self) -> None:
        facts = self.set_facts()
        mock.patch.object(log, "commits_since", lambda head: []).start()

        # Widen the read-modify-write window so the race is provoked rather
        # than hoped for: every writer holds the file for a fifth of a second.
        def slow_facts() -> log.Facts:
            time.sleep(0.2)
            return facts

        mock.patch.object(log, "gather_facts", slow_facts).start()

        start = threading.Barrier(2)
        results: list[tuple[int, str]] = []

        def append(name: str) -> None:
            start.wait()
            results.append(log.insert_entry("Claude", "session-end", [name], [], [], []))

        threads = [
            threading.Thread(target=append, args=("window one",)),
            threading.Thread(target=append, args=("window two",)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual([code for code, _ in results], [0, 0])
        entries = log.split_entries(log.read_log())
        self.assertEqual(len(entries), 3, "an entry was overwritten")
        text = log.read_log()
        self.assertIn("window one", text)
        self.assertIn("window two", text)
        numbers = sorted(line.split(" ")[1] for line in text.splitlines() if line.startswith("## S-"))
        self.assertEqual(numbers, ["S-001", "S-002", "S-003"])

    def test_the_lock_is_exclusive(self) -> None:
        held = threading.Event()
        released = threading.Event()

        def hold() -> None:
            with log.log_lock():
                held.set()
                released.wait(timeout=5)

        holder = threading.Thread(target=hold)
        holder.start()
        self.assertTrue(held.wait(timeout=5))
        with mock.patch.object(log, "LOCK_TIMEOUT_SECONDS", 0.2):
            with self.assertRaises(TimeoutError):
                with log.log_lock():
                    pass
        released.set()
        holder.join(timeout=5)

    def test_a_failed_write_leaves_the_previous_log_intact(self) -> None:
        before = log.read_log()
        with mock.patch.object(log.Path, "write_text", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                log.write_log("replacement")
        self.assertEqual(log.read_log(), before)


class AutologTests(LogFixture):
    """The safety net under a window that does not get to write its own entry."""

    def test_nothing_is_written_when_the_newest_entry_covers_the_state(self) -> None:
        self.set_facts(head="abc1234", tree="clean")
        mock.patch.object(log, "commits_since", lambda head: []).start()
        mock.patch.object(log, "work_since_newest_entry", list).start()
        code, output = log.insert_entry(
            "Claude", "session-end", ["x"], [], [], [], only_if_moved=True
        )
        self.assertEqual(code, 0)
        self.assertEqual(output, "")
        self.assertEqual(len(log.split_entries(log.read_log())), 1)

    def test_an_entry_is_written_when_a_commit_landed(self) -> None:
        self.set_facts(head="abc1234", tree="clean")
        mock.patch.object(log, "commits_since", lambda head: ["def5678 a commit"]).start()
        code, output = log.insert_entry(
            "Claude", "session-end", ["x"], [], [], [], only_if_moved=True
        )
        self.assertEqual(code, 0)
        self.assertIn("S-002", output)

    def test_an_entry_is_written_when_a_file_was_touched_after_the_newest_one(self) -> None:
        self.set_facts(head="abc1234", tree="3 modified")
        mock.patch.object(log, "commits_since", lambda head: []).start()
        mock.patch.object(
            log,
            "work_since_newest_entry",
            lambda: [log.Change(" M", "mdcs/cloud/ingest.py", time.time())],
        ).start()
        code, output = log.insert_entry(
            "Claude", "session-end", ["x"], [], [], [], only_if_moved=True
        )
        self.assertEqual(code, 0)
        self.assertIn("working tree 3 modified", output)

    def test_writing_an_entry_does_not_itself_count_as_movement(self) -> None:
        """Otherwise the safety net fires after every properly logged session.

        The entry records the tree as it was before the entry existed, and
        writing it dirties the log — so a count comparison reports movement
        every time, and the log fills with machine entries chasing their own
        tail.
        """
        self.set_facts(head="abc1234", tree="1 modified")
        mock.patch.object(log, "commits_since", lambda head: []).start()
        now = time.time()
        mock.patch.object(
            log,
            "changed_paths",
            lambda: [
                log.Change(" M", str(self.log_path.name), now),
                log.Change(" M", str(self.lock_path.name), now),
            ],
        ).start()
        mock.patch.object(log, "ROOT", self.directory).start()
        self.assertEqual(log.work_since_newest_entry(), [])

    def test_the_machine_entry_says_it_is_machine_written(self) -> None:
        mock.patch.object(log, "commits_since", lambda head: ["def5678 a commit"]).start()
        mock.patch.object(
            log,
            "changed_paths",
            lambda: [log.Change(" M", "mdcs/cloud/ingest.py", time.time())],
        ).start()
        done, open_items = log.machine_entry_body()
        self.assertIn("Written automatically", done[0])
        self.assertIn("pointer, not an account", done[0])
        self.assertIn("def5678 a commit", " ".join(done))
        self.assertIn("mdcs/cloud/ingest.py", " ".join(done))
        self.assertIn("sweep", " ".join(open_items))


class ReadingTheNewestEntryTests(unittest.TestCase):
    def test_the_head_is_read_from_the_repository_line(self) -> None:
        entries = [entry(9, head="6fc29ff")]
        self.assertEqual(log.last_head(entries), "6fc29ff")

    def test_a_branch_name_is_not_mistaken_for_a_hash(self) -> None:
        # `main` is not hex, but `dead` and `beef` are, and a branch could be
        # called either. The Repository line's own wording settles it.
        entries = ["## S-001 — x\n\n- **Repository:** `beef` at `abc1234` (\"s\"), working tree clean"]
        self.assertEqual(log.last_head(entries), "abc1234")

    def test_the_time_is_read_back_from_the_heading(self) -> None:
        stamp = log.last_stamp([entry(9)])
        self.assertIsNotNone(stamp)
        assert stamp is not None
        self.assertEqual(stamp.strftime("%Y-%m-%d %H:%M"), "2026-09-02 10:00")

    def test_an_unparseable_heading_yields_no_time(self) -> None:
        self.assertIsNone(log.last_stamp(["## S-001 — sometime — Claude — session-end"]))
        self.assertIsNone(log.last_stamp([]))

    def test_an_empty_log_has_moved_by_definition(self) -> None:
        facts = log.Facts("s", "main", "abc1234", "s", 0, 0, 0)
        self.assertTrue(log.repository_has_moved(facts, []))


class FindingPastLessonsTests(unittest.TestCase):
    """A search stands in for reading every record before every task."""

    def setUp(self) -> None:
        self.directory = Path(tempfile.mkdtemp())
        (self.directory / "ERROR_LEARNING.md").write_text(
            "# Ledger\n\n## EL-11 — Uploads stall\n\nThe bucket refused.\n\n"
            "## EL-115 — A spend limit\n\nUploads were mentioned once.\n",
            encoding="utf-8",
        )
        (self.directory / "BUILD_STATUS.md").write_text(
            "## Steps\n\n| 7 | Read the long book | Done |\n| 8 | Uploads by hand | Open |\n",
            encoding="utf-8",
        )

    def titles(self, query: str) -> list[str]:
        return [
            passage.splitlines()[0]
            for _name, passage in log.find_passages(query, self.directory)
        ]

    def test_an_id_finds_its_own_entry_and_not_a_longer_one(self) -> None:
        self.assertEqual(self.titles("EL-11"), ["## EL-11 — Uploads stall"])
        self.assertEqual(self.titles("el-115"), ["## EL-115 — A spend limit"])

    def test_an_entry_about_the_words_comes_before_one_that_mentions_them(self) -> None:
        found = self.titles("uploads")
        self.assertEqual(found[-1], "## EL-115 — A spend limit")
        self.assertIn("| 8 | Uploads by hand | Open |", found)

    def test_every_word_must_be_there(self) -> None:
        self.assertEqual(self.titles("uploads bucket"), ["## EL-11 — Uploads stall"])
        self.assertEqual(self.titles("uploads giraffe"), [])


class InFlightTests(unittest.TestCase):
    """A window must be told what another window is still holding."""

    def test_a_recent_change_is_in_flight_and_an_old_one_is_not(self) -> None:
        fresh = log.Change(" M", "mdcs/cloud/ingest.py", time.time() - 60)
        stale = log.Change("??", "site/", time.time() - 60 * 60 * 5)
        self.assertTrue(fresh.in_flight)
        self.assertFalse(stale.in_flight)
        self.assertAlmostEqual(fresh.age_minutes, 1.0, places=0)
        self.assertEqual(log.in_flight_changes([fresh, stale]), [fresh])

    def test_a_change_in_the_future_is_not_negative(self) -> None:
        self.assertEqual(log.Change(" M", "x", time.time() + 600).age_minutes, 0.0)


class GitBackedTests(unittest.TestCase):
    """The parts that only mean anything against a real repository."""

    def setUp(self) -> None:
        self.addCleanup(mock.patch.stopall)
        self.directory = Path(tempfile.mkdtemp())
        self.git("git", "init", "-q", "-b", "main")
        self.git("git", "config", "user.email", "test@example.com")
        self.git("git", "config", "user.name", "Test")
        (self.directory / "docs").mkdir()
        self.log_path = self.directory / "docs" / "SESSION_LOG.md"
        write_log(self.log_path, "")
        (self.directory / "kept.txt").write_text("one\n", encoding="utf-8")
        self.git("git", "add", "-A")
        self.git("git", "commit", "-q", "-m", "first")
        self.head = self.git("git", "rev-parse", "--short", "HEAD").strip()
        for name, value in (
            ("ROOT", self.directory),
            ("LOG_PATH", self.log_path),
            ("LOCK_PATH", self.directory / "docs" / ".session_log.lock"),
        ):
            mock.patch.object(log, name, value).start()

    def git(self, *args: str) -> str:
        return subprocess.run(
            args, cwd=self.directory, capture_output=True, text=True, check=True
        ).stdout

    def test_changed_paths_reports_modified_and_untracked_newest_first(self) -> None:
        (self.directory / "new.txt").write_text("x", encoding="utf-8")
        time.sleep(0.02)
        (self.directory / "kept.txt").write_text("two\n", encoding="utf-8")
        changes = log.changed_paths()
        by_path = {change.path: change.status for change in changes}
        self.assertEqual(by_path["kept.txt"], " M")
        self.assertEqual(by_path["new.txt"], "??")
        self.assertEqual(changes[0].path, "kept.txt", "newest change comes first")

    def test_a_path_with_a_space_is_read_and_stat_ed(self) -> None:
        (self.directory / "two words.txt").write_text("x", encoding="utf-8")
        paths = {change.path: change for change in log.changed_paths()}
        self.assertIn("two words.txt", paths)
        self.assertGreater(paths["two words.txt"].mtime, 0)

    def test_the_sweep_names_the_commit_no_entry_accounts_for(self) -> None:
        write_log(self.log_path, entry(1, head=self.head))
        self.git("git", "add", "-A")
        self.git("git", "commit", "-q", "-m", "the unlogged one")
        (self.directory / "in_flight.txt").write_text("x", encoding="utf-8")
        text = log.build_sweep()
        self.assertIn("the unlogged one", text)
        self.assertIn("1 file changed", text)
        self.assertIn("in_flight.txt", text)
        self.assertIn("still being written", text)

    def test_the_brief_warns_about_another_window(self) -> None:
        write_log(self.log_path, entry(1, head=self.head))
        (self.directory / "theirs.txt").write_text("x", encoding="utf-8")
        text = log.build_brief(3)
        self.assertIn("Another window may be working right now", text)
        self.assertIn("theirs.txt", text)

    def test_a_repository_the_newest_entry_accounts_for_has_not_moved(self) -> None:
        """The whole point of the guard: a logged session gets no machine entry.

        The log file is dirty here, exactly as it is in life the moment after
        an entry is written, and that must not read as unlogged work.
        """
        facts = log.gather_facts()
        (self.directory / "kept.txt").write_text("mid-session\n", encoding="utf-8")

        def logged_at(moment: datetime) -> list[str]:
            stamp = moment.strftime("%Y-%m-%d %H:%M")
            write_log(
                self.log_path,
                f"## S-001 — {stamp} GMT — Claude — session-end\n\n"
                f"- **Repository:** `main` at `{facts.head}` (\"s\"),"
                f" working tree {facts.tree}\n\n",
            )
            return log.split_entries(log.read_log())

        now = datetime.now(log.TIMEZONE)
        # Logged just now, with the tree still dirty and the log itself dirty:
        # this is the state one second after a session writes its own entry.
        self.assertFalse(log.repository_has_moved(log.gather_facts(), logged_at(now)))
        # The same tree against an entry written an hour ago is unlogged work.
        self.assertTrue(
            log.repository_has_moved(
                log.gather_facts(), logged_at(now - timedelta(hours=1))
            )
        )


if __name__ == "__main__":
    unittest.main()
