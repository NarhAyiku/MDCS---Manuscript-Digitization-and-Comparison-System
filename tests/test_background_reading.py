"""Tests for the detached background reading runner."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mdcs import background_reading
from mdcs.background_reading import (
    background_read_status,
    dismiss_background_read,
    start_background_read,
    stop_background_read,
)


def _wait_until_not_running(
    project_root: Path,
    timeout: float = 10.0,
    *,
    channel: str | None = None,
) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = background_read_status(project_root, channel=channel)
        if status is not None and not status["running"]:
            return status
        time.sleep(0.1)
    raise AssertionError("The background process did not stop in time.")


class BackgroundReadingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.project_root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _patch_reader(self, body: str) -> None:
        script = self.project_root / "fake_reader.py"
        script.write_text(body, encoding="utf-8")
        patcher = mock.patch.object(
            background_reading, "READER_SCRIPT", script
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_no_state_means_no_status(self) -> None:
        self.assertIsNone(background_read_status(self.project_root))

    def test_unknown_scope_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            start_background_read(
                self.project_root,
                batch_id="batch-0001",
                scope="everything",
            )

    def test_the_reader_is_launched_with_the_transfer_consent_flag(
        self,
    ) -> None:
        self._patch_reader(
            "import sys, pathlib\n"
            "pathlib.Path(sys.argv[0]).with_name('argv.txt')"
            ".write_text(' '.join(sys.argv[1:]))\n"
        )
        start_background_read(
            self.project_root, batch_id="batch-0001", language="akan_twi"
        )
        _wait_until_not_running(self.project_root)
        recorded = (self.project_root / "argv.txt").read_text()
        self.assertIn("--send-to-ai", recorded)
        self.assertIn("akan_twi", recorded)

    def test_run_lifecycle_start_status_stop_dismiss(self) -> None:
        self._patch_reader("import time\ntime.sleep(60)\n")
        state = start_background_read(
            self.project_root, batch_id="batch-0001"
        )
        self.assertGreater(state["pid"], 0)

        status = background_read_status(self.project_root)
        self.assertIsNotNone(status)
        self.assertTrue(status["running"])
        self.assertEqual(status["batch_id"], "batch-0001")

        with self.assertRaises(RuntimeError):
            start_background_read(
                self.project_root, batch_id="batch-0001"
            )
        with self.assertRaises(RuntimeError):
            dismiss_background_read(self.project_root)

        self.assertTrue(stop_background_read(self.project_root))
        _wait_until_not_running(self.project_root)

        dismiss_background_read(self.project_root)
        self.assertIsNone(background_read_status(self.project_root))

    def test_finished_run_reports_completion_and_log(self) -> None:
        self._patch_reader("print('4 page(s) received a reading')\n")
        start_background_read(
            self.project_root, batch_id="batch-0001"
        )
        status = _wait_until_not_running(self.project_root)
        self.assertIn(
            "4 page(s) received a reading", "\n".join(status["log_tail"])
        )
        self.assertFalse(stop_background_read(self.project_root))
        dismiss_background_read(self.project_root)

    def test_channels_do_not_block_or_overwrite_each_other(self) -> None:
        self._patch_reader(
            "import time\n"
            "print('channel started', flush=True)\n"
            "time.sleep(60)\n"
        )
        manuscript = start_background_read(
            self.project_root, batch_id="batch-0001"
        )
        ebook = start_background_read(
            self.project_root,
            batch_id="batch-0002",
            channel="ebook",
        )
        self.assertNotEqual(manuscript["pid"], ebook["pid"])
        self.assertEqual(
            background_read_status(
                self.project_root, channel="ebook"
            )["batch_id"],
            "batch-0002",
        )
        self.assertEqual(
            background_read_status(self.project_root)["batch_id"],
            "batch-0001",
        )
        self.assertTrue(
            stop_background_read(self.project_root, channel="ebook")
        )
        self.assertTrue(stop_background_read(self.project_root))
        _wait_until_not_running(self.project_root, channel="ebook")
        _wait_until_not_running(self.project_root)
        dismiss_background_read(self.project_root, channel="ebook")
        dismiss_background_read(self.project_root)


if __name__ == "__main__":
    unittest.main()
