from __future__ import annotations

import base64
import unittest
from dataclasses import dataclass, field

from mdcs.facsimile import (
    facsimile_html_bytes,
    layout_to_markdown,
    markdown_bytes,
    render_character_diff_html,
    render_facsimile_html,
    render_zoomable_image_html,
)


@dataclass
class DummyBlock:
    id: str
    kind: str
    order: int
    text: str
    label: str | None = None
    reconstructed: bool = False
    needs_review: bool = False
    accepted: bool = True


@dataclass
class DummyDocument:
    title: str = "Akan <Archive>"
    language: str = "ak"
    blocks: list[DummyBlock] = field(default_factory=list)


class FacsimileRendererTests(unittest.TestCase):
    def sample_document(self) -> DummyDocument:
        return DummyDocument(
            blocks=[
                DummyBlock(
                    "body-1",
                    "body_paragraph",
                    20,
                    'Ɔbarima & Ɛna <script>alert("x")</script>',
                ),
                DummyBlock(
                    "header-1",
                    "page_header",
                    10,
                    "COSMOLOGY AND RELIGION",
                ),
                DummyBlock(
                    "verse-1",
                    "special_passage",
                    30,
                    "Ŋmofra\nnhwɛ",
                    label="(a)",
                ),
                DummyBlock(
                    "repair-1",
                    "overlay_fragment",
                    35,
                    "repaired wording",
                    reconstructed=True,
                    needs_review=True,
                    accepted=False,
                ),
                DummyBlock(
                    "footnote-1",
                    "footnote",
                    40,
                    "A source with ɔ́.",
                    label="⁷",
                ),
            ]
        )

    def test_facsimile_is_complete_ordered_and_escapes_untrusted_text(self) -> None:
        result = render_facsimile_html(self.sample_document())

        self.assertTrue(result.startswith("<!doctype html>"))
        self.assertIn('<meta charset="utf-8">', result)
        self.assertIn("Content-Security-Policy", result)
        self.assertIn("Ɔbarima &amp; Ɛna", result)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", result)
        self.assertNotIn('<script>alert("x")</script>', result)
        self.assertLess(
            result.index("COSMOLOGY AND RELIGION"),
            result.index("Ɔbarima"),
        )
        self.assertLess(result.index("Ŋmofra"), result.index("⁷"))
        self.assertNotIn("repaired wording", result)
        with_unaccepted = render_facsimile_html(
            self.sample_document(),
            include_unaccepted=True,
        )
        self.assertIn("Reconstructed · check this text", with_unaccepted)
        self.assertIn("repaired wording", with_unaccepted)
        self.assertIn('class="footnotes"', result)

    def test_facsimile_preserves_literal_extended_characters_and_case(self) -> None:
        literal = "Ɔ̀dɔ̃ ɛ̄ ŋ ɖ ɣ ɲ ʃ ʒ ʔ n̩ kʷ t͡ʃ ⁷⁸ “—”"
        document = DummyDocument(
            blocks=[
                DummyBlock("heading", "page_header", 0, "Nkyerɛwee"),
                DummyBlock("body", "body_paragraph", 1, literal),
                DummyBlock("page", "page_number", 2, "ɔ-7"),
            ]
        )

        result = render_facsimile_html(document)

        self.assertIn("Nkyerɛwee", result)
        self.assertNotIn("NKYERƐWEE", result)
        self.assertIn(literal, result)
        self.assertIn('<p class="page-number">ɔ-7</p>', result)
        header_css = result.split(".page-header {", 1)[1].split("}", 1)[0]
        self.assertNotIn("text-transform", header_css)
        self.assertIn("hyphens:none", result)
        self.assertIn('translate="no"', result)

    def test_facsimile_bytes_preserve_utf8_and_escape_title(self) -> None:
        document = self.sample_document()
        data = facsimile_html_bytes(document, title='Ɛ & <History>')
        result = data.decode("utf-8")

        self.assertIn("<title>Ɛ &amp; &lt;History&gt;</title>", result)
        self.assertIn("Ɔbarima", result)
        self.assertIn("padding:40px 20px", result)

    def test_unknown_block_kind_is_rendered_as_plain_body_text(self) -> None:
        document = DummyDocument(
            blocks=[
                DummyBlock(
                    "unknown",
                    'evil" onclick="alert(1)',
                    1,
                    "<b>plain text</b>",
                )
            ]
        )
        result = render_facsimile_html(document)

        self.assertIn('class="body-paragraph"', result)
        self.assertIn("&lt;b&gt;plain text&lt;/b&gt;", result)
        self.assertNotIn("onclick=", result)


