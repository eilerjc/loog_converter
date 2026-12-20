import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from loogtab.cli import main
from loogtab.convert import Options, convert_song
from loogtab.fingering import assign_fingers, finger_count
from loogtab.parse import parse_song
from loogtab.render import to_html, to_text
from loogtab.theory import QUALITIES, parse_chord, parse_tuning, transpose_chord_name

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_PDF = ROOT / "Friends-In-Low-Places-3-string-cigar-box-guitar-tablature.pdf"

TEXT_TAB = """\
My Song

Verse:  G         C         D7
G |-----0---------0---------2-----|
D |-----0---------2---------0-----|
G |-----4---------5---------5-----|
   la la la
"""


def lines_of(text: str) -> list[dict]:
    return [{"text": t, "size": None, "mono": True} for t in text.splitlines()]


def events(song: dict) -> list[dict]:
    return [ev for item in song["items"] if item["type"] == "tab" for ev in item["events"]]


def shape_of(ev: dict, n: int) -> tuple:
    shape = [None] * n
    for nt in ev["notes"]:
        shape[nt["string"]] = nt.get("fret", "x")
    return tuple(shape)


def pitch_classes(ev: dict) -> set:
    return {nt["pitch"] % 12 for nt in ev["notes"] if "pitch" in nt}


def shapes_by_chord(song: dict) -> dict:
    n = len(song["tuning"]["midi"])
    out = {}
    for item in song["items"]:
        if item["type"] == "tab":
            for ev in item["events"]:
                if ev.get("chord"):
                    shape = [None] * n
                    for nt in ev["notes"]:
                        shape[nt["string"]] = nt.get("fret", "x")
                    out[ev["chord"]] = tuple(shape)
    return out


class TheoryTests(unittest.TestCase):
    def test_tunings(self):
        self.assertEqual(parse_tuning("GDG")["midi"], [43, 50, 55])
        self.assertEqual(parse_tuning("G B E")["midi"], [55, 59, 64])
        self.assertEqual(parse_tuning("D3 G3 B3 E4")["names"], ["D", "G", "B", "E"])
        with self.assertRaises(ValueError):
            parse_tuning("GQX")

    def test_chords(self):
        d7 = parse_chord("D7")
        self.assertEqual(d7.tones, {2, 6, 9, 0})
        self.assertEqual(d7.essential, {2, 6, 0})
        self.assertEqual(parse_chord("D7", "max").essential, {2, 6})
        self.assertEqual(parse_chord("G#dim7").min_distinct, 3)
        self.assertIsNone(parse_chord("Hello"))
        self.assertEqual(transpose_chord_name("G#dim7", 2), "A#dim7")
        self.assertEqual(transpose_chord_name("Bb/F", 2), "C/G")


class FingeringTests(unittest.TestCase):
    def test_barre_counts_once(self):
        self.assertAlmostEqual(finger_count((5, 5, 5)), 1.3)
        self.assertEqual(finger_count((0, 0, 3)), 1)
        # an open string between two same-fret notes breaks the barre
        self.assertEqual(finger_count((1, 0, 1)), 2)

    def test_finger_numbers(self):
        fingers, _ = assign_fingers((2, 3, 2), None)   # D on G B E
        self.assertEqual(fingers, {0: 1, 1: 2, 2: 1})
        fingers, _ = assign_fingers((8, 8, 8), 2)      # chords start a fresh hand shape
        self.assertEqual(set(fingers.values()), {1})


