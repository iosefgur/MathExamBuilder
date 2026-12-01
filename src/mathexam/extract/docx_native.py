"""Native Word route: Pandoc (OMML -> LaTeX) + the document's own images, sent to the LLM in chunks."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from mathexam.extract import images as img

PANDOC_TO = ("markdown-raw_html-native_divs-native_spans-fenced_divs-bracketed_spans-header_attributes"
             "-link_attributes-implicit_figures+tex_math_dollars")
_IMG_MD = re.compile(r"!\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_HEB = "א-ת"

CHUNK_CHARS = 10000   # dense collections produce ~2-3x their size in JSON output; keep well under the limit
CHUNK_IMAGES = 30
GARBLE_THRESHOLD = 1.0   # artifacts per 1000 characters above which the page-vision route is used


@dataclass
class DocImage:
    id: int
    path: Path            # PNG (metafiles converted) used for crops
    data: bytes           # resized PNG for the LLM
    size: tuple[int, int]


@dataclass
class Chunk:
    index: int
    text: str
    image_ids: list[int] = field(default_factory=list)


@dataclass
class NativeDoc:
    markdown: str                    # with [IMG N] markers
    images: dict[int, DocImage]
    garble_score: float
    garble_detail: dict
    metafiles: int


def pandoc_markdown(docx: Path, media_dir: Path) -> str:
    r = subprocess.run(["pandoc", str(docx), "-f", "docx", "-t", PANDOC_TO, "--wrap=none",
                        f"--extract-media={media_dir}"], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(f"pandoc failed: {r.stderr[-400:]}")
    return r.stdout


def garble(md: str) -> tuple[float, dict]:
    """Score text-extraction artifacts typical of PDF->Word conversions (per 1000 chars of text)."""
    text = _IMG_MD.sub(" ", md)
    detail = {
        "reversed_parens": len(re.findall(rf"\)[{_HEB}][^()\n]{{0,30}}\(", text)),   # ")ראו סרטוט("
        "broken_fractions": len(re.findall(r"\^\d+\^|~\d+~", text)),                 # ^1^ ~3~
        "lost_markers": len(re.findall(rf"^\s*>?\s*\.\s+[{_HEB}]", text, flags=re.M)),  # ". איזה..."
    }
    chars = max(len(text), 1)
    return round(sum(detail.values()) * 1000 / chars, 2), detail


def load(docx: Path, work_dir: Path) -> NativeDoc:
    media_dir = work_dir / "media"
    md = pandoc_markdown(docx, media_dir)
    score, detail = garble(md)
    refs = list(dict.fromkeys(Path(m) for m in _IMG_MD.findall(md)))
    converted = img.convert_metafiles(refs)
    images: dict[int, DocImage] = {}
    path_to_id: dict[str, int] = {}
    for p in refs:
        usable = converted.get(p, p)
        prepared = img.llm_png(usable) if usable.exists() else None
        if prepared is None:
            continue
        new_id = len(images) + 1
        images[new_id] = DocImage(new_id, usable, *prepared)
        path_to_id[str(p)] = new_id

    def marker(m: re.Match) -> str:
        i = path_to_id.get(m.group(1))
        return f" [IMG {i}] " if i else " "

    md = _IMG_MD.sub(marker, md)
    md = attach_leading_images(md)
    md = re.sub(r"\n{3,}", "\n\n", md).strip()
    return NativeDoc(md, images, score, detail, sum(1 for p in refs if p.suffix.lower() in {".wmf", ".emf"}))


# A line that starts with image markers followed by a question number: "[IMG 9] **17.** שאלון 371 ..."
_LEADING_IMGS = re.compile(r"^(?P<quote>[ \t>]*)(?P<imgs>(?:\[IMG \d+\][ \t]*)+)"
                           r"(?P<rest>\**\s*\d{1,3}\.\**(?:\s|$).*)$", re.M)


def attach_leading_images(md: str) -> str:
    """Move image markers that precede a question number to the end of that line.

    Word anchors a floating picture to a paragraph, and Pandoc writes the picture before the paragraph's
    text. When the paragraph is a question's number line ("17. שאלון 371: מועד ..."), the marker lands at
    the end of the PREVIOUS question's text, and the LLM gave each picture to the question before it
    (statistika_371.docx: question 16 got question 17's chart). The picture belongs to the paragraph
    it's anchored to, i.e. to the question that starts there.
    """
    return _LEADING_IMGS.sub(lambda m: f"{m['quote']}{m['rest'].rstrip()} {m['imgs'].strip()}", md)


def strip_markers(md: str) -> str:
    return re.sub(r"\s*\[IMG \d+\]\s*", " ", md)


def chunks(doc: NativeDoc) -> list[Chunk]:
    """Split at blank lines into chunks of at most CHUNK_CHARS characters and CHUNK_IMAGES images."""
    out: list[Chunk] = []
    buf: list[str] = []
    ids: list[int] = []
    size = 0
    for block in doc.markdown.split("\n\n"):
        block_ids = [int(x) for x in re.findall(r"\[IMG (\d+)\]", block)]
        if buf and (size + len(block) > CHUNK_CHARS or len(ids) + len(block_ids) > CHUNK_IMAGES):
            out.append(Chunk(len(out) + 1, "\n\n".join(buf), ids))
            buf, ids, size = [], [], 0
        buf.append(block)
        ids += block_ids
        size += len(block) + 2
    if buf:
        out.append(Chunk(len(out) + 1, "\n\n".join(buf), ids))
    return out
