# What the library needs from MDCS, and what has to be built (2026-10-17)

The University of Ghana library (Balme Library, repository UGSpace, DSpace
9.3) has two kinds of material: newspapers held on 35 mm microfilm, already
scanned to PDF and OCR'd by a process that "sometimes misses text", and
deteriorating heritage manuscripts they will photograph or scan and send for
testing. What they want back is text they can search and copies they can put
in the repository and find again, including through ChatGPT. Sources for
every claim below are in [`PAGE_READING_RESEARCH.md`](PAGE_READING_RESEARCH.md)
§5–§6.

## 1. What MDCS does today that already serves them

*2026-10-18:* items 8, 9, 10, 13 and 14 below now exist (PRs #64–#70: searchable
photographs, Dublin Core, ALTO and METS, the acceptance gate, the second reader,
frame recovery and the newspaper simulation); 1–7, 11 and 12 remain.

- Reads a photographed or scanned page into structured text with Ghanaian
  characters preserved, keeps uncertain spans marked, and sets a finished
  page line for line beside the photograph.
- Accepts a PDF of many pages and reads from the pixels, so their existing
  badly OCR'd PDFs can simply be re-read.
- Exports Word, PDF, HTML, Markdown and plain text per batch.

## 2. What has to be created, in order

### A. Intake for film-scanned newspapers (first, because it unblocks testing)

1. **Two-up frame splitting.** A microfilm frame often holds two pages; each
   must become one page with its own number. Today a two-page frame is one
   page.
2. **Polarity and density.** Negative film comes in white-on-black; reels
   vary in density. Detect and invert; normalise contrast per reel, never
   per page alone.
3. **Scale.** Record the reduction ratio (or page size) so the output can
   say "300 dpi relative to the original", which is what libraries require.
4. **Deskew and crop before reading**, and keep the delivered image exactly
   the one the coordinates refer to.

### B. Newspaper layout in the reading

5. **New block kinds**: masthead, headline, subhead, byline, column, caption,
   advertisement, and a continuation marker ("continued on page N"). The
   schema today knows six book-page kinds only.
6. **Column-wise reading order** from the boxes (recursive XY-cut), with
   over-segmentation preferred: a merge across columns is the one error the
   libraries treat as fatal.
7. **Article zoning**: headline plus its body across columns and, later,
   across pages. Trove and Europeana deliver this; Chronicling America does
   not require it. Start with page-level, add article-level when they ask.

### C. The deliverables a repository expects

8. **PDF with a hidden text layer** (text under the page image), one per
   issue or per page as they choose; this is what Google Scholar, DSpace's
   own search and the AI search engines can read.
9. **ALTO XML per page** (word boxes, column order, language per block) and
   **METS per issue**; the archival standard every newspaper programme uses.
10. **Dublin Core metadata per item** (title, authors, date, abstract,
    language, subjects, type), filled from the reading and the issue, so the
    DSpace item page carries what the search engines actually cite.
11. **Issue-level structure**: title, ISO date, edition, page sequence, reel
    identifiers. A book pipeline has no equivalent.

### D. Quality and trust

12. **Ground truth and accuracy**: twenty microfilm pages transcribed by a
    person; report character and word error rates per page and per band.
    Libraries accept about 98 % character accuracy for search; publication
    needs near 99.95 %.
13. **Acceptance gate and second reader** per page: reject a reading that is
    cut off, repeats, or is far shorter than the ink; flag pages where two
    readers disagree.
14. **Plain-language failures**: an upload that fails says what and what to
    do, in one sentence, and never a code.

### E. Discoverability

15. Nothing AI-specific: UGSpace is already crawlable. The pipeline must
    deliver one item per discoverable unit with a selectable-text PDF and
    the Dublin Core above. Their one defect is on their side (the http
    handle redirect); tell them.

## 3. What to ask the library for

Updated 2026-10-18 after the programme (`PROGRAMME.md`): the full ask-list,
in blocking order, is in `PROGRAMME.md` § "What the simulation could not
settle". In short:

- Three to five scanned frames from one reel, as they come off the scanner
  (TIFF or the PDF they already make), with the reel's reduction ratio if
  known, and the OCR they currently get for the same frames.
- Three deteriorating manuscript pages, photographed flat under even light,
  and the same pages on a flatbed if they have one, so capture can be
  compared.
- One DSpace item they consider well described, as the metadata target.

## 4. Order and dependencies

A before B (nothing can be judged until frames split and read right); B5–B6
before C9 (ALTO needs the order); C8 and C10 can start now from the book
pipeline; D12 runs throughout; D13 is shared with the book product.
