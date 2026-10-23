from __future__ import annotations

import io
import unittest
import zipfile

from docx import Document

from mdcs import docx_apparatus as apparatus


def _saved(document) -> zipfile.ZipFile:
    """The document as a real .docx package, the way a reader receives it."""

    buffer = io.BytesIO()
    document.save(buffer)
    return zipfile.ZipFile(io.BytesIO(buffer.getvalue()))


class FootnoteTests(unittest.TestCase):
    def test_a_note_becomes_a_real_word_footnote(self) -> None:
        """A note set as small text at a page foot will not renumber, will
        not follow its reference, and does not survive conversion."""

        document = Document()
        paragraph = document.add_paragraph("The kings of this era")
        apparatus.Footnotes(document).add(paragraph, "Rattray, p. 214.")

        package = _saved(document)
        self.assertIn("word/footnotes.xml", package.namelist())
        notes = package.read("word/footnotes.xml").decode()
        self.assertIn("Rattray, p. 214.", notes)
        self.assertIn(
            "footnoteReference", package.read("word/document.xml").decode()
        )

    def test_a_notes_italic_is_written_as_a_run_of_its_own(self) -> None:
        """A footnote's italic case name printed roman in the Word edition
        while the body kept its italics (emphasis proof, 2026-10-01): the
        note was filed as one plain run whatever its spans said."""

        from mdcs.layout import EmphasisSpan, emphasised_runs

        document = Document()
        paragraph = document.add_paragraph("The kings of this era")
        text = "See Rattray, Ashanti Law, p. 214."
        runs = emphasised_runs(
            text,
            [
                EmphasisSpan(text="Ashanti Law", style="italic"),
                EmphasisSpan(text="214", style="bold"),
            ],
        )
        apparatus.Footnotes(document).add(paragraph, text, runs)

        notes = _saved(document).read("word/footnotes.xml").decode()

        def run_before(phrase: str) -> str:
            at = notes.index(phrase)
            return notes[notes.rfind("<w:r>", 0, at) : at]

        self.assertIn("<w:i/>", run_before("Ashanti Law"))
        self.assertNotIn("<w:b/>", run_before("Ashanti Law"))
        self.assertIn("<w:b/>", run_before("214"))
        self.assertNotIn("<w:i/>", run_before("See Rattray"))
        # The space between the note's number and its words survives, and
        # so does every word.
        self.assertIn(" See Rattray, ", notes)
        self.assertIn(", p. ", notes)

    def test_runs_that_do_not_spell_the_note_are_ignored(self) -> None:
        """The words win over the styling: runs for another note are
        dropped and the note is filed plain, never with the wrong words."""

        from mdcs.layout import EmphasisSpan, emphasised_runs

        document = Document()
        paragraph = document.add_paragraph("body")
        runs = emphasised_runs(
            "a different note", [EmphasisSpan(text="different", style="italic")]
        )
        apparatus.Footnotes(document).add(paragraph, "the note", runs)
        notes = _saved(document).read("word/footnotes.xml").decode()
        self.assertIn(" the note", notes)
        self.assertNotIn("different", notes)
        self.assertNotIn("<w:i/>", notes)

    def test_the_package_declares_the_footnotes_part(self) -> None:
        """Without the content type and the relationship, Word treats the
        file as corrupt rather than as a document missing its notes."""

        document = Document()
        apparatus.Footnotes(document).add(
            document.add_paragraph("body"), "a note"
        )
        package = _saved(document)

        self.assertIn(
            "footnotes+xml", package.read("[Content_Types].xml").decode()
        )
        self.assertIn(
            "footnotes.xml",
            package.read("word/_rels/document.xml.rels").decode(),
        )

    def test_a_note_is_planted_where_the_original_called_it(self) -> None:
        """The reading carries the printed marker in the body, so appending
        a reference instead of replacing it would leave two marks."""

        document = Document()
        paragraph = document.add_paragraph("dates accepted¹ and revised")
        notes = apparatus.Footnotes(document)

        self.assertTrue(notes.add_at_marker(paragraph, "¹", "Rattray."))
        self.assertNotIn("¹", paragraph.text)
        self.assertIn("dates accepted", paragraph.text)
        self.assertIn("and revised", paragraph.text)

    def test_two_notes_in_one_paragraph_both_survive(self) -> None:
        """Rebuilding the whole paragraph for the second marker deleted the
        first note's reference run, so a page with two notes lost one."""

        document = Document()
        paragraph = document.add_paragraph("first¹ and second² call")
        notes = apparatus.Footnotes(document)
        notes.add_at_marker(paragraph, "¹", "Rattray.")
        notes.add_at_marker(paragraph, "²", "Fynn.")

        package = _saved(document)
        body = package.read("word/document.xml").decode()
        filed = package.read("word/footnotes.xml").decode()
        self.assertEqual(body.count("footnoteReference"), 2)
        self.assertIn("Rattray.", filed)
        self.assertIn("Fynn.", filed)

    def test_an_absent_marker_leaves_the_paragraph_alone(self) -> None:
        """The caller falls back to attaching at the end of the page."""

        document = Document()
        paragraph = document.add_paragraph("no marker here")
        notes = apparatus.Footnotes(document)

        self.assertFalse(notes.add_at_marker(paragraph, "¹", "Rattray."))
        self.assertEqual(paragraph.text, "no marker here")


