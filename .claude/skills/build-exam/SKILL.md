---
name: build-exam
description: Workflow B — search approved Hebrew math exercises by curriculum filters + semantic query, present them to the teacher in Hebrew, collect selection/order/points, and compile an RTL Hebrew .docx exam with native Word equations (optional answer key / version B). Use for requests like "תכין לי מבחן…", "find exercises on…", "build a worksheet".
---

# Build Exam (Workflow B)

## 1. Understand the request
Pull out the filters using `israeli-math-curriculum`: grade, level, domain or topics, bagrut_code, difficulty mix, number of questions, time, whether diagrams are needed, and which sources to exclude.
Ask only about things that change the search, for example a missing grade or level. Anything else uses a default.

## 2. Search
Call `hybrid_exercise_search(query_text=<Hebrew topic words>, grade, level, domain, bagrut_code, difficulty, has_diagram, limit=15)`.
- If there are fewer than about 5 results, loosen the filters one at a time (topic first, then difficulty) and tell the user what you changed.
- Ask for about 2–3 times as many results as the exam needs, so the user has a choice.
- `domain` takes a list for multi-topic exams, e.g. `["LP","SPACE"]`. For a balanced split, search each domain separately.
- Read the `warnings`:
  - "no result contains the query words": the bank likely has nothing on that topic. Say so; never present loosely similar exercises as a match.
  - "no approved exercises": tell the teacher that the exercises are still waiting for review. Search with `status="pending_review"` and compile with `allow_unapproved` only if the teacher asks for a draft.
- `needs_review: true` or `near_duplicates_hidden` are worth mentioning when you suggest an exercise.

## 3. Present the results in Hebrew
Use a compact list, one block per exercise:
```
[#ID 1234] כיתה י' · 4 יח"ל · גאומטריה (דמיון משולשים) · קושי: בינוני · 📐 שרטוט
מקור: מתכונת 1 – שאלון 471
<first ~2 lines of the text, math kept in $...$>
```
Then suggest a balanced choice (difficulty spread, topics covered, total time), for example: "הצעה: 1234, 1188, 1302, 1250 — 25 נק' כל אחת".
Ask the user to confirm or change the IDs, the order, the points per question (and per sub-question if needed), and the header details: title, school, grade, date, duration, instructions.

## 4. Compile
Call `compile_rtl_word_exam(exercise_ids=[ordered], header_info={title, school, grade, date, duration, instructions, points_per_question:{id:pts}, sub_points:{id:{"א":8,…}}}, output_path="/data/exports/exam_<YYYYMMDD_HHMM>.docx", options={answer_key:false, version_b:false, preview:true})`.
- Check that the points add up to the intended total (usually 100) **before** compiling. The result also warns when they don't.
- Only approved exercises compile. `allow_unapproved:true` makes a draft, and only when the teacher asks for one.
- With `preview:true`, open the returned `preview_pages` PNGs with Read. Check that the Hebrew isn't reversed, equations are present, and diagrams sit under the right question.
- Diagrams are placed after the question stem, before the first sub-question. Version B shuffles question order only.
- Return the exact path. Also give the Windows path (`d:\proj\MathExamBuilder\data\exports\...`), and say how many equations didn't convert, if any. Those appear as plain LaTeX text in the document.

## 5. Revisions
Swapping, reordering or changing points means compiling again with a new timestamp. Never overwrite an earlier export.
