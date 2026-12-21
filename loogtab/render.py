"""Render a song JSON as a plain-text tab or as a printable HTML page (and PDF)."""

from __future__ import annotations

import html
import os
import shutil
import subprocess
from pathlib import Path

from .convert import add_fingers
from .theory import parse_chord

FINGER_NAMES = {1: "index", 2: "middle", 3: "ring", 4: "pinky"}


# --------------------------------------------------------------------------------------
# Shared layout
# --------------------------------------------------------------------------------------

def ensure_fingers(song: dict) -> None:
    for item in song["items"]:
        if item["type"] == "tab":
            for ev in item["events"]:
                for nt in ev["notes"]:
                    if nt.get("fret", 0) > 0 and "finger" not in nt:
                        add_fingers(song)
                        return


def layout_tab(item: dict, names: list[str]):
    """Lay out a tab block on the song's strings.

    Returns (prefixes, rows, label_line, lyrics): rows[k] is a list of (text, note|None)
    pieces for row k (top row = highest string)."""
    n = len(names)
    width = max(len(x) for x in names)
    prefixes = [names[n - 1 - k].ljust(width) + item["sep"] for k in range(n)]
    P = len(prefixes[0])
    fill, L = item["fill"], item["length"]
    events = {ev["col"]: ev for ev in item["events"]}
    rows: list[list[tuple[str, dict | None]]] = [[] for _ in range(n)]
    colmap: dict[int, int] = {}
    c = newc = 0
    while c < L:
        ev = events.get(c)
        if ev is None:
            for k in range(n):
                row = fill[min(k, len(fill) - 1)]
                rows[k].append((row[c] if c < len(row) else "-", None))
            colmap[c] = newc
            c += 1
            newc += 1
            continue
        by_string = {nt["string"]: nt for nt in ev["notes"]}
        toks = []
        for k in range(n):
            nt = by_string.get(n - 1 - k)
            tok = "" if nt is None else ("x" if nt.get("muted") else str(nt["fret"]))
            toks.append((tok, nt))
        w = max([ev["width"]] + [len(t) for t, _ in toks])
        for k, (tok, nt) in enumerate(toks):
            if tok:
                rows[k].append((tok, nt))
            if w > len(tok):
                rows[k].append(("-" * (w - len(tok)), None))
        for d in range(ev["width"]):
            colmap[c + d] = newc + d
        c += ev["width"]
        newc += w

    label_line = ""
    for lab in item.get("labels", []):
        col = lab["col"]
        if col >= 0:
            pos = P + colmap.get(col, newc + col - L)
        else:
            pos = max(0, P + col)
        if label_line and pos <= len(label_line):
            pos = len(label_line) + 1
        label_line = label_line.ljust(pos) + lab["text"]

    lyrics = item.get("lyrics")
    if lyrics is not None:
        shift = P - item.get("body_start", P)
        if shift > 0:
            lyrics = " " * shift + lyrics
        elif shift < 0:
            cut = min(-shift, len(lyrics) - len(lyrics.lstrip(" ")))
            lyrics = lyrics[cut:]
    return prefixes, rows, label_line, lyrics


def chord_shapes(song: dict) -> list[dict]:
    """Distinct shapes played for each named chord, in order of first use. A column of
    notes that are not all in the chord (a passing double-stop while the chord is in force)
    is not a shape of that chord, and is not listed."""
    n = len(song["tuning"]["midi"])
    found: dict[tuple, dict] = {}
    for item in song["items"]:
        if item["type"] != "tab":
            continue
        for ev in item["events"]:
            name = ev.get("harmony")
            if not name or len(ev["notes"]) < 2:
                continue
            chord = parse_chord(name)
            if chord and not {nt["pitch"] % 12 for nt in ev["notes"] if "pitch" in nt} <= chord.tones:
                continue
            shape: list = [None] * n
            fingers: list = [None] * n
            for nt in ev["notes"]:
                shape[nt["string"]] = "x" if nt.get("muted") else nt["fret"]
                fingers[nt["string"]] = nt.get("finger")
            key = (name, tuple(shape))
            if key not in found:
                found[key] = {"name": name, "shape": shape, "fingers": fingers, "count": 0}
            found[key]["count"] += 1
    return list(found.values())


def describe(song: dict) -> list[str]:
    t = song["tuning"]
    lines = [f"Tuning: {' '.join(t['names'])} (low string to high)"]
    conv = song.get("conversion")
    if conv:
        mode = {"off": "same notes", "chords": "chords simplified",
                "max": "chords simplified as far as possible"}[conv["simplify"]]
        octs = {0: "", 12: "; melody up an octave", -12: "; melody down an octave",
                24: "; melody up two octaves", -24: "; melody down two octaves"}
        lines.append(f"Converted from {' '.join(conv['from']['names'])} - {mode}"
                     + octs.get(conv["octave_shift"], f"; moved {conv['octave_shift']} semitones")
                     + (f"; transposed {conv['transpose']:+d} semitones" if conv["transpose"] else ""))
        if conv["notes_moved_octave"]:
            lines.append(f"{conv['notes_moved_octave']} note(s) moved by an octave to stay at or "
                         f"below fret {conv['max_fret']}.")
        if conv["notes_dropped"]:
            lines.append(f"{conv['notes_dropped']} note(s) could not be played and were left out.")
    for w in song.get("warnings", []):
        lines.append(w)
    return lines


