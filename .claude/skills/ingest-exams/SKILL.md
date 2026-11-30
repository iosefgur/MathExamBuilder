---
name: ingest-exams
description: Workflow A — index a Google Drive folder URL, local folder or NAS share of Hebrew math exams into PostgreSQL (dedupe, native DOCX/Google-Docs parsing, vision OCR for PDFs/images, diagrams, tagging, embeddings) and report results in Hebrew. Use when the user gives a folder/URL to add, or asks to re-run or resume ingestion.
---

# Ingest Exams (Workflow A)

The Python pipeline does the per-file work. The LLM only starts it, watches it and reports on it.
Don't call the per-page tools in a loop yourself unless you're debugging one file.

## Steps
1. **Identify the source.**
   - `drive.google.com/.../folders/<id>` means Drive.
   - A drive letter, `\\server\share` or `/mnt/...` means local or NAS.
   - Tell the user which source you'll read and ask for confirmation before reading a new root folder.
   `source` can be a Drive folder URL, `library` (the local sample folder), `nas` (the NAS exam library), a Windows path under `d:\proj\MathExamBuilder\library`, or a UNC path under `\\MY-NAS\projects`.
2. **Dry run.** Call `run_ingestion(source, dry_run=true)`. It changes nothing and returns `counts`:
   - `new`: would be registered.
   - `duplicate_content`: the same content is already known. Duplicates are matched by sha256, Drive md5, or the Word fingerprint (hash of `word/document.xml`).
   - `known`: unchanged since the last run.
   - `skipped_<reason>`: `twin` (a PDF with a Word file of the same name), `language` (Russian), `excluded` (the `Nushaot` folder), `system`, `unsupported`.
   - It also returns `samples` with example paths.
   - In a dry run, duplicates among Drive **Google Docs** can't be detected (that needs an export). They're caught in the real run.
3. **Start.** Call `run_ingestion(source)`. The worker in the container runs the job. The tool waits up to `wait_seconds` (default 30), then returns the job. Skipped files aren't registered; they're only counted.
   - Phase 1 ends with files in status `staged`. Extraction (phase 2+) picks them up from there.
   - **Drive:** Google Docs are exported as .docx and handled the same way as .docx files.
   - **DOCX:** read directly with Pandoc (OMML becomes LaTeX), with images taken from the document. The LLM splits the text into exercises and tags them. No OCR.
   - **PDF and images:** rendered at 200 DPI, read by the vision model (Gemini by default), then diagrams are cropped.
   - Every exercise gets a bge-m3 search vector, is checked for near-duplicates, and is stored with `status = 'pending_review'`.
4. **Monitor.** Call `ingestion_status(job_id)` no more than every few minutes, or when the user asks. Don't poll in a tight loop.
5. **Handle failures.** Files with `status = 'failed'` keep their error. Re-run them with `run_ingestion(source, retry_failed=true)`. If one file keeps failing, hand it to `math-vision-extractor`.
6. **Report in Hebrew.** Use this format:
   ```
   סיכום קליטה — <שם התיקייה>
   קבצים שנסרקו: N | חדשים: N | כפולים (דולגו): N | ללא שינוי: N | נכשלו: N
   דולגו לפי סיבה: תאום PDF: N | רוסית: N | נוסחאות: N | לא נתמך: N | מערכת: N
   תרגילים שנוספו: N | עם שרטוט: N | חשד לכפילות: N | ממתינים לבדיקה: N   (from phase 2 on)
   ```
   Then offer to run the `review-extractions` step.

## Rules
- Never read or print `config/*.json` or `.env`.
- Running the same source again is safe: the file registry is idempotent.
- Hints from folder and file names (grade, level, questionnaire, year) are passed to the tagging step. See `israeli-math-curriculum`.
