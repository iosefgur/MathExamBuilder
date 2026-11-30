from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath


@dataclass
class DiscoveredFile:
    """One file found in a source, before it's registered."""

    source_kind: str                  # 'local' | 'nas' | 'gdrive'
    source_uri: str                   # address the user recognizes: Windows/UNC path or Drive link
    rel_path: str                     # POSIX path relative to the scanned root (folder hints come from here)
    name: str
    ext: str                          # lower-case, with the dot; '.docx' for Google Docs (exported)
    size: int | None = None
    mtime: datetime | None = None
    local_path: Path | None = None    # readable path inside the container (local/NAS); None for Drive
    external_id: str | None = None    # Drive file id
    external_version: str | None = None
    drive_md5: str | None = None
    mime: str | None = None
    sibling_word_stems: frozenset[str] = field(default_factory=frozenset)

    @property
    def stem(self) -> str:
        return PurePosixPath(self.name).stem

    @property
    def folders(self) -> tuple[str, ...]:
        return PurePosixPath(self.rel_path).parts[:-1]
