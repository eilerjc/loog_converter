"""Read a tab source (PDF or text) into lines: {"text": str, "size": float|None, "mono": bool}."""

from __future__ import annotations

import logging
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

logging.getLogger("pdfminer").setLevel(logging.ERROR)  # noisy font warnings


READERS = ("auto", "text", "staff")


def read_source(path: Path, reader: str = "auto", part: int = 1) -> list[dict]:
    """reader: "text" for tabs typed as text (in a text file, or a PDF of one), "staff" for
    PDFs with drawn tab staves (see staffpdf.py), "auto" to tell from the file. part: which
    tab staff of a system to read, for "staff" PDFs with several guitar parts (1 = top)."""
    if reader not in READERS:
        raise ValueError(f"Unknown reader {reader!r}; use one of {', '.join(READERS)}.")
    if part < 1:
        raise ValueError("--part counts from 1 (the top tab staff of each system).")
    if path.suffix.lower() == ".pdf":
        if reader in ("auto", "staff"):
            from .staffpdf import read_staff_pdf
            lines = read_staff_pdf(path, part)
            if lines is not None:
                return lines
            if reader == "staff":
                raise ValueError(f"{path} has no drawn tab staves; try --reader text.")
        return read_pdf(path)
    if reader == "staff":
        raise ValueError("--reader staff reads PDFs only.")
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return [{"text": line.rstrip(), "size": None, "mono": True} for line in text.splitlines()]


def read_pdf(path: Path) -> list[dict]:
    """Rebuild a PDF's text line by line. Text in a monospace font is put on a character
    grid, so tab columns line up exactly as they do on the page."""
    try:
        import pdfplumber
    except ImportError:
        sys.exit("Reading PDFs needs pdfplumber:  pip install pdfplumber")

    with pdfplumber.open(path) as pdf:
        pages = [list(p.chars) for p in pdf.pages]

    def font(c: dict) -> tuple:
        return c["fontname"], round(c["size"], 1)

    # a font is monospace when all of its glyphs have the same advance width
    widths, glyphs = defaultdict(set), defaultdict(set)
    for chars in pages:
        for c in chars:
            widths[font(c)].add(round(c["width"], 2))
            glyphs[font(c)].add(c["text"])
    mono_fonts = {k for k, w in widths.items()
                  if (len(w) == 1 and len(glyphs[k]) >= 5)
                  or any(s in k[0].lower() for s in ("courier", "mono", "consol"))}
    mono_chars = [c for chars in pages for c in chars if font(c) in mono_fonts]
    if mono_chars:
        cell = Counter(round(c["width"], 2) for c in mono_chars).most_common(1)[0][0]
        x0 = min(c["x0"] for c in mono_chars)
    else:
        cell, x0 = 6.0, 0.0

    out: list[dict] = []
    for pno, chars in enumerate(pages):
        if pno:
            out.append({"text": "", "size": None, "mono": False})
        # rows: glyphs whose vertical middles are close (symbols in another font can sit
        # a little higher or lower than the text beside them)
        rows: list[list[dict]] = []
        mid = lambda c: (c["top"] + c["bottom"]) / 2
        for c in sorted((c for c in chars if c["text"].strip()), key=mid):
            if rows and mid(c) - mid(rows[-1][0]) <= 0.4 * min(c["size"], rows[-1][0]["size"]):
                rows[-1].append(c)
            else:
                rows.append([c])
        prev_bottom = None
        for row in rows:
            row.sort(key=lambda c: c["x0"])
            top = min(c["top"] for c in row)
            size = Counter(round(c["size"], 1) for c in row).most_common(1)[0][0]
            if prev_bottom is not None and top - prev_bottom > 0.9 * size:
                out.append({"text": "", "size": None, "mono": False})  # a blank line
            prev_bottom = max(c["bottom"] for c in row)
            mono_in_row = [c for c in row if font(c) in mono_fonts]
            if mono_in_row:
                # this row's own character pitch and grid phase (boxed or centred text may
                # use a smaller size, or sit half a cell off the main grid)
                rc = Counter(round(c["width"], 2) for c in mono_in_row).most_common(1)[0][0]
                fr = sorted(((c["x0"] - x0) / rc) % 1 for c in mono_in_row)[len(mono_in_row) // 2]
                grid: dict[int, str] = {}
                for c in row:
                    col = max(0, round((c["x0"] - x0) / rc - fr))
                    while col in grid:  # never let one glyph overwrite another
                        col += 1
                    grid[col] = c["text"]
                text = "".join(grid.get(i, " ") for i in range(max(grid) + 1))
                out.append({"text": text.rstrip(), "size": size, "mono": True})
            else:
                text, prev = "", None
                for c in row:  # spaces come from the gaps; space glyphs are unreliable
                    if prev is not None and c["x0"] - prev["x1"] > 0.2 * c["size"]:
                        text += " "
                    text += c["text"]
                    prev = c
                out.append({"text": text.strip(), "size": size, "mono": False})

    cleaned: list[dict] = []
    for line in out:
        if not line["text"] and cleaned and not cleaned[-1]["text"]:
            continue
        cleaned.append(line)
    return cleaned
