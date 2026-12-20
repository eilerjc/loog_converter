import json
import unittest
from pathlib import Path

from loogtab.convert import Options, convert_song
from loogtab.fingering import assign_fingers, finger_count
from loogtab.parse import parse_song
from loogtab.render import to_html, to_text
from loogtab.theory import parse_chord, parse_tuning, transpose_chord_name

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


if __name__ == "__main__":
    unittest.main()
