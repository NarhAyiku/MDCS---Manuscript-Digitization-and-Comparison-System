from __future__ import annotations

import unittest

from mdcs.continuity import ends_unfinished
from mdcs.gap_map import (
    CHECK,
    GAP,
    SheetText,
    attach_sheet_suggestions,
    build_flow_report,
    find_page_issues,
)
from mdcs.scattered import (
    DUPLICATE,
    LINKED,
    BookPage,
    ScatteredProposal,
    SheetPlacement,
)
from mdcs.sequencing import text_words


def _book(texts: list[str]) -> list[BookPage]:
    pages: list[BookPage] = []
    offset = 0
    for number, text in enumerate(texts, start=1):
        words = text_words(text)
        pages.append(
            BookPage(
                number=number,
                text=text.strip(),
                words=words,
                start_word=offset,
            )
        )
        offset += len(words)
    return pages


def _issues_of_kind(issues, kind):
    return [issue for issue in issues if issue.kind == kind]


class EndsUnfinishedTests(unittest.TestCase):
    def test_finished_sentence(self):
        self.assertFalse(ends_unfinished("Ɔkɔɔ fie."))

    def test_hyphen_split(self):
        self.assertTrue(ends_unfinished("ɔde abotare kasa kyerɛɛ abo-"))

    def test_missing_full_stop(self):
        self.assertTrue(ends_unfinished("na wɔn nyinaa tiee no"))

    def test_empty_text(self):
        self.assertFalse(ends_unfinished("   "))


