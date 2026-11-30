---
name: review-extractions
description: QA procedure for exercises in status pending_review — compare extracted Hebrew+LaTeX text, metadata and diagrams against the source page, fix or flag, and approve into the searchable index. Use after ingestion, when the user asks to review/approve exercises, or when search returns garbled exercises.
---

# Review Extractions

Only `status = 'approved'` exercises appear in exam search by default.
This step is how exercises from `pending_review` get there.

## Per exercise
1. Call `get_exercise(id, include_source=true)`. It returns the text, metadata, diagram paths, and the source page image or DOCX snippet.
2. Check:
   - **Text:** matches the source, has no missing sub-questions, and the Hebrew isn't reversed. Run `validate_latex` on the text.
   - **Boundaries:** it's one complete question. Not two merged, not half of one.
   - **Diagrams:** every one that's referenced is attached, cropped tightly, and isn't cut off. Open the image with Read to look at it.
   - **Metadata:** codes are valid for `israeli-math-curriculum`, the grade and level match the questionnaire, and the difficulty is reasonable.
   - **Duplicates:** if `near_duplicate_of` is set, compare the two. If it really is a duplicate, call `update_exercise(id, status='duplicate')`.
3. Act:
   - If it's correct, call `update_exercise(id, status='approved')`.
   - If the fix is small (a typo, LaTeX, a tag), call `update_exercise(id, fields..., status='approved')`. The search vector is rebuilt automatically.
   - If it needs re-extraction, call `update_exercise(id, status='needs_reextract', review_note=...)` and pass it to `math-vision-extractor`.
4. Work in batches of 10–20. At the end, give a Hebrew summary: approved / fixed / re-extract / duplicate.

## Shortcut for trusted sources
These can be approved in bulk, after a spot check of 1 in 10:
- DOCX or Google Docs sources where `validate_latex` passes and nothing was flagged.
- Call `bulk_approve(job_id, sample_checked=true)`.
- Always review PDF and image sources one by one.