class PipelineTests(unittest.TestCase):
    def test_text_tab_exact(self):
        song = parse_song(lines_of(TEXT_TAB))
        self.assertEqual(song["tuning"]["names"], ["G", "D", "G"])
        self.assertEqual(song["title"], "My Song")
        conv = convert_song(song, "GBE", Options())
        shapes = shapes_by_chord(conv)
        # G = B D G -> up an octave on G B E: G string 4, B string 3, E string 3
        self.assertEqual(shapes["G"], (4, 3, 3))
        self.assertEqual(conv["conversion"]["octave_shift"], 12)
        json.dumps(conv)  # stays plain JSON

    def test_text_tab_simplified(self):
        song = parse_song(lines_of(TEXT_TAB))
        conv = convert_song(song, "GBE", Options(simplify="chords"))
        shapes = shapes_by_chord(conv)
        self.assertEqual(shapes["G"], (0, 0, 3))
        self.assertEqual(shapes["C"], (0, 1, 0))
        conv = convert_song(song, "GBE", Options(simplify="max"))
        self.assertEqual(shapes_by_chord(conv)["D7"], (2, 3, 2))   # the 7th may go

    def test_render(self):
        conv = convert_song(parse_song(lines_of(TEXT_TAB)), "GBE", Options(simplify="chords"))
        text = to_text(conv)
        self.assertIn("E |-----3---------0---------", text)
        self.assertIn("la la la", text)
        page = to_html(conv)
        self.assertIn("<svg", page)
        self.assertIn('<span class="n">3<sup>1</sup></span>', page)

    @unittest.skipUnless(SAMPLE_PDF.exists(), "sample PDF not present")
    def test_sample_pdf(self):
        from loogtab.textio import read_source
        song = parse_song(read_source(SAMPLE_PDF))
        self.assertEqual(song["title"], "Friends In Low Places")
        tabs = [it for it in song["items"] if it["type"] == "tab"]
        self.assertEqual(len(tabs), 11)
        first = tabs[0]["events"][:3]
        self.assertEqual([[(n["string"], n["fret"]) for n in ev["notes"]] for ev in first],
                         [[(0, 0)], [(1, 0)], [(2, 0)]])
        conv = convert_song(song, "GBE", Options(simplify="chords"))
        shapes = shapes_by_chord(conv)
        self.assertEqual(shapes["G"], (0, 0, 3))
        self.assertEqual(shapes["D"], (2, 3, 2))


# a "C" label over the notes G B D: the name does not fit, so the notes themselves count
MISNAMED_TAB = """\
Riff:   C
G |-----0-----|
D |-----0-----|
G |-----4-----|
"""


class SimplifyMaxTests(unittest.TestCase):
    """--simplify max: only root and 3rd are essential, so 7ths and extensions may go."""

    def test_max_essentials_are_a_subset(self):
        for qual, (tones, ess, ess_max) in QUALITIES.items():
            with self.subTest(quality=qual):
                self.assertLessEqual(set(ess_max), set(ess))
                self.assertLessEqual(set(ess), set(tones))
                if ess_max:   # dim7 has none: any three of its notes will do
                    self.assertIn(0, ess_max)

    def test_max_drops_sevenths_and_extensions(self):
        # name -> essential pitch classes under max: root and 3rd only
        expect = {"G7": {7, 11}, "Cmaj7": {0, 4}, "Am7": {9, 0}, "C6": {0, 4},
                  "D9": {2, 6}, "Em9": {4, 7}, "Cadd9": {0, 4}, "Asus4": {9, 2},
                  "G7sus4": {7, 0}}
        for name, pcs in expect.items():
            with self.subTest(chord=name):
                self.assertEqual(parse_chord(name, "max").essential, pcs)
        # these have nothing to give up, so max keeps every essential tone
        for name in ("Bdim", "Bm7b5", "Caug", "G5"):
            with self.subTest(chord=name):
                self.assertEqual(parse_chord(name, "max").essential,
                                 parse_chord(name).essential)
        # a slash chord's bass note stays optional
        self.assertEqual(parse_chord("D7/F#", "max").essential, {2, 6})
        self.assertIn(6, parse_chord("D7/F#", "max").tones)

    def test_text_tab_d7(self):
        song = parse_song(lines_of(TEXT_TAB))
        chords = convert_song(song, "GBE", Options(simplify="chords"))
        mx = convert_song(song, "GBE", Options(simplify="max"))
        d7 = {c: next(ev for ev in events(s) if ev.get("chord") == "D7")
              for c, s in (("chords", chords), ("max", mx))}
        self.assertIn(0, pitch_classes(d7["chords"]))        # chords keeps the 7th (C)
        self.assertEqual(pitch_classes(d7["max"]), {2, 6, 9})  # max plays a plain D
        self.assertEqual(mx["conversion"]["simplify"], "max")
        # chords with nothing to drop look the same in both modes
        self.assertEqual(shapes_by_chord(mx)["G"], shapes_by_chord(chords)["G"])
        self.assertEqual(shapes_by_chord(mx)["C"], shapes_by_chord(chords)["C"])

    def test_misnamed_chord_keeps_its_notes(self):
        conv = convert_song(parse_song(lines_of(MISNAMED_TAB)), "GBE", Options(simplify="max"))
        (ev,) = events(conv)
        self.assertEqual(pitch_classes(ev), {7, 11, 2})

    def test_max_with_transpose(self):
        conv = convert_song(parse_song(lines_of(TEXT_TAB)), "GBE",
                            Options(simplify="max", transpose=2))
        e7 = next(ev for ev in events(conv) if ev.get("chord") == "E7")
        self.assertLessEqual({4, 8}, pitch_classes(e7))   # E and G#

    @unittest.skipUnless(SAMPLE_PDF.exists(), "sample PDF not present")
    def test_sample_pdf_max(self):
        from loogtab.textio import read_source
        song = parse_song(read_source(SAMPLE_PDF))
        chords = convert_song(song, "GBE", Options(simplify="chords"))
        mx = convert_song(song, "GBE", Options(simplify="max"))
        self.assertEqual(mx["conversion"]["notes_dropped"], 0)
        for orig, c, m in zip(events(song), events(chords), events(mx)):
            if len(orig["notes"]) >= 2 and orig.get("harmony"):
                chord = parse_chord(orig["harmony"], "max")
                with self.subTest(chord=orig["harmony"]):
                    pcs = pitch_classes(m)
                    self.assertLessEqual(chord.essential, pcs)
                    self.assertGreaterEqual(len(pcs), chord.min_distinct)
                    self.assertLessEqual(finger_count(shape_of(m, 3)),
                                         finger_count(shape_of(c, 3)))
            elif len(orig["notes"]) == 1:   # melody notes keep their pitch
                self.assertEqual([nt["pitch"] for nt in m["notes"]],
                                 [nt["pitch"] for nt in c["notes"]])
        # D7 gives up its 7th and shares D's shape, so there is one shape fewer to learn
        self.assertNotEqual(shapes_by_chord(chords)["D7"], shapes_by_chord(chords)["D"])
        self.assertEqual(shapes_by_chord(mx)["D7"], (2, 3, 2))
        self.assertEqual(shapes_by_chord(mx)["D"], (2, 3, 2))


