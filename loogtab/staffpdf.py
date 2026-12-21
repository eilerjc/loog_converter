"""Read tab PDFs whose staves are drawn as lines rather than typed as text.

Notation programs (TabView, Power Tab, Guitar Pro and others) print tab as ruled staff lines
with the fret numbers set on them, usually under a staff of standard notation. This reader
finds those staves and rebuilds each one as a plain text tab, chord names above it:

      E           A
    |--0--2--|--0--0--|
    ...

so the rest of loogtab reads it exactly like a typed tab. `python -m loogtab extract` shows
the rebuilt text, which can be saved, hand-fixed and parsed like any text tab.

What it reads, page by page:

* staves: three or more evenly spaced horizontal rules. A tab staff has T A B written at its
  left end (or, if no staff in the file does, any staff that is not the 5 lines of notation).
* systems: staves that sit close together are one system, played at the same time. A system
  can hold several tab staves (rhythm guitar, lead guitar...): `part` picks which one, the
  top one being part 1.
* fret numbers: digits centred on a string line. Grey digits are tied notes still ringing
  from before, so they are not played again and are skipped.
* barlines: vertical rules across the tab staff.
* chord names: regular-weight words above a system that read as chord names (section
  letters in boxes are bold, and are not chords).
* other text between systems (title, section names, tempo) is kept as text lines; page
  headers and footers (outside a full-width rule) are dropped.

Notes about the reading (other parts left out, ...) come back as lines marked "warning",
which parse_song turns into the song's warnings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .theory import CHORD_TOKEN_RE

SYSTEM_GAP = 45.0    # staves closer than this (pt) belong to one system
LABEL_REACH = 60.0   # chord names sit at most this far above their system
TEXT_MARGIN = 15.0   # text this close to a system belongs to it (let ring, H, P, Full)


@dataclass
class Staff:
    ys: list[float]          # line positions, top to bottom
    x0: float
    x1: float
    tab: bool = False

    @property
    def top(self) -> float:
        return self.ys[0]

    @property
    def bottom(self) -> float:
        return self.ys[-1]

    @property
    def gap(self) -> float:
        return (self.ys[-1] - self.ys[0]) / (len(self.ys) - 1)


@dataclass
class System:
    staves: list[Staff]
    labels: list[dict] = field(default_factory=list)

    @property
    def top(self) -> float:
        return self.staves[0].top

    @property
    def bottom(self) -> float:
        return self.staves[-1].bottom

    @property
    def tabs(self) -> list[Staff]:
        return [s for s in self.staves if s.tab]


def horizontal_rules(page) -> list[tuple[float, float, float]]:
    """(y, x0, x1) of long horizontal rules, from line and thin-rectangle drawing."""
    segs = [((ln["top"] + ln["bottom"]) / 2, ln["x0"], ln["x1"]) for ln in page.lines
            if abs(ln["top"] - ln["bottom"]) < 0.5]
    segs += [((r["top"] + r["bottom"]) / 2, r["x0"], r["x1"]) for r in page.rects
             if r["height"] < 1.2]
    segs.sort()
    rules: list[list] = []   # y, x0, x1, total drawn length
    for y, a, b in segs:
        if rules and abs(y - rules[-1][0]) < 0.3:
            r = rules[-1]
            r[1], r[2], r[3] = min(r[1], a), max(r[2], b), r[3] + (b - a)
        else:
            rules.append([y, a, b, b - a])
    # a staff line runs across the page, drawn whole or a measure at a time; the rows of
    # a row of chord diagrams also line up, but have big gaps between them
    return [(y, a, b) for y, a, b, drawn in rules
            if b - a > 0.3 * page.width and drawn > 0.85 * (b - a)]


def find_staves(rules: list[tuple[float, float, float]]) -> tuple[list[Staff], list[float]]:
    """Group rules into staves; also return the y of rules that stand alone (page header
    and footer rules)."""
    groups: list[list[tuple[float, float, float]]] = []
    for rule in rules:
        if groups:
            g = groups[-1]
            step = rule[0] - g[-1][0]
            same_width = abs(rule[1] - g[-1][1]) < 10 and abs(rule[2] - g[-1][2]) < 10
            even = len(g) < 2 or 0.8 < step / (g[-1][0] - g[-2][0]) < 1.25
            if same_width and even and step < 15:
                g.append(rule)
                continue
        groups.append([rule])
    staves = [Staff([r[0] for r in g], min(r[1] for r in g), max(r[2] for r in g))
              for g in groups if len(g) >= 3]
    single = [g[0][0] for g in groups if len(g) == 1]
    return staves, single


def has_tab_letters(staff: Staff, chars: list[dict]) -> bool:
    near = [c for c in chars if abs(c["x0"] - staff.x0) < 30
            and staff.top - staff.gap <= (c["top"] + c["bottom"]) / 2 <= staff.bottom + staff.gap]
    return {"T", "B"} <= {c["text"] for c in near}


def is_grey(color) -> bool:
    if not isinstance(color, (tuple, list)) or not color:
        return False
    if len(color) == 1:
        return 0.25 < color[0] < 0.95
    if len(color) == 3:
        return max(color) - min(color) < 0.05 and 0.25 < color[0] < 0.95
    return False


def staff_notes(staff: Staff, page, chars: list[dict]) -> list[dict]:
    """Fret numbers on a tab staff -> note columns [{"x", "x0", "frets": {line: "12"}}],
    and barlines as {"x", "bar": True}, in order across the staff."""
    tol = 0.38 * staff.gap
    digits = []
    for c in chars:
        if not c["text"].isdigit() or is_grey(c.get("non_stroking_color")):
            continue
        if not staff.x0 < c["x0"] < staff.x1:
            continue
        mid = (c["top"] + c["bottom"]) / 2
        line = min(range(len(staff.ys)), key=lambda i: abs(staff.ys[i] - mid))
        if abs(staff.ys[line] - mid) <= tol:
            digits.append((line, c))
    # digits side by side on one line make one number: 1 0 -> 10
    numbers = []
    for line, c in sorted(digits, key=lambda d: (d[0], d[1]["x0"])):
        last = numbers[-1] if numbers else None
        if last and last["line"] == line and c["x0"] - last["x1"] < 0.5 * c["width"]:
            last["text"] += c["text"]
            last["x1"] = c["x1"]
        else:
            numbers.append({"line": line, "text": c["text"], "x0": c["x0"], "x1": c["x1"]})
    cols: list[dict] = []
    for num in sorted(numbers, key=lambda n: (n["x0"] + n["x1"]) / 2):
        x = (num["x0"] + num["x1"]) / 2
        if cols and x - cols[-1]["x"] < 2.5 and num["line"] not in cols[-1]["frets"]:
            cols[-1]["frets"][num["line"]] = num["text"]
        else:
            cols.append({"x": x, "x0": num["x0"], "frets": {num["line"]: num["text"]}})
    bars = []
    verticals = [(ln["x0"], ln["top"], ln["bottom"]) for ln in page.lines
                 if abs(ln["x0"] - ln["x1"]) < 0.5]
    verticals += [((r["x0"] + r["x1"]) / 2, r["top"], r["bottom"]) for r in page.rects
                  if r["width"] < 1.5]
    for x, top, bottom in sorted(verticals):
        if top <= staff.top + 1 and bottom >= staff.bottom - 1 \
                and staff.x0 + 3 < x < staff.x1 - 3 and not (bars and x - bars[-1]["x"] < 4):
            bars.append({"x": x, "bar": True})
    return sorted(cols + bars, key=lambda t: t["x"])


def attach_chords(tokens: list[dict], labels: list[dict]) -> None:
    """Put each chord name on the note column it starts at: the one under it, or else the
    next one after it."""
    cols = [t for t in tokens if not t.get("bar")]
    for lab in labels:
        under = [c for c in cols if abs(c["x0"] - lab["x0"]) <= 6]
        after = [c for c in cols if c["x0"] > lab["x0"]]
        target = min(under, key=lambda c: abs(c["x0"] - lab["x0"])) if under else \
            (after[0] if after else None)
        if target is not None and "chord" not in target:
            target["chord"] = lab["text"]


def tab_lines(staff: Staff, tokens: list[dict]) -> list[str]:
    """The staff as text: a chord-name line (if any chords) and one row per string."""
    rows = ["|"] * len(staff.ys)
    names = " "
    for t in tokens:
        if t.get("bar"):
            if rows[0].endswith("|"):
                continue
            rows = [r + "--|" for r in rows]
            names += "   "
            continue
        chord = t.get("chord", "")
        slot = max([len(chord)] + [len(f) for f in t["frets"].values()])
        rows = [r + "--" + t["frets"].get(i, "").ljust(slot, "-") for i, r in enumerate(rows)]
        names += "  " + chord.ljust(slot)
    if not rows[0].endswith("|"):
        rows = [r + "--|" for r in rows]
    if rows[0].count("-") < 4:   # no notes at all: still an (empty) tab
        rows = [r + "----|" for r in rows]
    return ([names.rstrip()] if names.strip() else []) + rows


def is_diagram_mark(tok: str) -> bool:
    """Chord-diagram furniture: a name, also printed twice over itself ('BmBm', or with the
    letters interleaved, 'DDmm'), a position ('7fr.'), or x/o marks."""
    half = tok[:len(tok) // 2]
    doubled = (half * 2 == tok and CHORD_TOKEN_RE.match(half)) or \
        (len(tok) % 2 == 0 and tok[::2] == tok[1::2] and CHORD_TOKEN_RE.match(tok[::2]))
    return bool(CHORD_TOKEN_RE.match(tok) or doubled or re.fullmatch(r"\d+fr\.?|[xo]+", tok))


def text_lines(words: list[dict]) -> list[dict]:
    """Words -> lines of text, top to bottom. Lines with no real word (3 letters or more),
    or made only of chord-diagram marks, are left out."""
    rows: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if rows and abs(w["top"] - rows[-1][0]["top"]) < 2.5:
            rows[-1].append(w)
        else:
            rows.append([w])
    out = []
    for row in rows:
        row.sort(key=lambda w: w["x0"])
        text = " ".join(w["text"] for w in row)
        if re.search(r"[A-Za-z]{3}", text) and not all(is_diagram_mark(w["text"]) for w in row):
            out.append({"y": row[0]["top"], "text": text, "size": round(max(w["size"] for w in row), 1),
                        "mono": False})
    return out


def systems_have(k: int) -> str:
    return "1 system has" if k == 1 else f"{k} systems have"


def read_staff_pdf(path: Path, part: int = 1) -> list[dict] | None:
    """Lines for parse_song, or None if the PDF has no drawn tab staves."""
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        pages = []
        for page in pdf.pages:
            staves, single = find_staves(horizontal_rules(page))
            pages.append((page, staves, single, list(page.chars)))
        all_staves = [(s, chars) for _, staves, _, chars in pages for s in staves]
        lettered = any(has_tab_letters(s, chars) for s, chars in all_staves)
        for s, chars in all_staves:
            s.tab = has_tab_letters(s, chars) if lettered else len(s.ys) != 5
        if not any(s.tab for s, _ in all_staves):
            return None

        out: list[dict] = []
        multi = missing = most = 0
        for pno, (page, staves, single, chars) in enumerate(pages):
            if pno:
                out.append({"text": "", "size": None, "mono": False})
            systems: list[System] = []
            for s in sorted(staves, key=lambda s: s.top):
                if systems and s.top - systems[-1].bottom < SYSTEM_GAP:
                    systems[-1].staves.append(s)
                else:
                    systems.append(System([s]))
            systems = [sy for sy in systems if sy.tabs]
            head = max([y for y in single if not systems or y < systems[0].top], default=-1)
            foot = min([y for y in single if not systems or y > systems[-1].bottom],
                       default=page.height + 1)
            words = [w for w in page.extract_words(extra_attrs=["fontname", "size"])
                     if head < w["top"] and w["bottom"] < foot]
            used: set[int] = set()
            for sy in systems:
                for k, w in enumerate(words):
                    if CHORD_TOKEN_RE.match(w["text"]) and "bold" not in w["fontname"].lower() \
                            and sy.top - LABEL_REACH <= w["top"] and w["bottom"] <= sy.top:
                        sy.labels.append(w)
                        used.add(k)
            loose = [w for k, w in enumerate(words) if k not in used and not any(
                sy.top - TEXT_MARGIN < w["bottom"] and w["top"] < sy.bottom + TEXT_MARGIN
                for sy in systems)]

            blocks = [(t["y"], [t]) for t in text_lines(loose)]
            for sy in systems:
                most = max(most, len(sy.tabs))
                if len(sy.tabs) > 1:
                    multi += 1
                if part > len(sy.tabs):
                    missing += 1
                    continue
                staff = sy.tabs[part - 1]
                tokens = staff_notes(staff, page, chars)
                attach_chords(tokens, sorted(sy.labels, key=lambda w: w["x0"]))
                lines = [{"text": t, "size": None, "mono": True} for t in tab_lines(staff, tokens)]
                lines.append({"text": "", "size": None, "mono": False})
                blocks.append((sy.top - TEXT_MARGIN, lines))   # after the text above it
            for _, lines in sorted(blocks, key=lambda b: b[0]):
                for ln in lines:
                    out.append({k: v for k, v in ln.items() if k != "y"})

    if part > most:
        raise ValueError(f"No system in {Path(path).name} has a tab staff number {part}; "
                         f"the most in one system is {most}.")
    if multi:
        out.append({"text": f"{systems_have(multi)} more than one tab staff (other guitar "
                            f"parts); read part {part} (1 = top). Use --part to read another.",
                    "warning": True})
    if missing:
        out.append({"text": f"{systems_have(missing)} no part {part}; left out.", "warning": True})
    cleaned: list[dict] = []
    for line in out:
        if not line["text"] and (not cleaned or not cleaned[-1]["text"]):
            continue
        cleaned.append(line)
    return cleaned
