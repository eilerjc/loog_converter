"""Notes, tunings and chords."""

from __future__ import annotations

import re
from dataclasses import dataclass

NOTE_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
ACC = {"#": 1, "b": -1, "": 0}
SHARP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]

# Tunings are listed from the lowest (thickest) string to the highest.
PRESETS = {
    "gdg": "G2 D3 G3",          # 3-string cigar box guitar, open G
    "dad": "D3 A3 D4",          # 3-string cigar box guitar, open D
    "dgd": "D3 G3 D4",
    "gdgb": "G2 D3 G3 B3",      # 4-string open G
    "gbe": "G3 B3 E4",          # 3-string Loog (the top three guitar strings)
    "loog": "G3 B3 E4",
    "dgbe": "D3 G3 B3 E4",      # 4-string (the top four guitar strings)
    "eadgbe": "E2 A2 D3 G3 B3 E4",
    "standard": "E2 A2 D3 G3 B3 E4",
    "guitar": "E2 A2 D3 G3 B3 E4",
    "gcea": "G4 C4 E4 A4",      # ukulele, re-entrant
    "ukulele": "G4 C4 E4 A4",
}

NOTE_TOKEN_RE = re.compile(r"([A-G])([#b]?)(-?\d+)?")
# spaces, commas, or a dash before a note name ("A-E-A"); a dash before a digit is an octave
TUNING_SEP_RE = re.compile(r"[\s,]+|-(?=[A-Ga-g])")


def note_name(pc: int, flats: bool = False) -> str:
    return (FLAT_NAMES if flats else SHARP_NAMES)[pc % 12]


def midi_name(midi: int) -> str:
    return f"{note_name(midi)}{midi // 12 - 1}"


def parse_tuning(spec: str) -> dict:
    """'GDG', 'G2 D3 G3', 'G,D,G', 'g-d-g' or a preset name -> {"names": [...], "midi": [...]},
    both ordered low string -> high string.

    Separated names may be any case ('a e a'). Run together, lowercase is read only when it
    has no 'b' ('aea'), since in 'ebe' the b could be a flat or the note B."""
    key = re.sub(r"[\s,\-]", "", spec).lower()
    if key in PRESETS:
        spec = PRESETS[key]
    parts = [p for p in TUNING_SEP_RE.split(spec.strip()) if p]
    if len(parts) == 1 and parts[0].islower() and "b" not in parts[0]:
        parts = [parts[0].upper()]
    compact = "".join(p[:1].upper() + p[1:] for p in parts)
    tokens = list(NOTE_TOKEN_RE.finditer(compact))
    if not tokens or "".join(t.group(0) for t in tokens) != compact:
        hint = (" Separate lowercase names with spaces, such as 'e b e'."
                if any(c.islower() and c != "b" for c in spec) else "")
        raise ValueError(
            f"Cannot read tuning {spec!r}. Give note names from low string to high, such as "
            f"'GDG' or 'G2 D3 G3', or a preset: {', '.join(sorted(PRESETS))}.{hint}")
    have_oct = [t.group(3) is not None for t in tokens]
    if any(have_oct) and not all(have_oct):
        raise ValueError(f"Tuning {spec!r}: give an octave for every string or for none.")
    names, midis = [], []
    for i, t in enumerate(tokens):
        pc = (NOTE_PC[t.group(1)] + ACC[t.group(2)]) % 12
        names.append(t.group(1) + t.group(2))
        if t.group(3) is not None:
            midis.append(12 * (int(t.group(3)) + 1) + pc)
        elif i == 0:
            midis.append(48 + pc if pc >= 4 else 60 + pc)  # E3..D#4
        else:  # the next pitch above the previous string
            m = midis[-1] + 1
            while m % 12 != pc:
                m += 1
            midis.append(m)
    return {"names": names, "midi": midis}


def tuning_from_names(names_low_to_high: list[str]) -> dict:
    names = [n[:1].upper() + n[1:] for n in names_low_to_high]
    return parse_tuning(" ".join(names))


