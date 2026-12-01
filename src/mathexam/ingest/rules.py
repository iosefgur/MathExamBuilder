"""Skip rules applied before any hashing, downloading or extraction."""

from __future__ import annotations

import re

from mathexam.ingest.models import DiscoveredFile

SUPPORTED_EXT = {".docx", ".doc", ".rtf", ".pdf", ".png", ".jpg", ".jpeg", ".jfif"}
WORD_EXT = {".docx", ".doc", ".rtf"}
SYSTEM_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}
EXCLUDED_FOLDERS = {"nushaot",            # formula sheets, not exercises
                    "old_library"}        # retired sources: kept only for analysis, never converted
RUSSIAN = re.compile(r"רוסית|[Ѐ-ӿ]")


def skip_reason(df: DiscoveredFile) -> str | None:
    """Return a skip reason ('system', 'excluded', 'language', 'unsupported', 'twin'), or None to keep."""
    name_l = df.name.lower()
    if name_l.startswith("~$") or name_l in SYSTEM_NAMES:
        return "system"
    if any(f.lower() in EXCLUDED_FOLDERS for f in df.folders):
        return "excluded"
    if RUSSIAN.search(df.rel_path):
        return "language"
    if df.ext not in SUPPORTED_EXT:
        return "unsupported"
    if df.ext == ".pdf" and df.stem.lower() in df.sibling_word_stems:
        return "twin"  # a Word file with the same name sits in the same folder, so use that instead
    return None


def word_stems(names: list[str]) -> frozenset[str]:
    """Lower-case stems of the Word documents among a folder's file names."""
    out = set()
    for n in names:
        dot = n.rfind(".")
        if dot > 0 and n[dot:].lower() in WORD_EXT:
            out.add(n[:dot].lower())
    return frozenset(out)