# --------------------------------------------------------------------------------------
# Plain text
# --------------------------------------------------------------------------------------

def to_text(song: dict) -> str:
    ensure_fingers(song)
    names = song["tuning"]["names"]
    out = [f"[{line}]" for line in describe(song)]
    shapes = chord_shapes(song)
    if shapes:
        out.append("")
        out.append(f"Chord shapes - fret on each string {' '.join(names)} (low to high), "
                   f"finger in brackets (1 index, 2 middle, 3 ring, 4 pinky):")
        for sh in shapes:
            cells = []
            for f, fg in zip(sh["shape"], sh["fingers"]):
                cell = "x" if f is None or f == "x" else str(f)
                if fg:
                    cell += f"[{fg}]"
                cells.append(cell.ljust(6))
            out.append(f"  {sh['name']:<8}{''.join(cells).rstrip()}")
    out.append("")
    for item in song["items"]:
        if item["type"] == "text":
            out.append(item["text"])
            continue
        prefixes, rows, label, lyrics = layout_tab(item, names)
        if label:
            out.append(label)
        for p, row in zip(prefixes, rows):
            out.append((p + "".join(t for t, _ in row)).rstrip())
        if lyrics is not None:
            out.append(lyrics)
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------------------
# HTML
# --------------------------------------------------------------------------------------

CSS = """
@page { size: letter; margin: 0.55in; }
* { box-sizing: border-box; }
body { font-family: "Segoe UI", Arial, sans-serif; color: #111; margin: 0 auto;
       max-width: 8in; padding: 0.3in; }
.prop { white-space: pre-wrap; margin: 0.15em 0; }
.mono, pre { font-family: "Courier New", Courier, monospace; font-weight: bold;
             font-size: 11.5pt; line-height: 1.35; }
.mono { white-space: pre; margin: 0; min-height: 1.35em; }
pre { margin: 0 0 0.9em 0; }
.tab { break-inside: avoid; }
.tab .lab { color: #8a1c1c; }
.tab .lyr { font-weight: normal; }
.n { position: relative; color: #000; }
.n sup { position: absolute; left: 0.62em; top: -0.62em; font-size: 0.62em; color: #1f5fbf;
         font-family: Arial, sans-serif; font-weight: bold; }
.meta { background: #f3f5f8; border-left: 4px solid #1f5fbf; padding: 0.5em 0.8em;
        margin: 0.8em 0; font-size: 10pt; break-inside: avoid; }
.meta p { margin: 0.15em 0; }
.chords { display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 0.5em 0 0.2em; }
.chords figure { margin: 0; text-align: center; break-inside: avoid; }
.legend { font-size: 9pt; color: #333; margin-top: 0.4em; }
.legend b { color: #1f5fbf; }
@media print { body { padding: 0; max-width: none; } }
"""


def chord_svg(name: str, shape: list, fingers: list, names: list[str]) -> str:
    n = len(shape)
    sx, fy, left, top = 20, 22, 26, 38
    fretted = [f for f in shape if isinstance(f, int) and f > 0]
    hi = max(fretted, default=0)
    start = 1 if hi <= 4 else min(fretted)
    rows = max(4, hi - start + 1)
    width = left * 2 + sx * (n - 1)
    height = top + fy * rows + 22
    x = lambda s: left + s * sx
    y = lambda f: top + (f - start + 0.5) * fy
    e = html.escape
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
             f'viewBox="0 0 {width} {height}" font-family="Arial, sans-serif">',
             f'<text x="{width / 2}" y="14" text-anchor="middle" font-size="14" '
             f'font-weight="bold">{e(name)}</text>']
    for s in range(n):
        parts.append(f'<line x1="{x(s)}" y1="{top}" x2="{x(s)}" y2="{top + rows * fy}" '
                     f'stroke="#333" stroke-width="1.2"/>')
    for r in range(rows + 1):
        sw = 4 if r == 0 and start == 1 else 1
        parts.append(f'<line x1="{x(0)}" y1="{top + r * fy}" x2="{x(n - 1)}" y2="{top + r * fy}" '
                     f'stroke="#333" stroke-width="{sw}"/>')
    if start > 1:
        parts.append(f'<text x="{x(0) - 8}" y="{top + 0.5 * fy + 4}" text-anchor="end" '
                     f'font-size="10">{start}fr</text>')
    for s, f in enumerate(shape):
        if f == 0:
            parts.append(f'<circle cx="{x(s)}" cy="{top - 9}" r="4.5" fill="none" '
                         f'stroke="#111" stroke-width="1.3"/>')
        elif f is None or f == "x":
            parts.append(f'<text x="{x(s)}" y="{top - 4}" text-anchor="middle" '
                         f'font-size="13">&#215;</text>')
    # one dot per finger; a finger on several strings at one fret is a barre
    groups: dict[tuple, list[int]] = {}
    for s, f in enumerate(shape):
        if isinstance(f, int) and f > 0:
            groups.setdefault((f, fingers[s] or 0), []).append(s)
    for (f, fg), strings in groups.items():
        cy = y(f)
        label = str(fg) if fg else ""
        if len(strings) > 1:
            x1, x2 = x(min(strings)) - 8, x(max(strings)) + 8
            parts.append(f'<rect x="{x1}" y="{cy - 8}" width="{x2 - x1}" height="16" rx="8" '
                         f'fill="#1f5fbf"/>')
            cx = (x1 + x2) / 2
        else:
            cx = x(strings[0])
            parts.append(f'<circle cx="{cx}" cy="{cy}" r="8" fill="#1f5fbf"/>')
        parts.append(f'<text x="{cx}" y="{cy + 4}" text-anchor="middle" font-size="11" '
                     f'font-weight="bold" fill="#fff">{label}</text>')
    for s, nm in enumerate(names):
        parts.append(f'<text x="{x(s)}" y="{top + rows * fy + 15}" text-anchor="middle" '
                     f'font-size="10" fill="#555">{e(nm)}</text>')
    parts.append("</svg>")
    return "".join(parts)


