"""Command line: parse -> convert -> render, each step reading and writing files.

    python -m loogtab parse   song.pdf            -> song.json
    python -m loogtab convert song.json --to GBE  -> song_GBE.json
    python -m loogtab render  song_GBE.json       -> song_GBE.html / .txt / .pdf
    python -m loogtab run     song.pdf --to GBE   -> all of the above in one go
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from .convert import Options, convert_song
from .parse import parse_song
from .render import html_to_pdf, to_html, to_text
from .textio import READERS, read_source
from .theory import PRESETS


def load(path: Path) -> dict:
    song = json.loads(path.read_text(encoding="utf-8"))
    if song.get("format") != "loogtab":
        raise ValueError(f"{path} is not a loogtab song JSON")
    return song


def save(song: dict, path: Path) -> None:
    path.write_text(json.dumps(song, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {path}")


def tag(spec: str) -> str:
    return re.sub(r"\W+", "", spec)


SIMPLIFY_SUFFIX = {"off": "", "chords": "_simple", "max": "_simplest"}


def out_suffix(args) -> str:
    """File name suffix for a conversion: target tuning, then simplify level (GBE_simple)."""
    return tag(args.target) + SIMPLIFY_SUFFIX[args.simplify]


def do_parse(args) -> dict:
    lines = read_source(args.input, args.reader, args.part)
    song = parse_song(lines, args.tuning, args.title, args.input.name)
    return song


def options(args) -> Options:
    return Options(simplify=args.simplify, max_fret=args.max_fret, max_span=args.max_span,
                   allow_mute=args.allow_mute, barre=not args.no_barre, octave=args.octave,
                   transpose=args.transpose)


def do_render(song: dict, base: Path, fmt: str, pdf: bool) -> None:
    if fmt in ("txt", "both"):
        p = base.with_suffix(".txt")
        p.write_text(to_text(song), encoding="utf-8")
        print(f"wrote {p}")
    if fmt in ("html", "both") or pdf:
        p = base.with_suffix(".html")
        p.write_text(to_html(song), encoding="utf-8")
        print(f"wrote {p}")
        if pdf:
            pdf_path = base.with_suffix(".pdf")
            try:
                html_to_pdf(p, pdf_path)
                print(f"wrote {pdf_path}")
            except Exception as e:  # printing is a convenience; the HTML is already there
                print(f"could not make the PDF: {e}", file=sys.stderr)


def add_reader_args(p) -> None:
    p.add_argument("--reader", choices=READERS, default="auto",
                   help="how to read the input: 'text' for tab typed as text, 'staff' for a PDF "
                        "with drawn tab staves (TabView, Power Tab, Guitar Pro...); default: "
                        "tell from the file")
    p.add_argument("--part", type=int, default=1,
                   help="for drawn staves: which tab staff of each system to read, when the "
                        "PDF has several guitar parts (1 = top, the default)")


def add_parse_args(p) -> None:
    add_reader_args(p)
    p.add_argument("--tuning", help="tuning of the input tab, low to high (default: read from "
                                    "the string names on the tab)")
    p.add_argument("--title", help="song title (default: the biggest text in a PDF, or the "
                                   "first line)")


def add_convert_args(p) -> None:
    p.add_argument("--to", dest="target", default="GBE",
                   help="tuning to convert to, low to high (default GBE, the 3-string Loog)")
    p.add_argument("-s", "--simplify", nargs="?", const="chords", default="off",
                   choices=["off", "chords", "max"],
                   help="re-voice chords for the fewest fingers. 'chords' (when the flag is "
                        "given alone) keeps each chord's character, e.g. the 7th of a D7; "
                        "'max' lets 7ths and extensions go for easier shapes")
    p.add_argument("--max-fret", type=int, default=15, help="highest fret to use (default 15)")
    p.add_argument("--max-span", type=int, default=4,
                   help="widest stretch, in frets, within one shape (default 4)")
    p.add_argument("--allow-mute", action="store_true",
                   help="let a simplified chord leave a string unplayed (x)")
    p.add_argument("--no-barre", action="store_true",
                   help="count every fretted string as its own finger (no barres)")
    p.add_argument("--octave", default="auto",
                   help="move the notes by this many octaves (default auto: whatever fits)")
    p.add_argument("--transpose", type=int, default=0, help="change key by N semitones")


def add_render_args(p) -> None:
    p.add_argument("--format", choices=["html", "txt", "both"], default="both",
                   help="printable HTML, plain-text tab, or both (default both)")
    p.add_argument("--pdf", action="store_true",
                   help="also print the HTML to PDF with Edge or Chrome")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="loogtab", description="Convert stringed-instrument tabs between tunings.",
        epilog=f"Tuning presets: {', '.join(sorted(PRESETS))}.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("parse", help="read a PDF or text tab into song JSON")
    p.add_argument("input", type=Path)
    p.add_argument("-o", "--output", type=Path, help="JSON file (default <input>.json)")
    add_parse_args(p)

    p = sub.add_parser("convert", help="convert song JSON to another tuning")
    p.add_argument("input", type=Path)
    p.add_argument("-o", "--output", type=Path, help="JSON file (default <input>_<to>.json)")
    add_convert_args(p)

    p = sub.add_parser("render", help="make printable output from song JSON")
    p.add_argument("input", type=Path)
    p.add_argument("-o", "--output", type=Path,
                   help="output name without extension (default: next to the input)")
    add_render_args(p)

    p = sub.add_parser("run", help="parse, convert and render in one go (keeps the JSON files)")
    p.add_argument("input", type=Path)
    p.add_argument("-d", "--outdir", type=Path, help="folder for the outputs (default: the "
                                                     "input's folder)")
    add_parse_args(p)
    add_convert_args(p)
    add_render_args(p)

    p = sub.add_parser("extract", help="show the text read from a PDF (to check or hand-fix)")
    p.add_argument("input", type=Path)
    p.add_argument("-o", "--output", type=Path)
    add_reader_args(p)

    args = ap.parse_args(argv)
    try:
        if args.cmd == "parse":
            save(do_parse(args), args.output or args.input.with_suffix(".json"))
        elif args.cmd == "convert":
            song = convert_song(load(args.input), args.target, options(args))
            suffix = out_suffix(args)
            save(song, args.output or args.input.with_name(f"{args.input.stem}_{suffix}.json"))
        elif args.cmd == "render":
            base = args.output or args.input.with_suffix("")
            do_render(load(args.input), Path(str(base)), args.format, args.pdf)
        elif args.cmd == "run":
            outdir = args.outdir or args.input.parent
            outdir.mkdir(parents=True, exist_ok=True)
            stem = args.input.stem
            song = do_parse(args)
            save(song, outdir / f"{stem}.json")
            conv = convert_song(song, args.target, options(args))
            suffix = out_suffix(args)
            save(conv, outdir / f"{stem}_{suffix}.json")
            do_render(conv, outdir / f"{stem}_{suffix}", args.format, args.pdf)
        elif args.cmd == "extract":
            lines = read_source(args.input, args.reader, args.part)
            for ln in lines:
                if ln.get("warning"):
                    print(f"note: {ln['text']}", file=sys.stderr)
            text = "\n".join(ln["text"] for ln in lines if not ln.get("warning")) + "\n"
            if args.output:
                args.output.write_text(text, encoding="utf-8")
                print(f"wrote {args.output}")
            else:
                sys.stdout.reconfigure(encoding="utf-8")
                sys.stdout.write(text)
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0
