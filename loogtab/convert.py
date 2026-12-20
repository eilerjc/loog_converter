"""Convert a song JSON to another tuning.

Every note column ("event") gets a list of candidate shapes on the new strings, each with a
difficulty cost; a Viterbi pass then picks one shape per event so that the total of shape
costs plus hand movement between events is as small as possible.

* exact mode (simplify="off"): the same pitches are played. The whole song may move by
  octaves to suit the new instrument; a note that still will not fit moves by an octave
  on its own, or is dropped, at a high cost.
* simplify="chords": columns with two or more notes become the easiest voicing of the
  chord named above them (or of the notes, if unnamed), fewest fingers first. Every
  essential tone (root, third, seventh...) is kept.
* simplify="max": as "chords", but only root and third are essential, so 7ths and
  extensions may go for an easier shape.
"""

from __future__ import annotations

import copy
from collections import Counter
import itertools
from dataclasses import dataclass

from .fingering import assign_fingers, finger_count, hand_pos, span
from .theory import Chord, parse_chord, parse_tuning, transpose_chord_name
from .parse import is_label_line, split_tokens


@dataclass
class Options:
    simplify: str = "off"       # off | chords | max
    max_fret: int = 15
    max_span: int = 4
    allow_mute: bool = False
    barre: bool = True
    octave: str = "auto"        # "auto" or a whole number of octaves
    transpose: int = 0
    keep: int = 40              # candidates kept per event


def shape_cost(shape, opt: Options, w_finger: float, w_span: float, w_pos: float) -> float:
    pos = hand_pos(shape) or 0
    return w_finger * finger_count(shape, opt.barre) + w_span * span(shape) + w_pos * pos


class Candidates:
    def __init__(self, midi: list[int], opt: Options):
        self.midi = midi
        self.opt = opt
        self.cache: dict = {}

    def exact(self, pitches: list[int]) -> list[tuple]:
        """Ways to play exactly these pitches, one per string."""
        notes = tuple(sorted(set(pitches)))
        if ("x", notes) in self.cache:
            return self.cache[("x", notes)]
        opt, n = self.opt, len(self.midi)
        per_note = []
        for p in notes:
            opts = []
            for octv in (0, 1, -1, 2, -2):
                for s, open_p in enumerate(self.midi):
                    f = p + 12 * octv - open_p
                    if 0 <= f <= opt.max_fret:
                        opts.append((s, f, abs(octv), 0))
            opts.append((None, None, 0, 1))  # leave the note out
            per_note.append(opts)
        best: dict = {}
        for combo in itertools.product(*per_note):
            shape: list = [None] * n
            folds = drops = 0
            ok = True
            for s, f, octv, drop in combo:
                if drop:
                    drops += 1
                elif shape[s] is not None:
                    ok = False
                    break
                else:
                    shape[s] = f
                    folds += octv
            if not ok or drops == len(notes):
                continue
            t = tuple(shape)
            if span(t) > opt.max_span:
                continue
            cost = 15 * folds + 40 * drops + shape_cost(t, opt, 2.0, 1.5, 0.3)
            if t not in best or cost < best[t][0]:
                best[t] = (cost, {"folds": folds, "drops": drops})
        out = sorted(((t, c, i) for t, (c, i) in best.items()), key=lambda x: x[1])[:opt.keep]
        self.cache[("x", notes)] = out
        return out

    def chord(self, chord: Chord) -> list[tuple]:
        """Voicings of the chord on all strings, easiest first."""
        key = ("c", chord.tones, chord.essential, chord.root, chord.min_distinct)
        if key in self.cache:
            return self.cache[key]
        opt, midi, n = self.opt, self.midi, len(self.midi)
        w_finger = 12.0 if opt.simplify == "max" else 10.0
        w_opt = 1.0 if opt.simplify == "max" else 3.0
        choices = []
        for s in range(n):
            c = [f for f in range(opt.max_fret + 1) if (midi[s] + f) % 12 in chord.tones]
            if opt.allow_mute:
                c.append("x")
            choices.append(c)
        out = []

        def evaluate(shape: tuple) -> None:
            sounding = [midi[s] + f for s, f in enumerate(shape) if f != "x"]
            if len(sounding) < min(2, n):
                return
            pcs = {p % 12 for p in sounding}
            missing = len(chord.essential - pcs) + max(0, chord.min_distinct - len(pcs))
            missing_opt = len(chord.tones - chord.essential - pcs)
            cost = (shape_cost(shape, opt, w_finger, 2.0, 0.6)
                    + 25 * missing + w_opt * missing_opt
                    + (2 if min(sounding) % 12 != chord.root else 0)
                    + 4 * shape.count("x"))
            out.append((shape, cost, {}))

        def rec(s: int, shape: list, lo: int, hi: int) -> None:
            if s == n:
                evaluate(tuple(shape))
                return
            for f in choices[s]:
                nlo, nhi = lo, hi
                if isinstance(f, int) and f > 0:
                    nlo, nhi = min(lo, f), max(hi, f)
                    if nhi - nlo > opt.max_span:
                        continue
                shape.append(f)
                rec(s + 1, shape, nlo, nhi)
                shape.pop()

        rec(0, [], 99, -1)
        out.sort(key=lambda x: x[1])
        out = out[:opt.keep]
        self.cache[key] = out
        return out


def transition_cost(a: tuple, b: tuple) -> float:
    if a == b:
        return 0.0
    pa, pb = hand_pos(a), hand_pos(b)
    return 0.5 + (0.8 * abs(pa - pb) if pa is not None and pb is not None else 0.0)


SAME_SHAPE_BONUS = 6.0   # reward for reusing a chord's usual shape: fewer shapes to learn