class NavigationTests(unittest.TestCase):
    def test_a_contents_entry_can_be_clicked_through(self) -> None:
        document = Document()
        heading = document.add_heading("Chapter One", 1)
        anchor = apparatus.safe_anchor("Chapter One", 0)
        apparatus.bookmark(heading, anchor)
        apparatus.add_internal_link(document.add_paragraph(), "Chapter One", anchor)

        body = _saved(document).read("word/document.xml").decode()
        self.assertIn("bookmarkStart", body)
        self.assertIn(anchor, body)

    def test_an_anchor_is_a_name_word_accepts(self) -> None:
        """Word takes letters, digits and underscores, and caps the length."""

        anchor = apparatus.safe_anchor("SECTION 1: MEANING OF ROYAL REGALIA", 3)

        self.assertTrue(anchor[0].isalpha())
        self.assertLessEqual(len(anchor), 40)
        self.assertTrue(all(c.isalnum() or c == "_" for c in anchor))

    def test_two_chapters_of_the_same_name_stay_apart(self) -> None:
        self.assertNotEqual(
            apparatus.safe_anchor("Introduction", 0),
            apparatus.safe_anchor("Introduction", 1),
        )


class PaginationTests(unittest.TestCase):
    def test_justified_text_is_hyphenated(self) -> None:
        """Justified text without hyphenation opens rivers of white space,
        which is the clearest sign a book was generated rather than set."""

        document = Document()
        apparatus.enable_hyphenation(document)

        settings = _saved(document).read("word/settings.xml").decode()
        self.assertIn("autoHyphenation", settings)
        self.assertIn("hyphenationZone", settings)

    def test_a_chapter_opens_on_a_right_hand_page(self) -> None:
        document = Document()
        document.add_paragraph("body")
        apparatus.start_on_recto(document.add_section())

        body = _saved(document).read("word/document.xml").decode()
        self.assertIn('w:val="oddPage"', body)

    def test_settings_are_written_once(self) -> None:
        """Called per export; a repeated element makes the file invalid."""

        document = Document()
        for _ in range(3):
            apparatus.enable_hyphenation(document)
            apparatus.update_fields_on_open(document)

        settings = _saved(document).read("word/settings.xml").decode()
        self.assertEqual(settings.count("autoHyphenation"), 1)
        self.assertEqual(settings.count("updateFields"), 1)


class PackageTests(unittest.TestCase):
    def test_the_whole_package_stays_well_formed(self) -> None:
        """Hand-written XML is the one place a export can produce a file
        that saves cleanly and then refuses to open."""

        from lxml import etree

        document = Document()
        paragraph = document.add_paragraph("body¹ text")
        notes = apparatus.Footnotes(document)
        notes.add_at_marker(paragraph, "¹", "a note")
        apparatus.enable_hyphenation(document)
        apparatus.update_fields_on_open(document)
        apparatus.set_kerning(document.styles["Normal"])
        apparatus.bookmark(document.add_heading("Chapter", 1), "MDCS_0_Chapter")
        apparatus.start_on_recto(document.add_section())

        package = _saved(document)
        for name in package.namelist():
            if name.endswith((".xml", ".rels")):
                etree.fromstring(package.read(name))