def tab_html(item: dict, names: list[str]) -> str:
    e = html.escape
    prefixes, rows, label, lyrics = layout_tab(item, names)
    lines = []
    if label:
        lines.append(f'<span class="lab">{e(label)}</span>')
    for p, row in zip(prefixes, rows):
        cells = [e(p)]
        for text, nt in row:
            if nt is not None and nt.get("finger"):
                cells.append(f'<span class="n">{e(text)}<sup>{nt["finger"]}</sup></span>')
            else:
                cells.append(e(text))
        lines.append("".join(cells))
    if lyrics is not None:
        lines.append(f'<span class="lyr">{e(lyrics)}</span>')
    return '<div class="tab"><pre>' + "\n".join(lines) + "</pre></div>"


def to_html(song: dict) -> str:
    ensure_fingers(song)
    e = html.escape
    names = song["tuning"]["names"]
    shapes = chord_shapes(song)

    meta = ['<div class="meta">'] + [f"<p>{e(line)}</p>" for line in describe(song)]
    if shapes:
        meta.append('<div class="chords">')
        for sh in shapes:
            meta.append("<figure>" + chord_svg(sh["name"], sh["shape"], sh["fingers"], names)
                        + "</figure>")
        meta.append("</div>")
    meta.append('<p class="legend">Fingers: <b>1</b> index, <b>2</b> middle, <b>3</b> ring, '
                '<b>4</b> pinky - shown in the dots above and as small blue numbers beside '
                'the frets in the tab. &#9675; open string, &#215; do not play. '
                'A bar across strings is one finger laid flat (barre).</p>')
    meta.append("</div>")
    meta_html = "\n".join(meta)

    # the chord box goes just before the first tab, ahead of any heading lines
    # (like "Intro:") written directly above it
    items = song["items"]
    at = next((i for i, it in enumerate(items) if it["type"] == "tab"), 0)
    while at > 0 and items[at - 1]["type"] == "text" and items[at - 1]["text"].strip() \
            and items[at - 1].get("mono", True):
        at -= 1

    body = []
    title = song.get("title")
    for i, item in enumerate(items):
        if i == at:
            body.append(meta_html)
        if item["type"] == "tab":
            body.append(tab_html(item, names))
            continue
        text = item["text"]
        if item.get("mono", True):
            body.append(f'<div class="mono">{e(text)}</div>')
        else:
            size = item.get("size") or 12
            style = f"font-size:{size / 12:.2f}em" + (";font-weight:bold" if size >= 16 else "")
            body.append(f'<div class="prop" style="{style}">{e(text) or "&nbsp;"}</div>')
    if not items:
        body.append(meta_html)

    return ("<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
            f"<title>{e(title or 'Tab')}</title><style>{CSS}</style></head><body>\n"
            + "\n".join(body) + "\n</body></html>\n")


# --------------------------------------------------------------------------------------
# PDF (printed by a locally installed Edge or Chrome)
# --------------------------------------------------------------------------------------

def find_browser() -> str | None:
    for name in ("msedge", "chrome", "google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(name)
        if p:
            return p
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.environ.get("LOCALAPPDATA")):
        if not base:
            continue
        for rel in (r"Microsoft\Edge\Application\msedge.exe",
                    r"Google\Chrome\Application\chrome.exe"):
            p = Path(base) / rel
            if p.exists():
                return str(p)
    return None


def html_to_pdf(html_path: Path, pdf_path: Path) -> None:
    browser = find_browser()
    if not browser:
        raise RuntimeError("No Edge or Chrome found to print the PDF; open the HTML file "
                           "and print it to PDF instead.")
    subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={pdf_path.resolve()}", html_path.resolve().as_uri()],
                   check=True, capture_output=True, timeout=120)
    if not pdf_path.exists():
        raise RuntimeError(f"The browser did not write {pdf_path}")