class FindPageIssuesTests(unittest.TestCase):
    def test_clean_book_has_no_issues(self):
        book = _book(
            [
                "Ɔkyerɛkyerɛni no kaa asɛm no kyerɛɛ mmofra no nyinaa.",
                "Wɔn nyinaa tiee no komm wɔ asɔredan no mu da no.",
            ]
        )
        self.assertEqual(find_page_issues(book), [])

    def test_empty_page_is_a_gap(self):
        book = _book(
            [
                "Asɛm no fii ase wɔ kurom hɔ anɔpa bi.",
                "",
                "Na wɔn nyinaa san baa fie anwummere no.",
            ]
        )
        issues = _issues_of_kind(find_page_issues(book), "empty_page")
        self.assertEqual(len(issues), 1)
        issue = issues[0]
        self.assertEqual(issue.book_page, 2)
        self.assertEqual(issue.severity, GAP)
        self.assertEqual(issue.fill_gaps, (1, 2))
        self.assertEqual(issue.before_label, "book page 1")
        self.assertEqual(issue.after_label, "book page 3")

    def test_hyphen_break_not_continued_is_a_gap(self):
        book = _book(
            [
                "Ɔsɔfo no de anigye kasa kyerɛɛ wɔn nyinaa faa abo-",
                "Ɛda foforo bi na wɔkɔɔ afuom tenten no so bio.",
            ]
        )
        issues = _issues_of_kind(find_page_issues(book), "flow_break")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].severity, GAP)
        self.assertEqual(issues[0].book_page, 1)
        self.assertEqual(issues[0].fill_gaps, (1,))

    def test_hyphen_break_continued_is_fine(self):
        book = _book(
            [
                "Ɔsɔfo no de anigye kasa kyerɛɛ wɔn nyinaa faa abo-",
                "tare no ho asɛm na wɔn nyinaa tiee no komm.",
            ]
        )
        self.assertEqual(
            _issues_of_kind(find_page_issues(book), "flow_break"), []
        )

    def test_mid_sentence_break_is_a_check(self):
        book = _book(
            [
                "Abofra ketewa no nantew faa kwan tenten no so ara kosii",
                "Ɔhene no soree anɔpa na ɔfrɛɛ ne mpanyimfo nyinaa.",
            ]
        )
        issues = _issues_of_kind(find_page_issues(book), "flow_break")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].severity, CHECK)

    def test_trailing_page_number_is_not_a_broken_sentence(self):
        book = _book(
            [
                "Abofra no san baa fie anwummere no mu komm.\n\n143",
                "Ɔhene no soree anɔpa na ɔfrɛɛ ne mpanyimfo nyinaa.",
            ]
        )
        self.assertEqual(
            _issues_of_kind(find_page_issues(book), "flow_break"), []
        )

    def test_empty_quotation_is_a_gap(self):
        book = _book(
            [
                "Ɔkaa sɛ “” na ɔfaa ne kwan kɔɔ fie komm.",
            ]
        )
        issues = _issues_of_kind(find_page_issues(book), "empty_quote")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].severity, GAP)
        self.assertIn("just before the empty quotation", issues[0].before_label)

    def test_adjacent_straight_quotes_are_not_an_empty_quote(self):
        book = _book(
            [
                'Ɔkaa "yiye" "ampa" na ɔfaa ne kwan kɔɔ fie komm.',
            ]
        )
        self.assertEqual(
            _issues_of_kind(find_page_issues(book), "empty_quote"), []
        )

    def test_quote_spanning_pages_is_balanced(self):
        book = _book(
            [
                "Ɔsɔfo no kaa sɛ “monyɛ komm na muntie asɛm no",
                "efisɛ ɛho hia yɛn nyinaa ɛnnɛ da yi” na wɔyɛɛ komm.",
            ]
        )
        issues = find_page_issues(book)
        self.assertEqual(_issues_of_kind(issues, "open_quote"), [])
        self.assertEqual(_issues_of_kind(issues, "stray_quote"), [])

    def test_unclosed_quote_is_reported(self):
        book = _book(
            [
                "Ɔsɔfo no kaa sɛ “monyɛ komm na muntie asɛm no yiye.",
                "Ɛda foforo bi na wɔkɔɔ afuom tenten no so bio ampa.",
            ]
        )
        issues = _issues_of_kind(find_page_issues(book), "open_quote")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].book_page, 1)

    def test_symbol_heavy_page_is_a_check(self):
        book = _book(
            [
                "12 34 %% 56 ## 78 @@ 90 11 22 ¶¶ 33 asɛm no ni ampa yiye",
            ]
        )
        issues = _issues_of_kind(find_page_issues(book), "symbols")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].severity, CHECK)

    def test_unclear_markers_are_counted(self):
        book = _book(
            [
                "Asɛm no ⟦unclear⟧ na wɔn nyinaa tiee no ⟦unclear⟧ komm.",
            ]
        )
        issues = _issues_of_kind(find_page_issues(book), "unclear")
        self.assertEqual(len(issues), 1)
        self.assertIn("2", issues[0].description)


