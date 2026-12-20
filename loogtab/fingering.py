"""Hand shapes: how many fingers a shape needs, and which finger goes where.

A shape is a tuple with one entry per string (low -> high):
    None  string not played        "x"  string muted in a strummed chord
    0     open string              n    fretted at fret n
"""

from __future__ import annotations

BARRE_COST = 1.3   # one finger laid across several strings: a bit harder than a single fingertip


def fretted(shape) -> list[tuple[int, int]]:
    return [(s, f) for s, f in enumerate(shape) if isinstance(f, int) and f > 0]


def finger_groups(shape, barre: bool = True) -> list[tuple[int, list[int]]]:
    """Group fretted strings into what one finger holds: (fret, [strings]). Strings at the
    same fret share a finger (a barre) if every string between them is fretted at that
    fret or higher."""
    fr = fretted(shape)
    groups: list[tuple[int, list[int]]] = []
    for fret in sorted({f for _, f in fr}):
        strings = [s for s, f in fr if f == fret]
        run = [strings[0]]
        for s in strings[1:]:
            between = shape[run[-1] + 1:s]
            if barre and all(isinstance(b, int) and b >= fret for b in between):
                run.append(s)
            else:
                groups.append((fret, run))
                run = [s]
        groups.append((fret, run))
    return groups


def finger_count(shape, barre: bool = True) -> float:
    return sum(1.0 if len(g) == 1 else BARRE_COST for _, g in finger_groups(shape, barre))


def hand_pos(shape) -> int | None:
    fr = [f for _, f in fretted(shape)]
    return min(fr) if fr else None


def span(shape) -> int:
    fr = [f for _, f in fretted(shape)]
    return max(fr) - min(fr) if fr else 0


def assign_fingers(shape, hand: int | None, barre: bool = True) -> tuple[dict[int, int], int | None]:
    """Fingers (1 index, 2 middle, 3 ring, 4 pinky) for each fretted string, one finger per
    fret from the hand position. For single notes the hand stays where it is while the note
    fits under it; a chord is always fingered as a fresh shape from its lowest fret."""
    groups = finger_groups(shape, barre)
    if not groups:
        return {}, hand
    lo = min(f for f, _ in groups)
    hi = max(f for f, _ in groups)
    sounding = sum(1 for f in shape if isinstance(f, int))
    if sounding >= 2 or hand is None or not (hand <= lo and hi <= hand + 3):
        hand = lo
    fingers: dict[int, int] = {}
    used: set[int] = set()
    for fret, strings in sorted(groups, key=lambda g: (g[0], g[1][0])):
        want = min(4, max(1, fret - hand + 1))
        f = want
        while f in used and f < 4:
            f += 1
        if f in used:
            free = [k for k in range(1, 5) if k not in used]
            f = free[0] if free else 4
        used.add(f)
        for s in strings:
            fingers[s] = f
    return fingers, hand