def solve(events: list[dict], cands: Candidates, opt: Options, shift: int,
          prefer: dict | None = None):
    """prefer: chord name -> shape to favour wherever that chord is played."""
    level = "max" if opt.simplify == "max" else "chords"
    lists = []
    for ev in events:
        pitches = [nt["pitch"] + shift + opt.transpose for nt in ev["notes"]]
        options = None
        if opt.simplify != "off" and len(set(pitches)) >= 2:
            pcs = {p % 12 for p in pitches}
            chord = parse_chord(transpose_chord_name(ev.get("harmony"), opt.transpose), level)
            if chord is None or not pcs <= chord.tones:   # name missing or does not fit
                root = chord.root if chord and chord.root in pcs else min(pitches) % 12
                chord = Chord(None, root, frozenset(pcs), frozenset(pcs))
            options = cands.chord(chord)
        if not options:
            options = cands.exact(pitches)
        if not options:
            options = [(tuple([None] * len(cands.midi)), 100.0, {"drops": len(pitches)})]
        want = prefer.get(ev.get("harmony")) if prefer and len(ev["notes"]) >= 2 else None
        if want is not None:
            options = [(t, c - SAME_SHAPE_BONUS if t == want else c, i) for t, c, i in options]
        lists.append(options)
    if not lists:
        return 0.0, [], []

    prev = [c for _, c, _ in lists[0]]
    back = []
    for i in range(1, len(lists)):
        cur, ptr = [], []
        for shape, c, _ in lists[i]:
            j = min(range(len(prev)),
                    key=lambda j: prev[j] + transition_cost(lists[i - 1][j][0], shape))
            cur.append(prev[j] + transition_cost(lists[i - 1][j][0], shape) + c)
            ptr.append(j)
        prev = cur
        back.append(ptr)
    k = min(range(len(prev)), key=prev.__getitem__)
    total = prev[k]
    picks = [k]
    for ptr in reversed(back):
        k = ptr[k]
        picks.append(k)
    picks.reverse()
    return total, [lists[i][k][0] for i, k in enumerate(picks)], \
        [lists[i][k][2] for i, k in enumerate(picks)]


def shape_to_notes(shape: tuple, midi: list[int], fingers: dict[int, int]) -> list[dict]:
    notes = []
    for s in reversed(range(len(shape))):   # high string first, like the tab rows
        f = shape[s]
        if f is None:
            continue
        if f == "x":
            notes.append({"string": s, "muted": True})
            continue
        nt = {"string": s, "fret": f, "pitch": midi[s] + f}
        if s in fingers:
            nt["finger"] = fingers[s]
        notes.append(nt)
    return notes


def add_fingers(song: dict, barre: bool = True) -> None:
    """Fill in "finger" on every fretted note, following the hand along the song."""
    n = len(song["tuning"]["midi"])
    hand = None
    for item in song["items"]:
        if item["type"] != "tab":
            continue
        for ev in item["events"]:
            shape: list = [None] * n
            for nt in ev["notes"]:
                shape[nt["string"]] = "x" if nt.get("muted") else nt["fret"]
            fingers, hand = assign_fingers(tuple(shape), hand, barre)
            for nt in ev["notes"]:
                if nt["string"] in fingers:
                    nt["finger"] = fingers[nt["string"]]
                else:
                    nt.pop("finger", None)


def convert_song(song: dict, target: str, opt: Options) -> dict:
    out = copy.deepcopy(song)
    dst = parse_tuning(target)
    events = [ev for item in out["items"] if item["type"] == "tab" for ev in item["events"]]
    cands = Candidates(dst["midi"], opt)

    shifts = [0, 12, -12, 24, -24] if opt.octave == "auto" else [12 * int(opt.octave)]
    best = None
    for sh in shifts:
        total, shapes, infos = solve(events, cands, opt, sh)
        if best is None or total < best[0] - 1e-9:
            best = (total, sh, shapes, infos)
    _, shift, shapes, infos = best

    # second pass: settle on one shape per chord where that costs little
    usage: dict = {}
    for ev, shape in zip(events, shapes):
        if ev.get("harmony") and len(ev["notes"]) >= 2:
            usage.setdefault(ev["harmony"], Counter())[shape] += 1
    prefer = {name: c.most_common(1)[0][0] for name, c in usage.items()}
    if prefer:
        _, shapes, infos = solve(events, cands, opt, shift, prefer)

    hand = None
    folds = drops = 0
    for ev, shape, info in zip(events, shapes, infos):
        fingers, hand = assign_fingers(shape, hand, opt.barre)
        ev["notes"] = shape_to_notes(shape, dst["midi"], fingers)
        folds += info.get("folds", 0)
        drops += info.get("drops", 0)
        if opt.transpose:
            for k in ("chord", "harmony"):
                if ev.get(k):
                    ev[k] = transpose_chord_name(ev[k], opt.transpose)

    if opt.transpose:
        for item in out["items"]:
            if item["type"] == "tab":
                for lab in item["labels"]:
                    lab["text"] = transpose_chord_name(lab["text"], opt.transpose)
            elif item["type"] == "text" and is_label_line(item["text"]):
                text = item["text"]
                for col, tok in reversed(split_tokens(text)):
                    new = transpose_chord_name(tok, opt.transpose)
                    text = text[:col] + new + text[col + len(tok):]
                item["text"] = text

    out["conversion"] = {
        "from": song["tuning"],
        "to": dst,
        "simplify": opt.simplify,
        "octave_shift": shift,
        "transpose": opt.transpose,
        "max_fret": opt.max_fret,
        "notes_moved_octave": folds,
        "notes_dropped": drops,
        "previous": song.get("conversion"),
    }
    out["tuning"] = dst
    return out
