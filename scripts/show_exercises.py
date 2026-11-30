"""Development helper: print the stored exercises of one source file.

Run inside the container:  python scripts/show_exercises.py FILE_ID [--full]
"""

import sys

from mathexam.db import connect

fid = int(sys.argv[1])
full = "--full" in sys.argv
with connect() as c:
    rows = c.execute(
        "SELECT e.id, e.ordinal, e.source_question_no, e.source_ref, e.grade, e.level, e.bagrut_code, e.domain,"
        "       e.topics, e.difficulty, e.diagram_count, e.needs_review, e.metadata_notes, e.total_points,"
        "       e.sub_points, e.hebrew_latex_text, e.solution_text, e.extraction_confidence,"
        "       (SELECT array_agg(d.kind || ':' || d.file_path ORDER BY d.ordinal) FROM diagrams d WHERE d.exercise_id = e.id) AS diagrams"
        "  FROM exercises e WHERE e.source_file_id = %s ORDER BY e.ordinal", (fid,)).fetchall()
for r in rows:
    text = r["hebrew_latex_text"] if full else r["hebrew_latex_text"][:500]
    print(f"--- #{r['id']} q{r['source_question_no']} | {r['source_ref']} | grade={r['grade']} {r['level']} "
          f"{r['bagrut_code']} {r['domain']} diff={r['difficulty']} pts={r['total_points']} "
          f"conf={r['extraction_confidence']} review={r['needs_review']} {r['metadata_notes'] or ''}")
    print(f"    topics={r['topics']} sub_points={r['sub_points']}")
    print(f"    diagrams={r['diagrams']}")
    print(text)
    if r["solution_text"]:
        print("    [solution]", r["solution_text"][:300 if not full else None])
print(f"=== {len(rows)} exercises")