# strings named on the tab, in a tuning that is not a preset (open A, high string first)
OPEN_A_TAB = """\
Open A Song

        A         D         E
A |-----0---------5---------7-----|
E |-----0---------5---------7-----|
A |-----0---------5---------7-----|
"""

# no string names: the tuning has to come from --tuning
UNNAMED_TAB = """\
|-----0-----2-----|
|-----0-----3-----|
|-----0-----2-----|
"""


class NonPresetTuningTests(unittest.TestCase):
    """Tunings that are not presets, mostly without octave numbers, so the octaves are
    worked out: the lowest string in E3..D#4, each next string the first pitch above."""

    def test_octaves_are_worked_out(self):
        expect = {
            "AEA": [57, 64, 69],
            "A E A": [57, 64, 69],
            "A,E,A": [57, 64, 69],
            "Bb F Bb": [58, 65, 70],
            "F#C#F#": [54, 61, 66],
            "C G D A": [60, 67, 74, 81],
            "EAD": [52, 57, 62],       # E: lowest choice for the first string
            "D#A#D#": [63, 70, 75],    # D#: highest choice for the first string
            "AA": [57, 69],            # a repeated note goes up an octave, not a unison
        }
        for spec, midi in expect.items():
            with self.subTest(tuning=spec):
                self.assertEqual(parse_tuning(spec)["midi"], midi)
        self.assertEqual(parse_tuning("Bb F Bb")["names"], ["Bb", "F", "Bb"])  # flats kept

    def test_first_string_range_for_every_note(self):
        for name in ("C", "C#", "Db", "D", "D#", "Eb", "E", "F", "F#", "Gb", "G", "G#", "Ab",
                     "A", "A#", "Bb", "B"):
            with self.subTest(note=name):
                low, high = parse_tuning(f"{name} {name}")["midi"]
                self.assertTrue(52 <= low <= 63, low)   # E3..D#4
                self.assertEqual(high, low + 12)

    def test_explicit_octaves(self):
        self.assertEqual(parse_tuning("A2 E3 A3")["midi"], [45, 52, 57])
        self.assertEqual(parse_tuning("Ab3 Eb4")["midi"], [56, 63])
        with self.assertRaisesRegex(ValueError, "octave for every string"):
            parse_tuning("A2 E A")

    def test_spellings(self):
        aea = parse_tuning("AEA")
        for spec in ("a e a", "A-E-A", "a-e-a", "aea", "  a, e ,a  ", "A, E, A"):
            with self.subTest(tuning=spec):
                self.assertEqual(parse_tuning(spec), aea)
        self.assertEqual(parse_tuning("c g d a"), parse_tuning("C G D A"))
        self.assertEqual(parse_tuning("eb bb eb")["names"], ["Eb", "Bb", "Eb"])  # b as a flat
        self.assertEqual(parse_tuning("e b e")["names"], ["E", "B", "E"])        # b as a note
        self.assertEqual(parse_tuning("f#c#f#")["names"], ["F#", "C#", "F#"])
        self.assertEqual(parse_tuning("G2-D3-G3")["midi"], [43, 50, 55])
        self.assertEqual(parse_tuning("C-1 G-1")["midi"], [0, 7])  # a dash before a digit
        self.assertEqual(parse_tuning("g-d-g"), parse_tuning("GDG"))            # preset

    def test_ambiguous_lowercase_is_refused(self):
        # run together, "ebe" could be E B E or Eb E: ask for spaces rather than guess
        with self.assertRaisesRegex(ValueError, "Separate lowercase names with spaces"):
            parse_tuning("ebe")
        with self.assertRaises(ValueError) as cm:
            parse_tuning("GQX")
        self.assertNotIn("lowercase", str(cm.exception))

    def test_tab_names_its_strings(self):
        song = parse_song(lines_of(OPEN_A_TAB))
        self.assertEqual(song["tuning"], {"names": ["A", "E", "A"], "midi": [57, 64, 69]})
        self.assertNotIn("warnings", song)
        for ev in events(song):
            for nt in ev["notes"]:
                self.assertEqual(nt["pitch"], song["tuning"]["midi"][nt["string"]] + nt["fret"])
        self.assertEqual([ev["chord"] for ev in events(song)], ["A", "D", "E"])

    def test_tuning_option(self):
        with self.assertRaisesRegex(ValueError, "--tuning"):
            parse_song(lines_of(UNNAMED_TAB))
        song = parse_song(lines_of(UNNAMED_TAB), "A E A")
        self.assertEqual([sorted(nt["pitch"] for nt in ev["notes"]) for ev in events(song)],
                         [[57, 64, 69], [59, 67, 71]])
        # four strings given for a three-string tab: the block is kept as text, with a warning
        song = parse_song(lines_of(UNNAMED_TAB), "C G D A")
        self.assertEqual(events(song), [])
        self.assertIn("does not have 4 strings", song["warnings"][0])

    def assert_same_notes(self, before: dict, after: dict) -> None:
        """Exact mode: the song moves by whole octaves; a note that still does not fit may
        move by octaves on its own, and those moves add up to notes_moved_octave."""
        conv = after["conversion"]
        self.assertEqual(conv["notes_dropped"], 0)
        self.assertEqual(conv["octave_shift"] % 12, 0)
        moved = 0
        for a, b in zip(events(before), events(after)):
            want = {nt["pitch"] + conv["octave_shift"] for nt in a["notes"]}
            got = [nt["pitch"] for nt in b["notes"]]
            self.assertEqual(len(got), len(want))
            self.assertEqual({p % 12 for p in got}, {p % 12 for p in want})
            # an octave A-A pair shares a pitch class: match each note to the nearest one
            moved += sum(min(abs(p - w) for w in want if w % 12 == p % 12) // 12 for p in got)
        self.assertEqual(moved, conv["notes_moved_octave"])

    def test_convert_to_non_preset(self):
        song = parse_song(lines_of(TEXT_TAB))               # GDG
        for target, n in (("A E A", 3), ("C G D A", 4), ("Bb F Bb", 3)):
            with self.subTest(target=target):
                conv = convert_song(song, target, Options())
                self.assertEqual(conv["tuning"], parse_tuning(target))
                self.assertEqual(conv["conversion"]["from"]["names"], ["G", "D", "G"])
                self.assertTrue(all(0 <= nt["string"] < n and 0 <= nt["fret"] <= 15
                                    for ev in events(conv) for nt in ev["notes"]))
                self.assert_same_notes(song, conv)

    def test_convert_from_non_preset(self):
        song = parse_song(lines_of(OPEN_A_TAB))
        self.assert_same_notes(song, convert_song(song, "GBE", Options()))
        for level in ("chords", "max"):
            with self.subTest(simplify=level):
                conv = convert_song(song, "GBE", Options(simplify=level))
                for ev in events(conv):
                    self.assertLessEqual(parse_chord(ev["chord"], level).essential,
                                         pitch_classes(ev))

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "a.txt").write_text(OPEN_A_TAB, encoding="utf-8")
            (tmp / "u.txt").write_text(UNNAMED_TAB, encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main(["parse", str(tmp / "a.txt")]), 0)
                self.assertEqual(main(["convert", str(tmp / "a.json"), "--to", "C G D A"]), 0)
                self.assertEqual(main(["parse", str(tmp / "u.txt")]), 2)
                self.assertEqual(main(["run", str(tmp / "u.txt"), "--tuning", "A E A",
                                       "--to", "Bb F Bb", "--format", "txt"]), 0)
            self.assertIn("--tuning", err.getvalue())
            conv = json.loads((tmp / "a_CGDA.json").read_text("utf-8"))
            self.assertEqual(conv["tuning"]["names"], ["C", "G", "D", "A"])
            self.assertEqual(json.loads((tmp / "u.json").read_text("utf-8"))["tuning"]["names"],
                             ["A", "E", "A"])
            text = (tmp / "u_BbFBb.txt").read_text("utf-8")
            self.assertIn("Bb|", text.replace(" ", ""))


