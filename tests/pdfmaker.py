"""A tiny PDF writer for tests: ruled lines and text in the standard PDF fonts, no packages.

Positions are given the way pdfplumber reports them: points from the top-left corner. Text
is placed by the vertical middle of its glyph box, so a fret number can be centred on a
string line exactly as notation programs print it.
"""

from __future__ import annotations

from pathlib import Path

FONTS = {"Helvetica": "F1", "Times-Roman": "F2", "Times-Bold": "F3", "Courier": "F4"}
# how far the middle of the glyph box (as pdfplumber reports it) sits above the baseline,
# per point of font size (measured)
MIDDLE = {"Helvetica": 0.292, "Times-Roman": 0.282, "Times-Bold": 0.282, "Courier": 0.306}


class Page:
    def __init__(self, width: float = 612.0, height: float = 792.0):
        self.width, self.height = width, height
        self.ops: list[str] = []

    def hline(self, y: float, x0: float, x1: float) -> None:
        self.ops.append(f"{x0:.2f} {self.height - y:.2f} m {x1:.2f} {self.height - y:.2f} l S")

    def vline(self, x: float, top: float, bottom: float) -> None:
        self.ops.append(f"{x:.2f} {self.height - top:.2f} m {x:.2f} {self.height - bottom:.2f} l S")

    def text(self, x: float, mid: float, s: str, font: str = "Helvetica", size: float = 8.0,
             grey: bool = False) -> None:
        base = self.height - mid - MIDDLE[font] * size
        s = s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        self.ops.append(f"BT {'0.667' if grey else '0'} g /{FONTS[font]} {size:g} Tf "
                        f"{x:.2f} {base:.2f} Td ({s}) Tj ET")


def write_pdf(path: Path, pages: list[Page]) -> None:
    objs: list[bytes] = []          # object k is numbered k + 1
    n_fonts = len(FONTS)
    font_ids = {name: 3 + i for i, name in enumerate(FONTS)}
    first_page = 3 + n_fonts
    kids = " ".join(f"{first_page + 2 * i} 0 R" for i in range(len(pages)))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    for name in FONTS:
        objs.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} "
                    f"/Encoding /WinAnsiEncoding >>".encode())
    fonts = " ".join(f"/{FONTS[n]} {font_ids[n]} 0 R" for n in FONTS)
    for i, page in enumerate(pages):
        content = "\n".join(page.ops).encode("latin-1")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page.width:g} {page.height:g}] "
                    f"/Contents {first_page + 2 * i + 1} 0 R /Resources << /Font << {fonts} >> >> >>"
                    .encode())
        objs.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for k, body in enumerate(objs):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % (k + 1) + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    Path(path).write_bytes(bytes(out))
