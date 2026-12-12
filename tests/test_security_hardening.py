"""The doors closed on 2026-12-12 (EL-197), each held shut by a test."""

from __future__ import annotations

import io
import os
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from mdcs import core, visitor_errors
from mdcs.cloud import db
from mdcs.pages import cloud_pipeline

ROOT = Path(__file__).resolve().parents[1]


class _Cursor:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> bool:
        return False

    def execute(self, sql, parameters=()) -> None:
        self.log.append(" ".join(str(sql).split()).lower())


class SessionTableTests(unittest.TestCase):
    def _run(self, row):
        log: list[str] = []
        opened: list[int] = []

        @contextmanager
        def connection():
            opened.append(1)
            yield mock.Mock(cursor=lambda: _Cursor(log))

        with mock.patch.object(db, "_execute", return_value=row), mock.patch.object(
            db, "connection", connection
        ):
            db.ensure_session_table()
        return log, opened

    def test_a_missing_table_is_created_and_closed_in_one_transaction(self) -> None:
        log, opened = self._run(None)
        self.assertEqual(len(opened), 1)
        text = " ; ".join(log)
        self.assertLess(
            text.index("create table if not exists mdcs_sessions"),
            text.index("enable row level security"),
        )
        for role in ("anon", "authenticated"):
            self.assertIn(f"revoke all on mdcs_sessions from {role}", text)

    def test_a_table_left_open_is_closed_on_the_next_sign_in(self) -> None:
        log, _ = self._run({"closed": False})
        self.assertIn("enable row level security", " ".join(log))

    def test_a_closed_table_is_left_alone(self) -> None:
        log, opened = self._run({"closed": True})
        self.assertEqual((log, opened), ([], []))


class DatabaseEncryptionTests(unittest.TestCase):
    def test_a_remote_database_must_be_encrypted(self) -> None:
        self.assertEqual(
            db._tls_options("postgresql://u:p@db.example.org:6543/x"),
            {"sslmode": "require"},
        )

    def test_a_stated_mode_and_a_local_database_are_respected(self) -> None:
        self.assertEqual(
            db._tls_options("postgresql://u:p@db.example.org/x?sslmode=verify-full"), {}
        )
        self.assertEqual(db._tls_options("postgresql://u:p@localhost/x"), {})


class BookOwnershipTests(unittest.TestCase):
    def test_only_the_owner_can_open_a_book(self) -> None:
        with mock.patch.object(cloud_pipeline, "_owner_id", return_value="me"):
            self.assertTrue(cloud_pipeline._belongs_to_visitor({"owner_id": "me"}))
            self.assertFalse(cloud_pipeline._belongs_to_visitor({"owner_id": "you"}))
            self.assertFalse(cloud_pipeline._belongs_to_visitor({"owner_id": None}))

    def test_a_deployment_without_accounts_has_no_owner_to_check(self) -> None:
        with mock.patch.object(cloud_pipeline, "_owner_id", return_value=None):
            self.assertTrue(cloud_pipeline._belongs_to_visitor({"owner_id": None}))


class VisitorErrorTests(unittest.TestCase):
    def test_a_library_error_is_not_shown_on_a_public_deployment(self) -> None:
        with mock.patch.dict(os.environ, {"MDCS_REQUIRE_AUTH": "1"}), self.assertLogs(
            "mdcs.errors", "ERROR"
        ):
            said = visitor_errors.explain(RuntimeError("https://secret-host/bucket"))
            unreachable = visitor_errors.explain(db.DatabaseUnreachable("pooler-host"))
        self.assertNotIn("secret-host", said)
        self.assertIn("Reference", said)
        self.assertNotIn("pooler-host", unreachable)

    def test_our_own_sentences_are_shown_everywhere(self) -> None:
        with mock.patch.dict(os.environ, {"MDCS_REQUIRE_AUTH": "1"}):
            self.assertEqual(
                visitor_errors.explain(db.DatabaseError("Book x is not here.")),
                "Book x is not here.",
            )


class WordFileSizeTests(unittest.TestCase):
    def test_a_word_file_that_unpacks_too_large_is_refused(self) -> None:
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", b"<a>" + b" " * 5000 + b"</a>")
        with mock.patch.object(core, "MAX_WORD_TEXT_BYTES", 1000):
            with self.assertRaisesRegex(ValueError, "too large"):
                core.decode_reference_upload("book.docx", data.getvalue())


class DeploymentTests(unittest.TestCase):
    def test_every_answer_carries_the_protective_headers(self) -> None:
        caddy = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
        shared = caddy[: caddy.index("# --- the application")]
        for header in (
            "Strict-Transport-Security",
            "frame-ancestors 'self'",
            "X-Frame-Options SAMEORIGIN",
            "X-Content-Type-Options nosniff",
        ):
            with self.subTest(header=header):
                self.assertIn(header, shared)

    def test_the_image_installs_the_tested_versions(self) -> None:
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("-r requirements.txt -c constraints.txt", dockerfile)
        pinned = (ROOT / "constraints.txt").read_text(encoding="utf-8").lower()
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
            name = line.split("#")[0].strip().lower()
            if not name:
                continue
            name = name.split(">")[0].split("[")[0].replace("_", "-")
            with self.subTest(package=name):
                self.assertIn(f"{name}==", pinned.replace("_", "-"))


if __name__ == "__main__":
    unittest.main()