class AllowMuteTests(unittest.TestCase):
    """--allow-mute: a simplified chord may leave a string unplayed (x)."""

    def convert(self, target: str, mute: bool) -> dict:
        return convert_song(parse_song(lines_of(TEXT_TAB)), target,
                            Options(simplify="chords", allow_mute=mute))

    def test_off_by_default(self):
        for target in ("GBE", "D G B E"):
            with self.subTest(target=target):
                notes = [nt for ev in events(self.convert(target, False)) for nt in ev["notes"]]
                self.assertFalse(any(nt.get("muted") for nt in notes))

    def test_muted_strings(self):
        for target, n in (("GBE", 3), ("D G B E", 4)):
            with self.subTest(target=target):
                conv = self.convert(target, True)
                muted = 0
                for ev in events(conv):
                    shape = shape_of(ev, n)
                    muted += shape.count("x")
                    self.assertEqual(len(ev["notes"]), n)       # every string accounted for
                    self.assertGreaterEqual(n - shape.count("x"), 2)  # still a chord
                    self.assertLessEqual(parse_chord(ev["chord"]).essential, pitch_classes(ev))
                    for nt in ev["notes"]:
                        if nt.get("muted"):
                            self.assertEqual(set(nt), {"string", "muted"})  # no pitch or finger
                self.assertGreater(muted, 0)

    def test_never_more_fingers(self):
        for target, n in (("GBE", 3), ("D G B E", 4)):
            with self.subTest(target=target):
                plain, mute = self.convert(target, False), self.convert(target, True)
                for a, b in zip(events(plain), events(mute)):
                    self.assertLessEqual(finger_count(shape_of(b, n)),
                                         finger_count(shape_of(a, n)))

    def test_render(self):
        conv = self.convert("GBE", True)
        (ev,) = [ev for ev in events(conv) if "x" in shape_of(ev, 3)][:1]
        s = shape_of(ev, 3).index("x")
        row = next(ln for ln in to_text(conv).splitlines()
                   if ln.startswith(conv["tuning"]["names"][s] + " |"))
        self.assertIn("x", row)
        self.assertIn("&#215;", to_html(conv))   # the diagram marks the string with a cross


