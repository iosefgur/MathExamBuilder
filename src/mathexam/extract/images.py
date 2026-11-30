"""Image utilities: render pages, convert Word metafiles (WMF/EMF), normalize images for the LLM, crop diagrams."""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

MAX_SIDE = 1600      # longest side sent to the LLM
MIN_SIDE = 24        # smaller images are icons/bullets, so they're dropped
RENDER_DPI = 200


def soffice_convert(src: Path, fmt: str, out_dir: Path, timeout: int = 180) -> Path:
    """Convert one file with LibreOffice (e.g. fmt='pdf' or 'png'). Returns the produced file."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lo_") as tmp:
        tmp_dir = Path(tmp)
        inp = tmp_dir / f"input{src.suffix.lower()}"  # ASCII name; LibreOffice has trouble with non-ASCII names
        shutil.copyfile(src, inp)
        r = subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_dir}/profile", "--headless",
                            "--convert-to", fmt, "--outdir", str(tmp_dir / "out"), str(inp)],
                           capture_output=True, text=True, timeout=timeout)
        produced = next((tmp_dir / "out").glob("input.*"), None) if (tmp_dir / "out").is_dir() else None
        if r.returncode != 0 or produced is None:
            raise RuntimeError(f"LibreOffice {fmt} conversion failed: {(r.stderr or r.stdout)[-300:]}")
        dest = out_dir / f"{src.stem}.{produced.suffix.lstrip('.')}"
        shutil.move(str(produced), dest)
    return dest


def render_pdf_pages(pdf: Path, out_dir: Path, dpi: int = RENDER_DPI) -> list[Path]:
    import pymupdf

    out_dir.mkdir(parents=True, exist_ok=True)
    pages = []
    with pymupdf.open(str(pdf)) as doc:
        for i, page in enumerate(doc, start=1):
            out = out_dir / f"p{i:03d}.png"
            if not out.exists():
                page.get_pixmap(dpi=dpi).save(str(out))
            pages.append(out)
    return pages


def render_pages(path: Path, out_dir: Path) -> list[Path]:
    """PDF -> page PNGs; Word -> PDF (LibreOffice) -> page PNGs; an image is its own single page."""
    ext = path.suffix.lower()
    if ext in {".png", ".jpg", ".jpeg", ".jfif"}:
        return [path]
    if ext in {".docx", ".doc", ".rtf"}:
        path = soffice_convert(path, "pdf", out_dir / "pdf")
    return render_pdf_pages(path, out_dir)


def convert_metafiles(paths: list[Path]) -> dict[Path, Path]:
    """WMF/EMF (often MathType equations) -> PNG. Returns {original: png}; files that fail are left out."""
    out = {}
    for p in paths:
        if p.suffix.lower() in {".wmf", ".emf"}:
            try:
                out[p] = soffice_convert(p, "png", p.parent / "converted")
            except (RuntimeError, subprocess.TimeoutExpired):
                pass
    return out


def llm_png(path: Path) -> tuple[bytes, tuple[int, int]] | None:
    """Image bytes (PNG, resized) for the LLM, plus the original size; None for icons or unreadable files."""
    try:
        with Image.open(path) as im:
            im.load()
            size = im.size
            if min(size) < MIN_SIDE:
                return None
            im = im.convert("RGBA" if im.mode in ("P", "LA", "RGBA") else "RGB")
            if max(size) > MAX_SIDE:
                im.thumbnail((MAX_SIDE, MAX_SIDE))
            buf = io.BytesIO()
            im.save(buf, format="PNG", optimize=True)
            return buf.getvalue(), size
    except OSError:
        return None


def crop(src: Path, bbox: list[int] | None, out: Path, pad: float = 0.012) -> tuple[int, int]:
    """Crop [ymin, xmin, ymax, xmax] (0-1000) with a little padding, or copy the whole image. Saves PNG."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        im.load()
        w, h = im.size
        if bbox:
            ymin, xmin, ymax, xmax = (max(0, min(1000, v)) for v in bbox)
            if ymax <= ymin or xmax <= xmin:
                raise ValueError(f"bad bbox {bbox}")
            box = (max(0, int((xmin / 1000 - pad) * w)), max(0, int((ymin / 1000 - pad) * h)),
                   min(w, int((xmax / 1000 + pad) * w)), min(h, int((ymax / 1000 + pad) * h)))
            im = im.crop(box)
        if im.mode not in ("RGB", "RGBA", "L"):
            im = im.convert("RGBA")
        im.save(out, format="PNG")
        return im.size


def valid_bbox(bbox: list[int] | None) -> bool:
    return (isinstance(bbox, list) and len(bbox) == 4 and all(isinstance(v, int) for v in bbox)
            and 0 <= bbox[0] < bbox[2] <= 1000 and 0 <= bbox[1] < bbox[3] <= 1000)
