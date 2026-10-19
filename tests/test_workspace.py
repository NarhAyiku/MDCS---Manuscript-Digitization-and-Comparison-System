"""Each account works in a directory of its own.

The sign-in gate says who arrived; ``mdcs.workspace`` says what they may
open. These tests cover the three answers — no account service, the owner,
anyone else — the refusal of an id that cannot be a directory name, and the
two-user denial EL-066 asked for: a page that account A puts in its store is
not there when account B opens theirs.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from mdcs.core import ProjectDataError, ProjectStore
from mdcs.workspace import (
    ACCOUNTS_DIRECTORY,
    OWNER_SETTING,
    WorkspaceError,
    account_directory_name,
    is_workspace_owner,
    workspace_root,
)

OWNER_ID = "6f1d2c3b-4a5e-4f60-9b71-8c2d3e4f5a6b"
OWNER_EMAIL = "Owner@Example.org"
OWNER = {"id": OWNER_ID, "email": OWNER_EMAIL}
VISITOR = {"id": "0a9b8c7d-6e5f-4a3b-2c1d-0e9f8a7b6c5d", "email": "visitor@example.org"}
ANOTHER = {"id": "11111111-2222-4333-8444-555555555555", "email": "another@example.org"}


def sample_png() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (40, 40), "white").save(buffer, format="PNG")
    return buffer.getvalue()


class WhichDirectoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project_dir = Path("/srv/mdcs/manuscript_project")

    def test_no_account_service_means_the_project_directory_itself(self) -> None:
        """A local run is unchanged: nobody is signed in, nothing moves."""

        with patch.dict(os.environ, {OWNER_SETTING: ""}, clear=False):
            self.assertEqual(workspace_root(self.project_dir, None), self.project_dir)
        with patch.dict(os.environ, {OWNER_SETTING: OWNER_ID}):
            self.assertEqual(workspace_root(self.project_dir, None), self.project_dir)

    def test_the_owner_named_by_id_keeps_the_project_directory(self) -> None:
        with patch.dict(os.environ, {OWNER_SETTING: OWNER_ID}):
            self.assertTrue(is_workspace_owner(OWNER))
            self.assertEqual(workspace_root(self.project_dir, OWNER), self.project_dir)

    def test_the_owner_named_by_email_keeps_it_whatever_the_case(self) -> None:
        for spelled in ("owner@example.org", "OWNER@EXAMPLE.ORG", "  Owner@Example.org "):
            with self.subTest(spelled=spelled):
                with patch.dict(os.environ, {OWNER_SETTING: spelled}):
                    self.assertTrue(is_workspace_owner(OWNER))
                    self.assertEqual(
                        workspace_root(self.project_dir, OWNER), self.project_dir
                    )

    def test_the_owner_id_is_matched_whatever_the_case(self) -> None:
        with patch.dict(os.environ, {OWNER_SETTING: OWNER_ID.upper()}):
            self.assertEqual(workspace_root(self.project_dir, OWNER), self.project_dir)

    def test_anyone_else_gets_a_directory_under_accounts(self) -> None:
        with patch.dict(os.environ, {OWNER_SETTING: OWNER_ID}):
            self.assertFalse(is_workspace_owner(VISITOR))
            self.assertEqual(
                workspace_root(self.project_dir, VISITOR),
                self.project_dir / ACCOUNTS_DIRECTORY / VISITOR["id"],
            )

    def test_with_no_owner_named_nobody_gets_the_project_directory(self) -> None:
        """An unset setting must never hand the shared root to anyone — not
        the owner, and not an account whose email happens to be empty."""

        with patch.dict(os.environ, {OWNER_SETTING: ""}):
            self.assertFalse(is_workspace_owner(OWNER))
            self.assertFalse(is_workspace_owner({"id": "abc", "email": ""}))
            self.assertEqual(
                workspace_root(self.project_dir, OWNER),
                self.project_dir / ACCOUNTS_DIRECTORY / OWNER_ID,
            )
        environment = {k: v for k, v in os.environ.items() if k != OWNER_SETTING}
        with patch.dict(os.environ, environment, clear=True):
            self.assertEqual(
                workspace_root(self.project_dir, OWNER),
                self.project_dir / ACCOUNTS_DIRECTORY / OWNER_ID,
            )

    def test_the_owner_setting_does_not_match_an_empty_email(self) -> None:
        with patch.dict(os.environ, {OWNER_SETTING: "   "}):
            self.assertFalse(is_workspace_owner({"id": "", "email": ""}))


class RefusedIdTests(unittest.TestCase):
    """An id that cannot be a directory name is refused, never worked around."""

    BAD_IDS = (
        "",
        "   ",
        "../x",
        "..",
        ".",
        "a/b",
        "a\\b",
        "with space",
        "-leading-dash",
        "x" * 65,
        "tab\tid",
        "dot.id",
    )

    def test_bad_ids_raise_rather_than_fall_back(self) -> None:
        project_dir = Path("/srv/mdcs/manuscript_project")
        with patch.dict(os.environ, {OWNER_SETTING: OWNER_ID}):
            for bad in self.BAD_IDS:
                with self.subTest(bad=bad):
                    with self.assertRaises(WorkspaceError):
                        account_directory_name({"id": bad, "email": "x@example.org"})
                    with self.assertRaises(WorkspaceError):
                        workspace_root(project_dir, {"id": bad, "email": "x@example.org"})

    def test_a_missing_id_raises(self) -> None:
        with patch.dict(os.environ, {OWNER_SETTING: OWNER_ID}):
            for user in ({}, {"email": "x@example.org"}, {"id": None}, {"id": 42}):
                with self.subTest(user=user):
                    with self.assertRaises(WorkspaceError):
                        workspace_root("/srv/mdcs", user)

    def test_the_refusal_is_the_kind_app_py_already_handles(self) -> None:
        self.assertTrue(issubclass(WorkspaceError, ProjectDataError))

    def test_the_refusal_names_no_id_and_no_code(self) -> None:
        with self.assertRaises(WorkspaceError) as caught:
            account_directory_name({"id": "../secret", "email": ""})
        message = str(caught.exception)
        self.assertNotIn("../secret", message)
        for leak in ("Traceback", "regex", "ValueError", "None"):
            self.assertNotIn(leak, message)
        self.assertIn("Sign out and sign in again", message)

    def test_good_ids_pass(self) -> None:
        for good in (VISITOR["id"], "abc", "A_b-9", "x" * 64):
            with self.subTest(good=good):
                self.assertEqual(account_directory_name({"id": good}), good)


class TwoAccountsTests(unittest.TestCase):
    """The denial test EL-066 asked for: one account cannot see another's."""

    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.project_dir = Path(self.directory.name)
        self.environment = patch.dict(os.environ, {OWNER_SETTING: OWNER_ID})
        self.environment.start()

    def tearDown(self) -> None:
        self.environment.stop()
        self.directory.cleanup()

    def open_store(self, user: dict | None) -> ProjectStore:
        return ProjectStore(workspace_root(self.project_dir, user))

    def test_two_accounts_work_in_two_different_directories(self) -> None:
        a = self.open_store(VISITOR)
        b = self.open_store(ANOTHER)
        self.assertNotEqual(a.root, b.root)
        self.assertEqual(a.root.parent, b.root.parent)
        self.assertEqual(a.root.parent.name, ACCOUNTS_DIRECTORY)
        self.assertTrue(a.root.is_dir())
        self.assertTrue(b.root.is_dir())

    def test_what_one_account_adds_the_other_does_not_see(self) -> None:
        a = self.open_store(VISITOR)
        batch = a.create_batch("Account A's letters")
        page = a.add_uploads([("page-1.png", sample_png())])["added"][0]

        # A new store carries one empty default batch of its own; what it
        # must not carry is anything of A's.
        b = self.open_store(ANOTHER)
        self.assertNotIn("Account A's letters", {item["name"] for item in b.batches()})
        self.assertEqual(b.all_pages(), [])
        self.assertNotIn(page["id"], {item["id"] for item in b.all_pages()})

        # A fresh store on A's workspace still has them: the pages went
        # somewhere durable, not nowhere.
        again = self.open_store(VISITOR)
        self.assertIn(batch["id"], {item["id"] for item in again.batches()})
        self.assertEqual([item["id"] for item in again.all_pages()], [page["id"]])

    def test_the_owner_sees_the_legacy_pages_and_nobody_elses(self) -> None:
        """The pages that were in the project directory before accounts
        were separated belong to the owner, and only the owner."""

        legacy = ProjectStore(self.project_dir)
        legacy_batch = legacy.create_batch("Before accounts")
        legacy.add_uploads([("page-1.png", sample_png())])

        owner = self.open_store(OWNER)
        self.assertEqual(owner.root, self.project_dir)
        self.assertIn(legacy_batch["id"], {item["id"] for item in owner.batches()})
        self.assertEqual(len(owner.all_pages()), 1)

        visitor = self.open_store(VISITOR)
        self.assertNotIn("Before accounts", {item["name"] for item in visitor.batches()})
        self.assertEqual(visitor.all_pages(), [])

        # And a visitor's own work does not appear in the owner's list.
        visitor.create_batch("The visitor's own")
        visitor.add_uploads([("page-1.png", sample_png())])
        owner_again = ProjectStore(self.project_dir)
        self.assertNotIn(
            "The visitor's own", {item["name"] for item in owner_again.batches()}
        )
        self.assertEqual(len(owner_again.all_pages()), 1)

    def test_no_account_service_opens_the_project_directory(self) -> None:
        store = self.open_store(None)
        self.assertEqual(store.root, self.project_dir)


if __name__ == "__main__":
    unittest.main()