class TransposeTests(unittest.TestCase):
    """--transpose renames chords above the tab and on plain chord lines; lyrics stay."""

    SONG = "Song\n\nIntro: G  C  D7  Bb\n\n" + TEXT_TAB.split("\n", 2)[2]

    def text_lines(self, conv: dict) -> list[str]:
        return [it["text"] for it in conv["items"] if it["type"] == "text"]

    def test_chord_lines(self):
        song = parse_song(lines_of(self.SONG))
        for semis, line, labels in ((2, "Intro: A  D  E7  C", ["A", "D", "E7"]),
                                    (1, "Intro: G#  C#  D#7  B", ["G#", "C#", "D#7"]),
                                    (-2, "Intro: F  A#  C7  Ab", ["F", "A#", "C7"]),
                                    (12, "Intro: G  C  D7  Bb", ["G", "C", "D7"])):
            with self.subTest(semitones=semis):
                conv = convert_song(song, "GBE", Options(transpose=semis))
                self.assertIn(line, self.text_lines(conv))
                self.assertEqual([ev["chord"] for ev in events(conv)], labels)
                self.assertIn("la la la", to_text(conv))

    def test_pitches_follow(self):
        song = parse_song(lines_of(TEXT_TAB))
        a = convert_song(song, "GBE", Options(octave="1"))
        b = convert_song(song, "GBE", Options(octave="1", transpose=2))
        for x, y in zip(events(a), events(b)):
            self.assertEqual({nt["pitch"] % 12 for nt in y["notes"]},
                             {(nt["pitch"] + 2) % 12 for nt in x["notes"]})
        self.assertEqual(b["conversion"]["transpose"], 2)


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.tab = self.dir / "song.txt"
        self.tab.write_text(TEXT_TAB, encoding="utf-8")

    def cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_simplify_levels_and_file_names(self):
        self.assertEqual(self.cli("parse", self.tab)[0], 0)
        src = self.dir / "song.json"
        for flags, name, level in ((["-s", "max"], "song_GBE_simplest.json", "max"),
                                   (["-s"], "song_GBE_simple.json", "chords"),
                                   (["--simplify", "chords"], "song_GBE_simple.json", "chords"),
                                   ([], "song_GBE.json", "off")):
            with self.subTest(flags=flags):
                code, out, _ = self.cli("convert", src, *flags)
                self.assertEqual(code, 0)
                self.assertIn(name, out)
                self.assertEqual(json.loads((self.dir / name).read_text("utf-8"))
                                 ["conversion"]["simplify"], level)

    def test_lowercase_dashed_tuning(self):
        self.cli("parse", self.tab)
        code, out, _ = self.cli("convert", self.dir / "song.json", "--to", "a-e-a")
        self.assertEqual(code, 0)
        conv = json.loads((self.dir / "song_aea.json").read_text("utf-8"))
        self.assertEqual(conv["tuning"]["names"], ["A", "E", "A"])

    def test_bad_simplify_level(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            main(["convert", str(self.tab), "-s", "hardest"])
        self.assertEqual(cm.exception.code, 2)

    def test_run_max(self):
        out_dir = self.dir / "out"
        code, _, _ = self.cli("run", self.tab, "-s", "max", "-d", out_dir)
        self.assertEqual(code, 0)
        names = sorted(p.name for p in out_dir.iterdir())
        self.assertEqual(names, ["song.json", "song_GBE_simplest.html",
                                 "song_GBE_simplest.json", "song_GBE_simplest.txt"])
        song = json.loads((out_dir / "song_GBE_simplest.json").read_text("utf-8"))
        self.assertEqual(shapes_by_chord(song)["D7"], (2, 3, 2))

    def test_render_and_extract(self):
        self.cli("parse", self.tab)
        code, _, _ = self.cli("render", self.dir / "song.json", "--format", "txt",
                              "-o", self.dir / "printed")
        self.assertEqual(code, 0)
        self.assertIn("la la la", (self.dir / "printed.txt").read_text("utf-8"))
        code, _, _ = self.cli("extract", self.tab, "-o", self.dir / "x.txt")
        self.assertEqual(code, 0)
        self.assertEqual((self.dir / "x.txt").read_text("utf-8"), TEXT_TAB)

    def test_errors(self):
        code, _, err = self.cli("convert", self.tab)   # not song JSON
        self.assertEqual(code, 2)
        self.assertIn("error:", err)
        self.cli("parse", self.tab)
        code, _, err = self.cli("convert", self.dir / "song.json", "--to", "GQX")
        self.assertEqual(code, 2)
        self.assertIn("Cannot read tuning", err)


if __name__ == "__main__":
    unittest.main()
