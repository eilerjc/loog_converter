"""The drawn-staff PDF reader (loogtab/staffpdf.py), on a PDF made here in the TabView layout,
and on the real Garth Brooks TabView PDF when it is present (it is not in the repository)."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from loogtab.cli import main
from loogtab.convert import Options, convert_song
from loogtab.parse import parse_song, parse_tab_line
from loogtab.render import chord_shapes, to_html, to_text
from loogtab.staffpdf import read_staff_pdf
from loogtab.textio import read_source
from tests.pdfmaker import Page, write_pdf
from tests.test_loogtab import ROOT, TEXT_TAB, events, lines_of

GARTH_PDF = ROOT / "Garth Brooks - Friends In Low Places.pdf"


def staff(page: Page, top: float, n: int, gap: float) -> list[float]:
    ys = [top + i * gap for i in range(n)]
    for y in ys:
        page.hline(y, 36, 575)
    return ys


def tab_staff(page: Page, top: float) -> list[float]:
    ys = staff(page, top, 6, 6.5)
    for letter, mid in (("T", ys[0] + 5.7), ("A", (ys[0] + ys[-1]) / 2), ("B", ys[-1] - 4.3)):
        page.text(41.7, mid, letter, "Times-Bold", 8.6)
    return ys


def fret(page: Page, ys: list[float], line: int, x: float, text: str, grey: bool = False):
    """line 0 is the top line of the tab staff: the highest string."""
    page.text(x, ys[line], text, "Helvetica", 7.9, grey)


def footer(page: Page) -> None:
    page.hline(760, 36, 575)
    page.text(200, 770, "Printed by a test program", "Times-Roman", 7.9)


def make_drawn_pdf(path: Path) -> None:
    p1 = Page()
    p1.text(150, 60, "My Drawn Song", "Times-Bold", 20)
    p1.text(100, 100, "GG 3fr. DDmm 5fr.", "Times-Roman", 7.9)    # chord-diagram names
    p1.text(100, 110, "x o o xo", "Times-Roman", 7.9)             # diagram string marks
    p1.text(40, 150, "A", "Times-Bold", 8.6)                      # boxed section letter
    p1.text(52, 150, "Intro", "Times-Bold", 8.6)
    p1.text(98, 180, "G", "Times-Roman", 7.9)                     # chord names
    p1.text(218, 180, "C7", "Times-Roman", 7.9)
    staff(p1, 200, 5, 4.3)                                         # notation
    t = tab_staff(p1, 240)                                         # guitar part 1
    fret(p1, t, 5, 98, "3"), fret(p1, t, 4, 98, "2"), fret(p1, t, 3, 98, "0")  # G
    fret(p1, t, 0, 128, "10")                                      # two digits
    fret(p1, t, 1, 160, "2", grey=True)                            # tied: still ringing
    p1.vline(200, t[0], t[-1])                                     # barline
    for line, f in ((4, "3"), (3, "2"), (2, "3"), (1, "1")):      # C7
        fret(p1, t, line, 218, f)
    fret(p1, t, 1, 250, "1", grey=True), fret(p1, t, 0, 250, "0")
    lead = tab_staff(p1, 292.5)                                    # guitar part 2, same system
    fret(p1, lead, 0, 120, "5"), fret(p1, lead, 1, 150, "8")
    footer(p1)

    p2 = Page()
    p2.text(36, 25, "My Drawn Song - Page 2 of 2", "Times-Roman", 7.9)
    p2.hline(32, 36, 575)                                          # header rule
    p2.text(40, 85, "B", "Times-Bold", 8.6)                        # bold: a section, not a chord
    p2.text(52, 85, "Verse", "Times-Bold", 8.6)
    p2.text(98, 100, "D", "Times-Roman", 7.9)
    t = tab_staff(p2, 120)                                         # tab only, no notation
    for line, f in ((3, "0"), (2, "2"), (1, "3"), (0, "2")):      # D
        fret(p2, t, line, 98, f)
    fret(p2, t, 5, 160, "0")
    footer(p2)
    write_pdf(path, [p1, p2])


def make_text_pdf(path: Path) -> None:
    """A typed tab printed in Courier: for the text reader, not the staff reader."""
    page = Page()
    for i, line in enumerate(TEXT_TAB.splitlines()):
        page.text(50, 80 + 12 * i, line, "Courier", 10)
    write_pdf(path, [page])


def frets(ev: dict) -> set:
    return {(nt["string"], nt["fret"]) for nt in ev["notes"]}


class DrawnStaffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.pdf = cls.dir / "drawn.pdf"
        make_drawn_pdf(cls.pdf)
        cls.text_pdf = cls.dir / "typed.pdf"
        make_text_pdf(cls.text_pdf)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_text_kept_and_dropped(self):
        texts = [ln["text"] for ln in read_source(self.pdf)]
        for kept in ("My Drawn Song", "A Intro", "B Verse"):
            self.assertIn(kept, texts)
        joined = "\n".join(texts)
        for dropped in ("Printed by", "Page 2 of 2", "3fr.", "x o o"):
            self.assertNotIn(dropped, joined)

    def test_rebuilt_as_text_tab(self):
        lines = [ln for ln in read_source(self.pdf) if not ln.get("warning")]
        rows = [ln["text"] for ln in lines if parse_tab_line(ln["text"])]
        self.assertEqual(len(rows), 12)                 # two systems of 6 strings
        self.assertEqual(rows[0], "|-----10--|------0--|")
        self.assertEqual(rows[5], "|--3------|---------|")   # columns wide enough for C7
        labels = lines[[ln["text"] for ln in lines].index(rows[0]) - 1]["text"]
        self.assertEqual(labels.split(), ["G", "C7"])

    def test_parse(self):
        song = parse_song(read_source(self.pdf))
        self.assertEqual(song["title"], "My Drawn Song")
        self.assertEqual(song["tuning"]["names"], ["E", "A", "D", "G", "B", "E"])
        warnings = "\n".join(song["warnings"])
        self.assertIn("standard guitar tuning", warnings)
        self.assertIn("1 system has more than one tab staff", warnings)
        evs = events(song)
        self.assertEqual([frets(ev) for ev in evs], [
            {(0, 3), (1, 2), (2, 0)},           # G
            {(5, 10)},                          # 10 read as one number
            {(1, 3), (2, 2), (3, 3), (4, 1)},   # C7 (the grey tied 2 is not played)
            {(5, 0)},                           # grey 1 left out, black 0 kept
            {(2, 0), (3, 2), (4, 3), (5, 2)},   # D
            {(0, 0)},
        ])
        self.assertEqual([ev.get("chord") for ev in evs], ["G", None, "C7", None, "D", None])
        self.assertEqual([ev["harmony"] for ev in evs], ["G", "G", "C7", "C7", "D", "D"])

    def test_other_parts(self):
        song = parse_song(read_source(self.pdf, part=2))
        self.assertEqual([frets(ev) for ev in events(song)], [{(5, 5)}, {(4, 8)}])
        self.assertIn("1 system has no part 2; left out.", song["warnings"])
        with self.assertRaisesRegex(ValueError, "the most in one system is 2"):
            read_source(self.pdf, part=3)
        with self.assertRaisesRegex(ValueError, "counts from 1"):
            read_source(self.pdf, part=0)

    def test_reader_choice(self):
        self.assertIsNone(read_staff_pdf(self.text_pdf))
        song = parse_song(read_source(self.text_pdf))                # auto: the text reader
        self.assertEqual(song["tuning"]["names"], ["G", "D", "G"])
        self.assertEqual(len(events(song)), 3)
        with self.assertRaisesRegex(ValueError, "no drawn tab staves"):
            read_source(self.text_pdf, reader="staff")
        typed = read_source(self.pdf, reader="text")                 # forced: no tab found
        self.assertFalse(any(parse_tab_line(ln["text"]) for ln in typed))
        with self.assertRaisesRegex(ValueError, "Unknown reader"):
            read_source(self.pdf, reader="ocr")

    def test_convert_and_render(self):
        song = parse_song(read_source(self.pdf))
        conv = convert_song(song, "GBE", Options(simplify="chords"))
        self.assertEqual(conv["conversion"]["notes_dropped"], 0)
        self.assertEqual([s["name"] for s in chord_shapes(conv)], ["G", "C7", "D"])
        text = to_text(conv)
        self.assertIn("standard guitar tuning", text)    # warnings are printed with the tab
        self.assertIn("B Verse", text)
        self.assertIn("<svg", to_html(conv))

    def test_cli(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(main(["extract", str(self.pdf), "--part", "2",
                                   "-o", str(self.dir / "lead.txt")]), 0)
            self.assertEqual(main(["run", str(self.pdf), "-s", "max", "-d", str(self.dir / "o")]), 0)
            self.assertEqual(main(["parse", str(self.text_pdf), "--reader", "staff"]), 2)
        self.assertIn("note: 1 system has no part 2", err.getvalue())
        self.assertNotIn("no part 2", (self.dir / "lead.txt").read_text("utf-8"))
        self.assertTrue((self.dir / "o" / "drawn_GBE_simplest.html").exists())
        self.assertIn("no drawn tab staves", err.getvalue())


class TextTabFallbacksTests(unittest.TestCase):
    def test_unnamed_six_strings_read_as_standard(self):
        rows = ["|--0--|", "|--1--|", "|--0--|", "|--2--|", "|--3--|", "|-----|"]   # C
        song = parse_song(lines_of("\n".join(rows)))
        self.assertEqual(song["tuning"]["names"], ["E", "A", "D", "G", "B", "E"])
        self.assertIn("standard guitar tuning", song["warnings"][0])
        self.assertEqual({nt["pitch"] % 12 for nt in events(song)[0]["notes"]}, {0, 4, 7})

    def test_chord_list_skips_passing_notes(self):
        # under "A", the second column (B and E) is a passing double-stop, not an A shape
        tab = "  A\nE |--0--0--|\nB |--2--0--|\nG |--2--4--|\n"
        song = parse_song(lines_of(tab), "G B E")
        shapes = chord_shapes(convert_song(song, "GBE", Options()))
        self.assertEqual([(s["name"], tuple(s["shape"])) for s in shapes], [("A", (2, 2, 0))])


@unittest.skipUnless(GARTH_PDF.exists(), "TabView sample PDF not present")
class GarthPdfTests(unittest.TestCase):
    def test_parts(self):
        song = parse_song(read_source(GARTH_PDF))
        tabs = [it for it in song["items"] if it["type"] == "tab"]
        self.assertEqual(len(tabs), 37)
        self.assertEqual(song["title"], "FRIENDS IN LOW PLACES")
        self.assertEqual([frets(ev) for ev in events(song)[:4]],
                         [{(1, 0)}, {(2, 2)}, {(3, 2)}, {(4, 2)}])   # the intro arpeggio
        chords = {ev["chord"] for ev in events(song) if ev.get("chord")}
        self.assertLessEqual({"E", "A", "Bm", "A5", "Dm"}, chords)
        texts = [it["text"] for it in song["items"] if it["type"] == "text"]
        self.assertIn("C Chorus", texts)
        self.assertFalse(any("fr." in t for t in texts))
        lead = parse_song(read_source(GARTH_PDF, part=2))
        self.assertEqual(len([it for it in lead["items"] if it["type"] == "tab"]), 14)

    def test_convert(self):
        conv = convert_song(parse_song(read_source(GARTH_PDF)), "GBE", Options(simplify="chords"))
        self.assertEqual(conv["conversion"]["notes_dropped"], 0)
        shapes = {(s["name"], tuple(s["shape"])) for s in chord_shapes(conv)}
        self.assertIn(("A", (2, 2, 0)), shapes)
        self.assertIn(("E", (1, 0, 0)), shapes)


if __name__ == "__main__":
    unittest.main()
