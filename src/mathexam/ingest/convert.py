"""Format conversion with LibreOffice (headless): .doc/.rtf -> .docx."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

NEEDS_DOCX = {".doc", ".rtf"}


def to_docx(src: Path, out_path: Path, timeout: int = 180) -> Path:
    """Convert src to .docx at out_path. Raises RuntimeError on failure."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lo_") as tmp:
        tmp_dir = Path(tmp)
        # An ASCII copy of the input avoids LibreOffice problems with non-ASCII (Hebrew) file names.
        inp = tmp_dir / f"input{src.suffix.lower()}"
        shutil.copyfile(src, inp)
        cmd = [
            "soffice", f"-env:UserInstallation=file://{tmp_dir}/profile", "--headless",
            "--convert-to", "docx:MS Word 2007 XML", "--outdir", str(tmp_dir / "out"), str(inp),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        produced = tmp_dir / "out" / "input.docx"
        if r.returncode != 0 or not produced.is_file():
            raise RuntimeError(f"LibreOffice conversion failed (rc={r.returncode}): {(r.stderr or r.stdout)[-500:]}")
        shutil.move(str(produced), out_path)
    return out_path
