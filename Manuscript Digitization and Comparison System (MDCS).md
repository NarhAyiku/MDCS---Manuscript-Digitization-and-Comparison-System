# Manuscript Digitization and Comparison System (MDCS)

**Version:** 1.1  
**Date:** July 25, 2026

## 1. Introduction

### Purpose

Develop a system to digitize a fragile 16th-century manuscript using mobile photography, perform OCR, allow manual corrections, and intelligently compare the extracted text against the published 1970s reference version. The goal is to produce an accurate, clean digital edition highlighting all differences.

### Scope

- Process 300+ pages
- Handle old printing styles, faded ink, and damaged/missing text
- Side-by-side comparison with difference highlighting
- Export final clean text (PDF + EPUB)

### Out of Scope

- Full print-ready typesetting
- Multi-user collaboration platform (single or small-team use)

## 2. User Roles

- **Primary User (Editor):** Uploads photos, runs OCR, performs corrections, and reviews comparisons.
- **Reviewer (Former Minister/Team):** Views comparison reports and suggests final changes.

## 3. Functional Requirements

### 3.1 Core Workflow

1. Batch upload page photos, with automatic page number detection or manual ordering.
2. Perform image preprocessing, including contrast enhancement, deskewing, and noise reduction.
3. Extract text using Tesseract OCR with custom configurations.
4. Provide a manual correction interface for low-confidence words or missing sections.
5. Import the published reference text, split by page, chapter, or section.
6. Automatically align and compare the two texts.
7. Display a visual side-by-side view with color-coded differences.
8. Generate a difference report with confidence scores.
9. Compile and export the final clean text.

### 3.2 Detailed Features

- Page ordering and reordering
- Sequential page mapping by default (for example, manuscript page 1 to reference page 1)
- Manual mapping override so a manuscript page can be assigned to a specific reference page, chapter, or section
- Failed page recovery through re-uploading and reprocessing individual pages
- Versioning of OCR output and corrections
- Audit trail of all manual changes
- Search within the manuscript and reference text

## 4. Non-Functional Requirements

- **OCR Accuracy Measurement:** Measure Character Error Rate (CER) and Word Error Rate (WER) against manually verified ground-truth text from representative sample pages. Use the `jiwer` library or Levenshtein distance for calculation.
- **OCR Accuracy Target:** After preprocessing, target at least 92% character accuracy on good-quality pages (CER of 8% or less) and at least 75% character accuracy on poor, heavily faded, or damaged pages (CER of 25% or less). Record WER alongside CER for each test.
- **Performance:** The initial target is to process 300 pages in under two hours on a standard laptop, including preprocessing and OCR. Treat this target as provisional until it is benchmarked with real manuscript samples and adjust the preprocessing pipeline or target as needed.
- **Usability:** Provide an intuitive interface for non-technical users.
- **Security and Privacy:** Store all data locally. Do not upload data to the cloud without explicit permission.
- **Reliability:** Gracefully handle failed OCR pages.

## 5. Data Model and Storage Structure

```text
/images/raw/         Original photos
/images/processed/   Preprocessed images
/text/ocr_raw/       Initial OCR output
/text/corrected/     Manually edited versions
/text/reference/     Imported published text
/comparisons/        Alignment results and reports
```

Use a SQLite database to track page status, manuscript-to-reference mappings, versions, and change history.

## 6. Text Alignment and Comparison Rules

- Use a combination of `difflib` and fuzzy matching with `rapidfuzz`.
- Handle insertions, deletions, and substitutions.
- Flag low-confidence OCR words with confidence below 70%.
- Allow user-defined rules for archaic spellings.
- Generate confidence scores per page and for the manuscript overall.

### Language and Typeface Requirements

- The manuscript contains some words in Twi.
- Preserve Twi words, characters, and diacritics throughout OCR, correction, comparison, storage, search, and export.
- Begin baseline testing with Tesseract's English configuration, then evaluate suitable Twi language data, custom dictionaries, and manuscript-specific training using real sample pages.
- Allow editors to add manuscript-specific Twi words and spelling variants to a custom OCR dictionary.
- Confirm the manuscript's primary language or languages during sample intake.
- Record whether each source is printed in an old typeface, handwritten, or mixed so that the appropriate OCR configuration can be applied.

## 7. System Architecture (High-Level Design)

- **Frontend:** Streamlit (Python) for fast prototyping and an effective image/text interface.
- **Backend:** Python 3.
- **OCR:** `pytesseract` with custom PSM, multilingual language data, custom dictionaries, and configuration settings.
- **Image Processing:** OpenCV.
- **Comparison:** `difflib`, `rapidfuzz`, and optional sentence transformers for semantic alignment.
- **Storage:** Local filesystem and SQLite.

### Technology Stack

- Python 3
- Streamlit
- `pytesseract`
- OpenCV
- `rapidfuzz`
- `sqlite3`
- `pdfkit` or WeasyPrint for export

## 8. Privacy, Backup, and Access Control

- Run all processing locally.
- Provide an automatic daily backup prompt for an external drive.
- Offer optional simple password protection for the application.

## 9. Acceptance Criteria and Testing Strategy

- Test with 10–20 real sample pages first.
- Create manually verified ground-truth transcriptions for the selected sample pages.
- Measure CER and WER before and after preprocessing, including samples containing Twi words.
- Test good-quality and poor-quality pages separately against their respective accuracy targets.
- Validate comparison accuracy through manual review.
- Validate sequential mapping, page reordering, and manual mapping overrides.
- Complete a user acceptance test in which the primary user performs the full workflow end-to-end.

## 10. Deployment and Maintenance

- Run locally with `streamlit run app.py`.
- Add a one-click installer using PyInstaller later, if needed.
- Make it easy to update OCR models or add new preprocessing steps.
