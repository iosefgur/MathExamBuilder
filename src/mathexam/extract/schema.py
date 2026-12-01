"""The JSON structure the LLM must return (also sent as the response schema)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class SubPart(BaseModel):
    label: str = Field(description="Sub-question marker exactly as used in the text, e.g. 'א', 'ב', '1'")
    points: int | None = Field(default=None, description="Points for this sub-question, if stated")


class DiagramRef(BaseModel):
    image_id: int | None = Field(default=None, description="Native mode: the N of [IMG N]")
    page: int | None = Field(default=None, description="Vision mode: the N of [PAGE N]")
    bbox: list[int] | None = Field(
        default=None,
        description="[ymin, xmin, ymax, xmax] normalized 0-1000 within that image/page, tightly around the "
                    "figure including its labels. Omit in native mode to use the whole image.")
    kind: str = Field(default="diagram", description="diagram | graph | table | question_image | other")


class Exercise(BaseModel):
    continues_previous: bool = Field(
        default=False, description="True only for the first item when it continues an exercise from the "
                                   "previous chunk/pages (no new question start is visible)")
    source_question_no: str | None = Field(default=None, description="Question number in the source, e.g. '3'")
    source_ref: str | None = Field(default=None, description="Per-exercise source line, e.g. "
                                   "'בגרות קיץ תשפ\"ד, מועד א\\'' or 'שאלון 381: מועד א\\' קיץ תשע\"ט 2019'")
    text: str = Field(description="The full exercise in Hebrew with ALL math in $...$ LaTeX; "
                                  "sub-questions each on their own line starting with their marker")
    solution_short: str | None = Field(
        default=None, description="Final values only, per sub-question (e.g. 'א. $x=3$ ב. $0.25$'), as given in the source")
    solution_long: str | None = Field(
        default=None, description="The worked solution as written in the source (explanation, ending with the final "
                                  "values); null when the source gives only final values")
    sub_parts: list[SubPart] = Field(default_factory=list)
    total_points: int | None = None
    diagrams: list[DiagramRef] = Field(default_factory=list)
    grade: int | None = Field(default=None, description="7-12")
    level: str | None = Field(default=None, description="MS_A|MS_B|MS_C|MS_ATUDA|U3|U4|U5")
    bagrut_code: str | None = Field(default=None, description="e.g. 35371, 35381, 801")
    domain: str | None = Field(default=None, description="ALG|WORD|FUNC|GEO|ANAGEO|SPACE|TRIG|CALC|SEQ|GROWTH|LP|PROB|STAT|VEC|CPLX")
    topics: list[str] = Field(default_factory=list, description="2-6 specific Hebrew topic keywords")
    difficulty: int | None = Field(default=None, description="1 easy, 2 medium, 3 hard")
    confidence: float = Field(default=0.8, description="0-1: how sure you are that text and boundaries are correct")
    notes: str | None = Field(default=None, description="Problems a reviewer should know about (unreadable parts etc.)")


class Answer(BaseModel):
    question_no: str = Field(description="Question number the answer belongs to")
    short: str | None = Field(default=None, description="Final values only, per sub-question, math in $...$")
    long: str | None = Field(default=None, description="Worked solution as written in the source (explanation "
                                                       "ending with the final values); null if only final values")
    image_id: int | None = Field(default=None, description="Native mode: [IMG N] holding the answer, if it's an image")


class ExtractionResult(BaseModel):
    exam_title: str | None = Field(default=None, description="Document title if visible")
    exam_date: str | None = Field(
        default=None, description="The document's own exam-date line copied verbatim, e.g. "
                                  "'מועד הבחינה: קיץ תשפ\"ג, 2023' or 'בגרות חורף תשפ\"ה'; null if not shown")
    exercises: list[Exercise] = Field(default_factory=list)
    answers: list[Answer] = Field(
        default_factory=list,
        description="Answers that appear in a SEPARATE answers section (not next to their question)")


class SolutionsResult(BaseModel):
    """Response of a solution document (the exam's questions are already stored)."""
    solutions: list[Answer] = Field(default_factory=list, description="One item per question, in order")
