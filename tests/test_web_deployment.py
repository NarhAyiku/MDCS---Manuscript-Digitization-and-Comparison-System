"""The Modal web deployment and the clearing of unused page images.

``web_app.py`` is read rather than run: what matters is what it promises —
one container, none when nobody is looking, the door closed to strangers —
and the live checks in docs/DEPLOYMENT.md confirm the rest.
"""

from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import mdcs_prune_images as prune  # noqa: E402

from mdcs.cloud import db, objects  # noqa: E402
from mdcs.cloud.objects import StoredObject  # noqa: E402

NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)


def stored(key: str, *, hours: float | None = 48, size: int = 10) -> StoredObject:
    written = None if hours is None else (NOW - timedelta(hours=hours)).isoformat()
    return StoredObject(key=key, size=size, last_modified=written)


class WebDeploymentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = (ROOT / "mdcs" / "cloud" / "web_app.py").read_text("utf-8")

    def test_sessions_live_in_one_container_that_stops_when_unused(self) -> None:
        self.assertIn("max_containers=1,", self.source)
        self.assertIn("min_containers=0,", self.source)

    def test_a_public_address_asks_for_a_sign_in(self) -> None:
        self.assertIn('"MDCS_REQUIRE_AUTH": "1"', self.source)

    def test_it_runs_the_same_container_the_repository_builds(self) -> None:
        self.assertIn('REPOSITORY / "Dockerfile"', self.source)
        self.assertIn('"deploy/start.sh"', self.source)
        caddyfile = (ROOT / "deploy" / "Caddyfile").read_text("utf-8")
        self.assertIn("{$PORT:10000}", caddyfile)
        self.assertIn("PORT = 10000", self.source)

    def test_projects_outlive_the_container(self) -> None:
        self.assertIn("volumes={DATA_DIRECTORY: projects}", self.source)
        self.assertIn('f"{DATA_DIRECTORY}/manuscript_project"', self.source)

    def test_no_credential_is_written_into_the_file(self) -> None:
        for name in ("_API_KEY", "ANON_KEY", "DATABASE_URL", "SECRET_ACCESS", "TOKEN_SECRET"):
            self.assertNotIn(name, self.source)


class FormButtonTests(unittest.TestCase):
    """EL-201: "Sign in" was the page's dark ink on the button's dark green."""

    def test_every_rule_for_a_primary_button_covers_one_in_a_form(self) -> None:
        css = (ROOT / "mdcs" / "styles.py").read_text("utf-8")
        for ending in ("", " *", ":hover"):
            with self.subTest(ending=ending):
                plain = f'[data-testid="stDownloadButton"] button[kind="primary"]{ending}'
                form = (
                    '[data-testid="stFormSubmitButton"] '
                    f'button[kind="primaryFormSubmit"]{ending} {{{{'
                )
                self.assertIn(f"{plain},\n        {form}", css)


class UnusedImageTests(unittest.TestCase):
    def test_only_old_page_images_nothing_points_at_are_listed(self) -> None:
        used = "books/b/pages/00001-aaaa.png"
        old = "books/b/pages/00001-bbbb.png"
        items = [
            stored(used),
            stored(old),
            stored("books/b/pages/00002-cccc.png", hours=1),
            stored("books/b/pages/00003-dddd.png", hours=None),
            stored("books/b/source/batch/0001-photo.png"),
            stored("books/b/prepared/stamp/book.pdf"),
            stored("books/b/source/pages/x.png"),
        ]
        found = prune.unused_images(items, {used}, now=NOW)
        self.assertEqual([item.key for item in found], [old])

    def run_main(self, arguments: list[str], in_use: set[str]):
        items = [stored("books/b/pages/1-a.png"), stored("books/b/pages/1-b.png")]
        output = io.StringIO()
        with (
            mock.patch.object(prune, "load_project_environment"),
            mock.patch.object(db, "database_configured", return_value=True),
            mock.patch.object(objects, "object_store_configured", return_value=True),
            mock.patch.object(objects, "list_objects", return_value=items),
            mock.patch.object(db, "image_keys_in_use", return_value=in_use),
            mock.patch.object(objects, "delete_in_batches", return_value=1) as delete,
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            code = prune.main(arguments)
            removed = [list(call.args[0]) for call in delete.call_args_list]
        return code, removed, output.getvalue()

    def test_it_only_reports_unless_told_to_delete(self) -> None:
        code, removed, text = self.run_main([], {"books/b/pages/1-a.png"})
        self.assertEqual((code, removed), (0, []))
        self.assertIn("Nothing was removed", text)

    def test_deleting_removes_exactly_what_was_listed(self) -> None:
        code, removed, _ = self.run_main(["--delete"], {"books/b/pages/1-a.png"})
        self.assertEqual((code, removed), (0, [["books/b/pages/1-b.png"]]))

    def test_a_database_that_names_no_image_is_not_believed(self) -> None:
        code, removed, _ = self.run_main(["--delete"], set())
        self.assertEqual((code, removed), (2, []))


if __name__ == "__main__":
    unittest.main()