class TypesettingTests(unittest.TestCase):
    def test_a_raised_character_becomes_real_superscript(self) -> None:
        """Very few book faces carry ⁴-⁹. Times New Roman has ¹²³ and not
        ⁷, so a seventh footnote marker renders as a missing glyph."""

        document = Document()
        paragraph = document.add_paragraph("accepted\u2077 in that year")

        converted = apparatus.normalise_raised_characters(paragraph)

        self.assertEqual(converted, 1)
        self.assertNotIn("\u2077", paragraph.text)
        self.assertIn("accepted7", paragraph.text)
        self.assertEqual(
            [run.text for run in paragraph.runs if run.font.superscript], ["7"]
        )

    def test_a_raised_ordinal_keeps_its_letters_together(self) -> None:
        document = Document()
        paragraph = document.add_paragraph("the 7\u1d57\u02b0 year")

        apparatus.normalise_raised_characters(paragraph)

        self.assertEqual(
            [run.text for run in paragraph.runs if run.font.superscript], ["th"]
        )

    def test_surrounding_formatting_survives_the_change(self) -> None:
        document = Document()
        paragraph = document.add_paragraph()
        run = paragraph.add_run("a note\u2077 here")
        run.italic = True

        apparatus.normalise_raised_characters(paragraph)

        self.assertTrue(all(run.italic for run in paragraph.runs))

    def test_a_paragraph_without_raised_characters_is_untouched(self) -> None:
        document = Document()
        paragraph = document.add_paragraph("plain text")

        self.assertEqual(apparatus.normalise_raised_characters(paragraph), 0)
        self.assertEqual(paragraph.text, "plain text")

    def test_a_footnote_reference_is_not_destroyed_by_the_pass(self) -> None:
        """The pass runs last, over every paragraph, so it meets paragraphs
        that already carry a reference run. A reference has no text."""

        document = Document()
        paragraph = document.add_paragraph("first\u2077 call")
        apparatus.Footnotes(document).add(paragraph, "Rattray.")

        apparatus.normalise_raised_characters(paragraph)

        body = _saved(document).read("word/document.xml").decode()
        self.assertEqual(body.count("footnoteReference"), 1)

    def test_a_face_without_the_books_characters_is_rejected(self) -> None:
        """Georgia and Palatino have no ɛ, which a book of Ghanaian material
        cannot do without. Coverage decides, not looks."""

        import os

        times = "/System/Library/Fonts/Supplemental/Times New Roman.ttf"
        if not os.path.exists(times):
            self.skipTest("no local font to verify coverage against")

        chosen = apparatus.font_covering(
            {"\u025b", "a"}, (("Missing", "/nonexistent.ttf"), ("Times", times))
        )
        self.assertEqual(chosen, "Times")

    def test_no_covering_face_reports_rather_than_guesses(self) -> None:
        self.assertIsNone(
            apparatus.font_covering({"a"}, (("Missing", "/nonexistent.ttf"),))
        )

    def test_the_book_is_tagged_with_its_language(self) -> None:
        """Untagged, a book of Ghanaian material is underlined as misspelled
        almost throughout, and hyphenated by the wrong language's rules."""

        document = Document()
        apparatus.set_language(document, "en-GB")

        self.assertIn("en-GB", _saved(document).read("word/styles.xml").decode())

    def test_ligatures_and_leading_are_set_on_the_body(self) -> None:
        document = Document()
        style = document.styles["Normal"]
        apparatus.enable_ligatures(style)
        apparatus.set_leading(style, points=13.4)

        styles = _saved(document).read("word/styles.xml").decode()
        self.assertIn("ligatures", styles)
        self.assertIn("w:line", styles)


if __name__ == "__main__":
    unittest.main()


class CharacterWidthTests(unittest.TestCase):
    """``set_character_width`` writes Word's scale among the run's
    properties in the schema's order (EL-177)."""

    def test_the_width_precedes_the_size(self) -> None:
        from docx import Document
        from docx.oxml.ns import qn
        from docx.shared import Pt

        from mdcs.docx_apparatus import set_character_width

        run = Document().add_paragraph().add_run("three of")
        run.font.size = Pt(10)
        run.font.bold = True
        set_character_width(run, 93)
        tags = [child.tag.split("}")[1] for child in run._r.rPr]
        self.assertIn("w", tags)
        self.assertLess(tags.index("w"), tags.index("sz"))
        self.assertGreater(tags.index("w"), tags.index("b"))
        self.assertEqual(run._r.rPr.find(qn("w:w")).get(qn("w:val")), "93")
        set_character_width(run, 88)
        self.assertEqual(len(run._r.rPr.findall(qn("w:w"))), 1)
