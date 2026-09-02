from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mdcs.cloud import objects


class FakeBody:
    """A boto3 streaming body: read(n) until it is empty."""

    def __init__(self, data: bytes) -> None:
        self._buffer = data

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            chunk, self._buffer = self._buffer, b""
            return chunk
        chunk, self._buffer = self._buffer[:size], self._buffer[size:]
        return chunk


class FakeClient:
    """Records the calls made against it and answers with canned data."""

    def __init__(self, *, objects_by_key: dict[str, bytes] | None = None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.objects = dict(objects_by_key or {})
        self.pages: list[dict] = []

    def generate_presigned_url(self, operation, *, Params, ExpiresIn, HttpMethod):
        self.calls.append(
            (
                operation,
                {"Params": Params, "ExpiresIn": ExpiresIn, "Method": HttpMethod},
            )
        )
        return f"https://storage.invalid/{Params['Key']}?expires={ExpiresIn}"

    def list_objects_v2(self, **request):
        self.calls.append(("list_objects_v2", request))
        if self.pages:
            return self.pages.pop(0)
        prefix = request.get("Prefix", "")
        return {
            "Contents": [
                {"Key": key, "Size": len(value)}
                for key, value in self.objects.items()
                if key.startswith(prefix)
            ],
            "IsTruncated": False,
        }

    def get_object(self, *, Bucket, Key):
        self.calls.append(("get_object", {"Bucket": Bucket, "Key": Key}))
        if Key not in self.objects:
            raise KeyError(Key)
        return {"Body": FakeBody(self.objects[Key])}

    def put_object(self, **request):
        self.calls.append(("put_object", request))
        self.objects[request["Key"]] = request["Body"]

    def delete_object(self, **request):
        self.calls.append(("delete_object", request))
        self.objects.pop(request["Key"], None)

    #: Keys the fake refuses to delete, and the reason, for the batch call.
    refusals: dict[str, str] = {}

    def delete_objects(self, **request):
        self.calls.append(("delete_objects", request))
        errors = []
        for entry in request["Delete"]["Objects"]:
            key = entry["Key"]
            if key in self.refusals:
                errors.append({"Key": key, "Code": "AccessDenied", "Message": self.refusals[key]})
                continue
            self.objects.pop(key, None)
        return {"Errors": errors} if errors else {}


BUCKET_ENVIRONMENT = {
    "MDCS_OBJECT_STORE_BUCKET": "mdcs-pages",
    "MDCS_OBJECT_STORE_ENDPOINT": "https://account.r2.cloudflarestorage.com",
    "MDCS_OBJECT_STORE_ACCESS_KEY_ID": "key-id",
    "MDCS_OBJECT_STORE_SECRET_ACCESS_KEY": "secret",
}


class ObjectKeyTests(unittest.TestCase):
    """A key is built by MDCS, never taken from what a person typed."""

    def test_a_filename_cannot_escape_its_book(self) -> None:
        key = objects.source_key("book-1", "batch", 2, "../../etc/passwd")
        self.assertTrue(key.startswith("books/book-1/source/batch/"))
        self.assertNotIn("..", key)
        self.assertNotIn("/etc/", key)

    def test_a_book_id_cannot_escape_either(self) -> None:
        key = objects.source_key("../other", "b", 0, "x.png")
        self.assertTrue(key.startswith("books/other/"))

    def test_a_ghanaian_name_reduces_to_a_safe_recognisable_segment(self) -> None:
        """ɛ has no ASCII form, so it is dropped rather than transliterated.

        That is acceptable precisely because a key is an identifier and not
        a name: the slot number is what addresses the object, and the title
        a person sees comes from the book record. What must not happen is a
        raw non-ASCII byte reaching a signed key, and that is what this
        checks.
        """
        segment = objects.safe_segment("Nkyerɛkyerɛmu.png")
        self.assertEqual(segment, "Nkyerkyermu.png")
        self.assertTrue(segment.isascii())

    def test_an_unusable_name_falls_back_rather_than_vanishing(self) -> None:
        self.assertEqual(objects.safe_segment("…"), "file")
        self.assertEqual(objects.safe_segment(""), "file")

    def test_page_images_are_ordered_by_their_key(self) -> None:
        keys = [objects.page_image_key("b", n) for n in (2, 10, 1)]
        self.assertEqual(sorted(keys), [keys[2], keys[0], keys[1]])


class SettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        objects.reset_clients()

    def test_no_bucket_means_no_settings(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(objects.object_store_settings())
            self.assertFalse(objects.object_store_configured())

    def test_a_custom_endpoint_defaults_the_region_to_auto(self) -> None:
        with patch.dict(os.environ, BUCKET_ENVIRONMENT, clear=True):
            settings = objects.object_store_settings()
            self.assertIsNotNone(settings)
            self.assertEqual(settings.region, "auto")
            self.assertEqual(settings.bucket, "mdcs-pages")

    def test_amazon_without_an_endpoint_keeps_a_real_region(self) -> None:
        with patch.dict(
            os.environ, {"MDCS_OBJECT_STORE_BUCKET": "b"}, clear=True
        ):
            settings = objects.object_store_settings()
            self.assertIsNone(settings.endpoint_url)
            self.assertEqual(settings.region, "us-east-1")

    def test_a_nonsense_ttl_falls_back_instead_of_raising(self) -> None:
        with patch.dict(
            os.environ,
            {**BUCKET_ENVIRONMENT, "MDCS_UPLOAD_URL_TTL_SECONDS": "soon"},
            clear=True,
        ):
            settings = objects.object_store_settings()
            self.assertEqual(
                settings.upload_ttl_seconds, objects.DEFAULT_UPLOAD_TTL_SECONDS
            )

    def test_an_operation_without_a_bucket_says_which_variable_is_missing(
        self,
    ) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(objects.ObjectStoreNotConfigured) as caught:
                objects.presigned_upload("books/x/source/b/0000-a")
        self.assertIn("MDCS_OBJECT_STORE_BUCKET", str(caught.exception))


class TransferTests(unittest.TestCase):
    def setUp(self) -> None:
        objects.reset_clients()
        self.client = FakeClient()
        self.environment = patch.dict(
            os.environ, BUCKET_ENVIRONMENT, clear=True
        )
        self.environment.start()
        self.patcher = patch.object(
            objects, "client", lambda settings=None: self.client
        )
        self.patcher.start()
        self.directory = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self.patcher.stop()
        self.environment.stop()
        self.directory.cleanup()

    def test_the_signed_content_type_is_the_header_the_browser_must_send(
        self,
    ) -> None:
        ticket = objects.presigned_upload(
            "books/b/source/x/0000-a", content_type="application/octet-stream"
        )
        operation, recorded = self.client.calls[0]
        self.assertEqual(operation, "put_object")
        self.assertEqual(
            recorded["Params"]["ContentType"], "application/octet-stream"
        )
        self.assertEqual(
            ticket.headers["Content-Type"], "application/octet-stream"
        )
        self.assertEqual(ticket.method, "PUT")

    def test_listing_follows_every_page_and_sorts_by_key(self) -> None:
        self.client.pages = [
            {
                "Contents": [{"Key": "books/b/source/x/0002-c", "Size": 3}],
                "IsTruncated": True,
                "NextContinuationToken": "more",
            },
            {
                "Contents": [
                    {"Key": "books/b/source/x/0000-a", "Size": 1},
                    {"Key": "books/b/source/x/0001-b", "Size": 2},
                ],
                "IsTruncated": False,
            },
        ]
        found = objects.list_objects("books/b/source/x/")
        self.assertEqual(
            [item.key for item in found],
            [
                "books/b/source/x/0000-a",
                "books/b/source/x/0001-b",
                "books/b/source/x/0002-c",
            ],
        )
        continuation = [
            request.get("ContinuationToken")
            for name, request in self.client.calls
            if name == "list_objects_v2"
        ]
        self.assertEqual(continuation, [None, "more"])

    def test_a_download_is_streamed_and_published_only_when_complete(
        self,
    ) -> None:
        payload = b"x" * (3 * (1 << 20) + 17)
        self.client.objects["books/b/source/x/0000-a"] = payload
        target = Path(self.directory.name) / "nested" / "source.bin"
        objects.download_to("books/b/source/x/0000-a", target)
        self.assertEqual(target.read_bytes(), payload)
        self.assertFalse(target.with_name(target.name + ".part").exists())

    def test_a_failed_download_leaves_nothing_behind(self) -> None:
        target = Path(self.directory.name) / "source.bin"
        with self.assertRaises(objects.ObjectStoreError):
            objects.download_to("books/b/source/x/missing", target)
        self.assertFalse(target.exists())
        self.assertFalse(target.with_name(target.name + ".part").exists())

    def test_storing_a_page_image_records_its_type(self) -> None:
        objects.put_bytes("books/b/pages/00001.png", b"\x89PNG", content_type="image/png")
        _, request = self.client.calls[-1]
        self.assertEqual(request["ContentType"], "image/png")
        self.assertEqual(request["Key"], "books/b/pages/00001.png")


class DeletePrefixTests(TransferTests):
    """Removing a book's directory: batched, bounded, and honest."""

    def test_every_object_under_the_prefix_goes_in_one_request(self) -> None:
        for number in range(3):
            self.client.objects[f"books/b1/pages/{number:05d}.png"] = b"x"
        self.client.objects["books/b1/source/batch/0000-a.jpg"] = b"x"
        self.client.objects["books/b2/pages/00000.png"] = b"y"

        removed = objects.delete_prefix("books/b1/")

        self.assertEqual(removed, 4)
        self.assertEqual(list(self.client.objects), ["books/b2/pages/00000.png"])
        deletes = [call for call in self.client.calls if call[0] == "delete_objects"]
        self.assertEqual(len(deletes), 1)
        self.assertTrue(deletes[0][1]["Delete"]["Quiet"])

    def test_more_than_a_thousand_keys_go_in_more_than_one_request(self) -> None:
        for number in range(1001):
            self.client.objects[f"books/b1/pages/{number:05d}.png"] = b"x"
        removed = objects.delete_prefix("books/b1/")
        self.assertEqual(removed, 1001)
        deletes = [call for call in self.client.calls if call[0] == "delete_objects"]
        self.assertEqual(
            [len(call[1]["Delete"]["Objects"]) for call in deletes], [1000, 1]
        )
        self.assertEqual(self.client.objects, {})

    def test_nothing_under_the_prefix_is_nothing_to_do(self) -> None:
        self.assertEqual(objects.delete_prefix("books/b1/"), 0)
        self.assertEqual(
            [call for call in self.client.calls if call[0] == "delete_objects"], []
        )

    def test_a_refused_key_is_named(self) -> None:
        self.client.objects["books/b1/pages/00001.png"] = b"x"
        self.client.objects["books/b1/pages/00002.png"] = b"x"
        self.client.refusals = {"books/b1/pages/00002.png": "not yours"}
        with self.assertRaises(objects.ObjectStoreError) as caught:
            objects.delete_prefix("books/b1/")
        self.assertIn("books/b1/pages/00002.png", str(caught.exception))
        self.assertIn("not yours", str(caught.exception))

    def test_a_prefix_that_is_not_a_directory_is_refused(self) -> None:
        self.client.objects["books/b1/pages/00001.png"] = b"x"
        for bad in ("", "books/b1", "books"):
            with self.subTest(prefix=bad):
                with self.assertRaises(objects.ObjectStoreError):
                    objects.delete_prefix(bad)
        self.assertIn("books/b1/pages/00001.png", self.client.objects)

    def test_the_book_prefix_is_the_directory_the_other_prefixes_share(
        self,
    ) -> None:
        root = objects.book_prefix("b1")
        self.assertTrue(root.endswith("/"))
        for inside in (
            objects.source_prefix("b1"),
            objects.control_prefix("b1"),
            objects.page_image_key("b1", 1),
        ):
            self.assertTrue(inside.startswith(root), inside)
        self.assertFalse(objects.page_image_key("b10", 1).startswith(root))


class CompactUploadPoolTests(unittest.TestCase):
    """The encoding that made a pool big enough for a whole book affordable."""

    @staticmethod
    def a_ticket(slot: int, *, date: str = "20260830T000000Z", **overrides):
        fields = {
            "key": f"books/b/source/x/{slot:04d}-upload",
            "url": (
                f"https://s.invalid/bucket/books/b/source/x/{slot:04d}-upload"
                "?X-Amz-Algorithm=AWS4-HMAC-SHA256"
                f"&X-Amz-Date={date}"
                f"&X-Amz-Signature={slot:064x}"
            ),
            "method": "PUT",
            "headers": {"Content-Type": "application/octet-stream"},
            "expires_at": "2026-01-01T00:00:00+00:00",
        }
        fields.update(overrides)
        return objects.PresignedUpload(**fields)

    def rebuild(self, pool: dict) -> list[str]:
        urls = []
        for index, tail in enumerate(pool["tails"]):
            query = list(pool["shape"])
            for entry in pool["varying"]:
                query[entry["at"]] = f"{entry['name']}={entry['values'][index]}"
            urls.append(pool["prefix"] + tail + "?" + "&".join(query))
        return urls

    def test_it_rebuilds_the_urls_it_was_given(self) -> None:
        tickets = [self.a_ticket(slot) for slot in range(40)]
        pool = objects.compact_upload_pool(tickets)
        assert pool is not None
        self.assertEqual(self.rebuild(pool), [t.url for t in tickets])

    def test_only_the_signature_is_sent_per_slot_when_nothing_else_varies(
        self,
    ) -> None:
        pool = objects.compact_upload_pool([self.a_ticket(s) for s in range(40)])
        assert pool is not None
        self.assertEqual([e["name"] for e in pool["varying"]], ["X-Amz-Signature"])

    def test_a_date_that_ticked_over_is_carried_rather_than_refused(self) -> None:
        # Minting a long pool can cross a second boundary. Treating that as
        # unencodable would make the saving arrive or not arrive by luck.
        tickets = [
            self.a_ticket(slot, date=f"20260830T00000{slot % 2}Z")
            for slot in range(10)
        ]
        pool = objects.compact_upload_pool(tickets)
        assert pool is not None
        self.assertEqual(
            sorted(e["name"] for e in pool["varying"]),
            ["X-Amz-Date", "X-Amz-Signature"],
        )
        self.assertEqual(self.rebuild(pool), [t.url for t in tickets])

    def test_it_refuses_rather_than_guess_when_the_shape_differs(self) -> None:
        # Correct or nothing: a pool that cannot be encoded exactly must fall
        # back to full URLs, never to approximately-right ones.
        odd = self.a_ticket(1, url="https://s.invalid/bucket/other?Signature=z")
        self.assertIsNone(
            objects.compact_upload_pool([self.a_ticket(0), odd])
        )

    def test_it_refuses_when_the_headers_are_not_the_same(self) -> None:
        self.assertIsNone(
            objects.compact_upload_pool(
                [
                    self.a_ticket(0),
                    self.a_ticket(1, headers={"Content-Type": "image/png"}),
                ]
            )
        )

    def test_an_unsigned_url_has_no_template_to_find(self) -> None:
        self.assertIsNone(
            objects.compact_upload_pool(
                [self.a_ticket(0, url="https://s.invalid/bucket/plain")]
            )
        )

    def test_an_empty_pool_is_nothing_to_encode(self) -> None:
        self.assertIsNone(objects.compact_upload_pool([]))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