class SheetSuggestionTests(unittest.TestCase):
    def test_sheet_finishing_a_split_word_is_suggested(self):
        book = _book(
            [
                "Ɔsɔfo no de anigye kasa kyerɛɛ wɔn nyinaa faa abo-",
                "Ɛda foforo bi na wɔkɔɔ afuom tenten no so bio.",
            ]
        )
        issues = find_page_issues(book)
        sheets = [
            SheetText(
                page_id="sheet-1",
                page_name="IMG_0234.jpg",
                text=(
                    "tare no ho asɛm kyerɛɛ wɔn nyinaa wɔ asɔredan no mu."
                ),
            )
        ]
        attach_sheet_suggestions(issues, sheets)
        gap = _issues_of_kind(issues, "flow_break")[0]
        self.assertEqual(len(gap.suggestions), 1)
        self.assertEqual(gap.suggestions[0].page_name, "IMG_0234.jpg")
        self.assertFalse(gap.suggestions[0].already_placed)
        self.assertIn("split", gap.suggestions[0].reason)

    def test_unrelated_sheet_is_not_suggested(self):
        book = _book(
            [
                "Ɔsɔfo no de anigye kasa kyerɛɛ wɔn nyinaa faa abo-",
                "Ɛda foforo bi na wɔkɔɔ afuom tenten no so bio.",
            ]
        )
        issues = find_page_issues(book)
        sheets = [
            SheetText(
                page_id="sheet-1",
                page_name="IMG_0234.jpg",
                text="Nnwom foforo bi a wɔto no wɔ ayeforo ase no ni.",
            )
        ]
        attach_sheet_suggestions(issues, sheets)
        gap = _issues_of_kind(issues, "flow_break")[0]
        self.assertEqual(gap.suggestions, [])

    def test_placed_sheet_is_shown_as_already_placed(self):
        book = _book(
            [
                "Ɔsɔfo no de anigye kasa kyerɛɛ wɔn nyinaa faa abo-",
                "Ɛda foforo bi na wɔkɔɔ afuom tenten no so bio.",
            ]
        )
        issues = find_page_issues(book)
        proposal = ScatteredProposal(
            placements=[
                SheetPlacement(
                    page_id="sheet-1",
                    page_name="IMG_0234.jpg",
                    after_book_page=1,
                    confidence=LINKED,
                    include_in_book=True,
                )
            ],
            book_page_count=len(book),
        )
        attach_sheet_suggestions(issues, [], proposal)
        gap = _issues_of_kind(issues, "flow_break")[0]
        self.assertEqual(len(gap.suggestions), 1)
        self.assertTrue(gap.suggestions[0].already_placed)

    def test_duplicate_print_suggested_for_unclear_page(self):
        book = _book(
            [
                "12 34 %% 56 ## 78 @@ 90 11 22 ¶¶ 33 asɛm no ni ampa yiye",
            ]
        )
        issues = find_page_issues(book)
        proposal = ScatteredProposal(
            placements=[
                SheetPlacement(
                    page_id="sheet-1",
                    page_name="IMG_0234.jpg",
                    after_book_page=1,
                    confidence=DUPLICATE,
                    duplicate_of_page=1,
                    include_in_book=False,
                )
            ],
            book_page_count=len(book),
        )
        attach_sheet_suggestions(issues, [], proposal)
        symbol_issue = _issues_of_kind(issues, "symbols")[0]
        self.assertEqual(len(symbol_issue.suggestions), 1)
        self.assertIn("duplicate print", symbol_issue.suggestions[0].reason)

    def test_empty_page_suggestion_uses_both_neighbours(self):
        book = _book(
            [
                "Ɔsɔfo no de anigye kasa kyerɛɛ wɔn nyinaa faa abo-",
                "",
                "Ɛda foforo bi na wɔkɔɔ afuom tenten no so bio.",
            ]
        )
        issues = find_page_issues(book)
        sheets = [
            SheetText(
                page_id="sheet-1",
                page_name="IMG_0234.jpg",
                text="tare no ho asɛm kyerɛɛ wɔn nyinaa wɔ asɔredan no mu.",
            )
        ]
        attach_sheet_suggestions(issues, sheets)
        empty = _issues_of_kind(issues, "empty_page")[0]
        self.assertEqual(len(empty.suggestions), 1)


class BuildFlowReportTests(unittest.TestCase):
    def test_report_counts(self):
        book = _book(
            [
                "Ɔsɔfo no de anigye kasa kyerɛɛ wɔn nyinaa faa abo-",
                "",
                "Ɛda foforo bi na wɔkɔɔ afuom tenten no so bio.",
            ]
        )
        sheets = [
            SheetText(
                page_id="sheet-1",
                page_name="IMG_0234.jpg",
                text="tare no ho asɛm kyerɛɛ wɔn nyinaa wɔ asɔredan no mu.",
            )
        ]
        report = build_flow_report(book, sheets)
        self.assertEqual(report.page_count, 3)
        self.assertEqual(report.readable_count, 2)
        self.assertEqual(len(report.gaps), 1)
        self.assertEqual(report.filled_gap_count, 1)


if __name__ == "__main__":
    unittest.main()