class ImageViewerTests(unittest.TestCase):
    def test_viewer_embeds_only_base64_raster_data_and_escapes_alt_text(self) -> None:
        payload = b"\x89PNG\r\nsample"
        result = render_zoomable_image_html(
            payload,
            mime_type="image/png",
            alt_text='Page "one" <script>bad</script>',
        )

        expected_data = base64.b64encode(payload).decode("ascii")
        self.assertIn(f"data:image/png;base64,{expected_data}", result)
        self.assertIn(
            'alt="Page &quot;one&quot; &lt;script&gt;bad&lt;/script&gt;"',
            result,
        )
        self.assertNotIn("<script>bad</script>", result)
        self.assertIn('id="zoom-in"', result)
        self.assertIn('id="viewport"', result)

    def test_viewer_rejects_active_or_empty_image_data(self) -> None:
        with self.assertRaises(ValueError):
            render_zoomable_image_html(
                b"<svg><script /></svg>",
                mime_type="image/svg+xml",
            )
        with self.assertRaises(ValueError):
            render_zoomable_image_html(b"", mime_type="image/png")


class CharacterDiffTests(unittest.TestCase):
    def test_diff_escapes_both_sides_and_marks_changes(self) -> None:
        result = render_character_diff_html(
            "<script>old</script>",
            "<b>new</b>",
            baseline_label='First "read"',
        )

        self.assertIn("&lt;", result)
        self.assertNotIn("<script>old</script>", result)
        self.assertNotIn("<b>new</b>", result)
        self.assertIn('class="removed"', result)
        self.assertIn('class="added"', result)
        self.assertIn('aria-label="First &quot;read&quot;"', result)

    def test_diff_normalizes_equivalent_unicode(self) -> None:
        result = render_character_diff_html("Ɛ\u0301", "Ɛ́")

        self.assertIn('<span class="same">Ɛ́</span>', result)
        self.assertNotIn('class="removed"', result)
        self.assertNotIn('class="added"', result)


class MarkdownRendererTests(unittest.TestCase):
    def test_markdown_preserves_structure_unicode_and_marks_repairs(self) -> None:
        document = FacsimileRendererTests().sample_document()
        result = layout_to_markdown(
            document,
            title="Ɛ Project",
            include_unaccepted=True,
        )

        self.assertTrue(result.startswith("# Ɛ Project\n"))
        self.assertIn("## COSMOLOGY AND RELIGION", result)
        self.assertIn("Ɔbarima &amp; Ɛna &lt;script&gt;", result)
        self.assertIn("> **(a)** Ŋmofra", result)
        self.assertIn("> **Reconstructed fragment — review needed:**", result)
        self.assertIn("\n\n---\n\n**⁷** A source with ɔ́.", result)
        self.assertTrue(result.endswith("\n"))

    def test_markdown_excludes_unaccepted_reconstruction_by_default(self) -> None:
        document = FacsimileRendererTests().sample_document()

        self.assertNotIn("repaired wording", layout_to_markdown(document))
        self.assertIn(
            "repaired wording",
            layout_to_markdown(document, include_unaccepted=True),
        )

    def test_markdown_bytes_are_utf8(self) -> None:
        document = DummyDocument(
            blocks=[
                DummyBlock("body", "body_paragraph", 1, "Ɔ Ɛ Ŋ ɔ ɛ ŋ ⁷ ⁸")
            ]
        )

        self.assertIn(
            "Ɔ Ɛ Ŋ ɔ ɛ ŋ ⁷ ⁸",
            markdown_bytes(document).decode("utf-8"),
        )


if __name__ == "__main__":
    unittest.main()
