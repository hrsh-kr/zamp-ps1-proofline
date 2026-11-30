"""The PDF's own text layer: exact words with coordinates, free and exact for digital PDFs.

Hidden-text detection compares each word with what is actually drawn on the page, not with
its colour alone: white text on a dark header band is visible and fine; white text on white
paper is not. A word counts as hidden when the rendered pixels under it are flat (nothing
visible was drawn), when it is microscopic (< 2 pt), or when it sits off the page. Hidden
words are excluded from grounding and reported, because hidden text is how instructions get
smuggled to automated readers.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pdfplumber
import pypdfium2 as pdfium

from app.pdflock import PDFIUM_LOCK

RENDER_SCALE = 2.0  # 144 dpi: enough to see 6 pt glyph strokes
FLAT_RANGE = 24  # luminance range (0-255) below which a region shows nothing
MIN_SIZE_PT = 2.0
MAX_PAGES = 8  # hard ceiling on rendering, whatever the caller asks


@dataclass(frozen=True)
class Word:
    text: str
    page: int  # 1-based
    x0: float  # all coordinates normalised to 0..1 of the page
    top: float
    x1: float
    bottom: float


@dataclass(frozen=True)
class TextLayer:
    words: list[Word]  # visible words only: the grounding source
    pages: int
    hidden: list[str] = field(default_factory=list)  # phrases of hidden text, in reading order

    @property
    def has_text(self) -> bool:
        # A real text layer has a meaningful number of words; scans have none or a stray few.
        return len(self.words) >= 15

    def full_text(self) -> str:
        return " ".join(w.text for w in self.words)


def _is_hidden(wd: dict[str, Any], img: Any, w: float, h: float) -> bool:
    if float(wd.get("size", 10)) < MIN_SIZE_PT:
        return True
    x0, top, x1, bottom = (float(wd[k]) for k in ("x0", "top", "x1", "bottom"))
    if x1 <= 0 or top >= h or x0 >= w or bottom <= 0:
        return True  # off the page
    box = (
        max(0, int(x0 * RENDER_SCALE)),
        max(0, int(top * RENDER_SCALE)),
        min(img.width, int(x1 * RENDER_SCALE) + 1),
        min(img.height, int(bottom * RENDER_SCALE) + 1),
    )
    if box[2] <= box[0] or box[3] <= box[1]:
        return True
    lo, hi = img.crop(box).getextrema()
    return bool(hi - lo < FLAT_RANGE)


def read_text_layer(path: Path) -> TextLayer:
    words: list[Word] = []
    hidden: list[str] = []
    phrase: list[str] = []
    with PDFIUM_LOCK:
        rendered = pdfium.PdfDocument(str(path))
        images = [
            rendered[i]
            .render(scale=RENDER_SCALE, fill_color=(255, 255, 255, 255))
            .to_pil()
            .convert("L")
            for i in range(len(rendered))
        ]
    with pdfplumber.open(path) as pdf:
        for i, page in enumerate(pdf.pages[: len(images)], 1):
            w, h = float(page.width), float(page.height)
            img = images[i - 1]
            for wd in page.extract_words(use_text_flow=True, extra_attrs=["size"]):
                if _is_hidden(wd, img, w, h):
                    phrase.append(str(wd["text"]))
                    continue
                if phrase:
                    hidden.append(" ".join(phrase))
                    phrase = []
                words.append(
                    Word(
                        text=str(wd["text"]),
                        page=i,
                        x0=float(wd["x0"]) / w,
                        top=float(wd["top"]) / h,
                        x1=float(wd["x1"]) / w,
                        bottom=float(wd["bottom"]) / h,
                    )
                )
        if phrase:
            hidden.append(" ".join(phrase))
        return TextLayer(words=words, pages=len(pdf.pages), hidden=hidden)
