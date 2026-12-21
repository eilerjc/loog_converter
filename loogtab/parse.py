"""Turn the lines of a tab into the song JSON.

Song JSON (format "loogtab", version 1):

{
  "format": "loogtab", "version": 1,
  "title": "Friends In Low Places",
  "source": "Friends-In-Low-Places.pdf",
  "tuning": {"names": ["G", "D", "G"], "midi": [43, 50, 55]},      # low string -> high
  "items": [
    {"type": "text", "text": "Intro plucked:", "mono": true, "size": 12},
    {"type": "tab",
     "body_start": 2,          # column where the tab body starts in the source line
     "sep": " ",               # what sat between the string name and the body
     "length": 60,             # body length in columns
     "fill": ["----|---", ...],# body of each row (top row first), digits blanked to '-'
     "labels": [{"col": 2, "text": "G"}, {"col": -2, "text": "Verse:"}],
     "lyrics": " Blame it all on my roots ...",   # line under the tab, or null
     "events": [
       {"col": 2, "width": 1,                     # column inside the body
        "chord": "G",                             # chord name written above this column
        "harmony": "G",                           # chord in force here (carried forward)
        "notes": [{"string": 0, "fret": 4, "pitch": 47}, ...]}   # string 0 = lowest
       ]}
  ]
}

A converted song adds "conversion": {...} and, on each note, "finger" (1 index .. 4 pinky).
A string that is deliberately not sounded in a chord is {"string": s, "muted": true}.
"""

from __future__ import annotations

import re

from .theory import CHORD_TOKEN_RE, parse_tuning, tuning_from_names

DASHES = "—–‒―─━_="
TAB_LINE_RE = re.compile(r"^(\s*)([A-Ga-g][#b]?)?([\s|:]*)(.*?)\s*$")
TAB_BODY_OK = re.compile(r"^[-0-9|xXhpbrsvt/\\~()<>^.*: ]*$")


def normalize_dashes(s: str) -> str:
    return s.translate({ord(ch): "-" for ch in DASHES})


def parse_tab_line(line: str) -> dict | None:
    norm = normalize_dashes(line)
    m = TAB_LINE_RE.match(norm)
    body = m.group(4)
    if body.count("-") < 3 or not TAB_BODY_OK.match(body):
        return None
    if body.count("-") < 0.3 * len(body.replace(" ", "")):
        return None
    if m.group(2) is None and not body.startswith(("-", "|")):
        return None
    return {"name": m.group(2), "sep": m.group(3), "body_start": m.start(4), "text": norm.rstrip()}


def split_tokens(line: str) -> list[tuple[int, str]]:
    return [(m.start(), m.group(0)) for m in re.finditer(r"\S+", line)]


def is_label_line(line: str) -> bool:
    """A line of chord names, optionally led by a section name ending in ':'."""
    toks = [t for _, t in split_tokens(line)]
    if not any(CHORD_TOKEN_RE.match(t) for t in toks):
        return False
    lead = 0
    while lead < len(toks) and not CHORD_TOKEN_RE.match(toks[lead]):
        lead += 1
    if lead and not toks[lead - 1].endswith(":"):
        return False
    return all(CHORD_TOKEN_RE.match(t) for t in toks[lead:])


def find_events(rows: list[dict], B: int) -> list[dict]:
    runs = []
    for li, row in enumerate(rows):
        for m in re.finditer(r"\d+", row["text"]):
            if m.start() >= row["body_start"]:
                runs.append((m.start() - B, m.end() - B, li, int(m.group(0))))
    runs.sort()
    events: list[dict] = []
    end = -1
    for start, stop, li, fret in runs:
        if events and start < end and li not in events[-1]["_rows"]:
            ev = events[-1]
            ev["_rows"][li] = fret
            end = max(end, stop)
            ev["width"] = end - ev["col"]
        else:
            events.append({"col": start, "width": stop - start, "_rows": {li: fret}})
            end = stop
    return events


def attach_labels(events: list[dict], labels: list[dict]) -> None:
    for lab in labels:
        if not CHORD_TOKEN_RE.match(lab["text"]) or not events:
            continue
        col = lab["col"]
        best, best_d = None, None
        for ev in events:
            if ev["col"] <= col < ev["col"] + ev["width"]:
                d = 0.0
            else:
                d = min(abs(ev["col"] - col), abs(ev["col"] + ev["width"] - 1 - col))
                if ev["col"] < col:
                    d += 0.5  # prefer the note at or after the label
            if best_d is None or d < best_d:
                best, best_d = ev, d
        if best_d is not None and best_d <= 2.5:
            best["chord"] = lab["text"]
        else:
            later = [ev for ev in events if ev["col"] > col]
            if later:
                later[0]["chord"] = lab["text"]