# quality -> (intervals, essential intervals, essential intervals for --simplify max)
QUALITIES = {
    "": ([0, 4, 7], [0, 4], [0, 4]),
    "m": ([0, 3, 7], [0, 3], [0, 3]),
    "5": ([0, 7], [0, 7], [0, 7]),
    "7": ([0, 4, 7, 10], [0, 4, 10], [0, 4]),
    "maj7": ([0, 4, 7, 11], [0, 4, 11], [0, 4]),
    "m7": ([0, 3, 7, 10], [0, 3, 10], [0, 3]),
    "mmaj7": ([0, 3, 7, 11], [0, 3, 11], [0, 3]),
    "6": ([0, 4, 7, 9], [0, 4, 9], [0, 4]),
    "m6": ([0, 3, 7, 9], [0, 3, 9], [0, 3]),
    "9": ([0, 4, 7, 10, 2], [0, 4, 10], [0, 4]),
    "maj9": ([0, 4, 7, 11, 2], [0, 4, 11], [0, 4]),
    "m9": ([0, 3, 7, 10, 2], [0, 3, 10], [0, 3]),
    "add9": ([0, 4, 7, 2], [0, 4, 2], [0, 4]),
    "madd9": ([0, 3, 7, 2], [0, 3, 2], [0, 3]),
    "sus2": ([0, 2, 7], [0, 2], [0, 2]),
    "sus4": ([0, 5, 7], [0, 5], [0, 5]),
    "7sus4": ([0, 5, 7, 10], [0, 5, 10], [0, 5]),
    "dim": ([0, 3, 6], [0, 3, 6], [0, 3, 6]),
    "dim7": ([0, 3, 6, 9], [], []),  # symmetric: any three of its four notes will do
    "m7b5": ([0, 3, 6, 10], [0, 3, 6], [0, 3, 6]),
    "aug": ([0, 4, 8], [0, 4, 8], [0, 4, 8]),
}
QUALITY_ALIASES = {
    "maj": "", "M": "", "min": "m", "-": "m", "mi": "m",
    "M7": "maj7", "Maj7": "maj7", "Δ": "maj7", "Δ7": "maj7", "min7": "m7", "-7": "m7",
    "mM7": "mmaj7", "m(maj7)": "mmaj7", "min6": "m6", "min9": "m9", "M9": "maj9",
    "o": "dim", "°": "dim", "o7": "dim7", "°7": "dim7", "ø": "m7b5", "ø7": "m7b5",
    "m7(b5)": "m7b5", "+": "aug", "sus": "sus4", "7sus": "7sus4", "2": "sus2",
    "add2": "add9", "(add9)": "add9", "dom7": "7",
}

CHORD_TOKEN_RE = re.compile(
    r"^[A-G][#b]?(?:maj|min|mi|m|M|dim|aug|sus|add|dom|°|ø|o|Δ|\+|-|\d|\(|\)|b5|#5|b9|#9|#11|b13)*"
    r"(?:/[A-G][#b]?)?$")


@dataclass(frozen=True)
class Chord:
    name: str | None
    root: int
    tones: frozenset
    essential: frozenset
    min_distinct: int = 0


def parse_chord(name: str, level: str = "chords") -> Chord | None:
    """Chord name -> Chord, or None if the name is not understood."""
    m = re.match(r"^([A-G])([#b]?)([^/]*)(?:/([A-G])([#b]?))?$", name or "")
    if not m:
        return None
    root = (NOTE_PC[m.group(1)] + ACC[m.group(2)]) % 12
    qual = QUALITY_ALIASES.get(m.group(3), m.group(3))
    if qual not in QUALITIES:
        return None
    ivs, ess, ess_max = QUALITIES[qual]
    tones = {(root + i) % 12 for i in ivs}
    essential = {(root + i) % 12 for i in (ess_max if level == "max" else ess)}
    if m.group(4):  # slash chord: the bass note is allowed but optional
        tones.add((NOTE_PC[m.group(4)] + ACC[m.group(5)]) % 12)
    return Chord(name, root, frozenset(tones), frozenset(essential), 3 if qual == "dim7" else 0)


def transpose_chord_name(name: str, semis: int) -> str:
    if not name or semis % 12 == 0:
        return name

    def fix(m: re.Match) -> str:
        pc = NOTE_PC[m.group(1)] + ACC[m.group(2)] + semis
        return note_name(pc, flats=m.group(2) == "b")

    return re.sub(r"(?:(?<=^)|(?<=/))([A-G])([#b]?)", fix, name)
