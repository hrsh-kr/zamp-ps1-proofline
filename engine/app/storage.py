"""Document bytes and rendered page images on local disk (S3 is a later swap)."""

import hashlib
from pathlib import Path

import pypdfium2 as pdfium

from app.config import get_settings
from app.pdflock import PDFIUM_LOCK


def _root() -> Path:
    root = Path(get_settings().data_dir)
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "pages").mkdir(parents=True, exist_ok=True)
    return root


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def save_document(data: bytes) -> tuple[str, Path]:
    digest = sha256(data)
    path = _root() / "docs" / f"{digest}.pdf"
    if not path.exists():
        path.write_bytes(data)
    return digest, path


def document_path(digest: str) -> Path:
    return _root() / "docs" / f"{digest}.pdf"


def page_count(path: Path) -> int:
    with PDFIUM_LOCK:
        return len(pdfium.PdfDocument(str(path)))


def page_png(digest: str, page: int, dpi: int = 150) -> Path:
    """Render one page (1-based) to PNG on a white background, cached on disk.

    White matters: transparent PNGs made Textract return nothing in the 30 Nov smoke test.
    """
    out = _root() / "pages" / f"{digest}-p{page}-{dpi}.png"
    with PDFIUM_LOCK:  # also serialises the exists-check, so a page is rendered once
        if out.exists():
            return out
        pdf = pdfium.PdfDocument(str(document_path(digest)))
        bitmap = pdf[page - 1].render(scale=dpi / 72, fill_color=(255, 255, 255, 255))
        bitmap.to_pil().convert("RGB").save(out, format="PNG", optimize=True)
    return out