def guess_title(lines: list[dict]) -> str | None:
    sized = [ln for ln in lines if ln["text"].strip() and ln.get("size")]
    if sized:
        return max(sized, key=lambda ln: ln["size"])["text"].strip()
    for ln in lines:
        if ln["text"].strip():
            return ln["text"].strip()
    return None


def parse_song(lines: list[dict], tuning_spec: str | None = None, title: str | None = None,
               source: str | None = None) -> dict:
    # notes from the reader (e.g. guitar parts it left out) become the song's warnings
    warnings = [ln["text"] for ln in lines if ln.get("warning")]
    lines = [ln for ln in lines if not ln.get("warning")]
    texts = [ln["text"] for ln in lines]
    tab_rows = [parse_tab_line(t) for t in texts]

    # group consecutive tab lines into blocks
    blocks = []
    i = 0
    while i < len(texts):
        if tab_rows[i] is None:
            i += 1
            continue
        j = i
        while j < len(texts) and tab_rows[j] is not None:
            j += 1
        if j - i >= 2:
            blocks.append((i, j))
        i = j

    # the tuning: given, or read from the string names written on the tab
    if tuning_spec:
        tuning = parse_tuning(tuning_spec)
    else:
        tuning = None
        for a, b in blocks:
            names = [tab_rows[k]["name"] for k in range(a, b)]
            if all(names):
                tuning = tuning_from_names(list(reversed(names)))
                break
        if tuning is None and blocks and all(b - a == 6 for a, b in blocks):
            tuning = parse_tuning("standard")
            warnings.append("The tab does not name its strings; read as standard guitar "
                            "tuning E A D G B E. Give --tuning if it is tuned otherwise.")
        if tuning is None:
            raise ValueError("The tab does not name its strings; give the tuning with --tuning.")
    n = len(tuning["midi"])

    items: list[dict] = []
    consumed: set[int] = set()
    block_at = {a: (a, b) for a, b in blocks}
    label_lines = {a - 1 for a, _ in blocks if a > 0 and is_label_line(texts[a - 1])}
    active = None
    skipped = []
    idx = 0
    while idx < len(texts):
        if idx in label_lines and idx + 1 in block_at:
            idx += 1  # emitted with its block
            continue
        if idx in block_at:
            a, b = block_at[idx]
            rows = [tab_rows[k] for k in range(a, b)]
            if len(rows) != n:
                skipped.append(a + 1)
                for k in range(a, b):
                    items.append({"type": "text", "text": texts[k], "mono": True,
                                  "size": lines[k].get("size")})
                idx = b
                continue
            B = max(r["body_start"] for r in rows)
            L = max(len(r["text"]) for r in rows) - B
            fill = [re.sub(r"\d", "-", r["text"].ljust(B + L)[B:]) for r in rows]
            events = find_events(rows, B)
            labels = []
            if a - 1 in label_lines:
                labels = [{"col": c - B, "text": t} for c, t in split_tokens(texts[a - 1])]
                attach_labels(events, labels)
            lyrics = None
            if b < len(texts) and texts[b].strip() and b not in block_at \
                    and b not in label_lines and not is_label_line(texts[b]):
                lyrics = texts[b].rstrip()
                consumed.add(b)
            for ev in events:
                if ev.get("chord"):
                    active = ev["chord"]
                ev["harmony"] = active
                ev["notes"] = [
                    {"string": n - 1 - li, "fret": f, "pitch": tuning["midi"][n - 1 - li] + f}
                    for li, f in sorted(ev.pop("_rows").items(), key=lambda kv: -kv[0])]
            items.append({"type": "tab", "body_start": B, "sep": rows[0]["sep"] or " ",
                          "length": L, "fill": fill, "labels": labels, "lyrics": lyrics,
                          "events": events})
            idx = b + (1 if b in consumed else 0)
            continue
        ln = lines[idx]
        items.append({"type": "text", "text": ln["text"], "mono": ln.get("mono", True),
                      "size": ln.get("size")})
        idx += 1

    song = {"format": "loogtab", "version": 1,
            "title": title or guess_title(lines),
            "source": source,
            "tuning": tuning,
            "items": items}
    if skipped:
        warnings.append(f"Tab at line(s) {', '.join(map(str, skipped))} does not have "
                        f"{n} strings; kept as plain text.")
    if warnings:
        song["warnings"] = warnings
    return song
