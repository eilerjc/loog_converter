# loogtab: convert tabs to another tuning

Converts stringed-instrument tablature from one tuning to another. For example, it turns a 3-string
cigar box guitar tab in **GDG** into a tab for a 3-string **Loog** in **GBE**. The output is a
printable page with chord diagrams (strings, frets, finger numbers) and finger numbers on the tab.

## Setup

```
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e .
```

This installs the `loogtab` command into the venv. `python -m loogtab` works the same way, and
also runs without installing if you install only `requirements.txt`. Python 3.10 or later.

Printing to PDF uses Edge or Chrome, if one is installed. Without one, open the HTML file and
print it.

## One step

```
.venv\Scripts\python -m loogtab run song.pdf --simplify --pdf -d out
```

This writes `out\song.json` (the parsed original), `out\song_GBE_simple.json` (the converted
song) and the printable `out\song_GBE_simple.html`, `.txt` and `.pdf`.

## Three steps, through JSON

```
python -m loogtab parse   song.pdf               -o song.json          # source tuning read from the tab
python -m loogtab convert song.json --to GBE -s  -o song_GBE.json
python -m loogtab render  song_GBE.json --pdf                          # song_GBE.html/.txt/.pdf
```

You can hand-edit a JSON file between the steps, for example to fix a misread note or to change
a fingering, and then re-run the next step. `render` also works on the parsed original. The
format is described at the top of [loogtab/parse.py](loogtab/parse.py).

`python -m loogtab extract song.pdf` shows the text read from a PDF. If a PDF parses badly,
save that text, fix it, and run the `.txt` file instead.

## Two kinds of PDF

- **Typed tab**: the tab is text, such as `G |--0--2--|`, as in most free tab sites' PDFs.
- **Drawn staves**: notation programs (TabView, Power Tab, Guitar Pro and others) draw the
  strings as lines and set the fret numbers on them, usually under a staff of notation. These
  are rebuilt as typed tab first (see `extract`), then read the same way.

The kind is detected from the file. `--reader text` or `--reader staff` on `parse`, `run` or
`extract` forces one. Details for drawn staves:

- A system with several tab staves (rhythm and lead guitar, say) gives one part: the top one
  by default. `--part 2` reads the next one down, and so on. Systems without that part are left
  out. The output says how many systems had more than one part.
- Grey fret numbers are tied notes still ringing, so they are not played again.
- Chord names above a system are attached to the notes under them. Section names and other
  text between systems are kept; page headers, footers and chord-diagram charts are not.
- These PDFs rarely name the strings. A tab with 6 unnamed strings is read in standard tuning
  (E A D G B E), and the output says so; use `--tuning` if the song is tuned otherwise.

## Conversion modes

| option | what you get |
|---|---|
| *(none)* | The same notes. The whole song moves by octaves if that fits the new instrument better (GDG to GBE moves it up one octave). |
| `-s` / `--simplify` | Every chord column is re-voiced as the shape with the fewest fingers that still has the chord's essential notes (root, 3rd, 7th). A barre counts as one finger. Each chord keeps one shape throughout where possible. Single melody notes keep their pitch. |
| `--simplify max` | Like `--simplify`, but 7ths and extensions may go too. D7, for example, becomes a plain D shape. |

Other options:

- `--to` sets the target tuning, low string to high: `GBE`, `"D G B E"`, `"G3 B3 E4"`, `a-e-a`,
  or a preset (`gdg dad gbe loog dgbe standard ukulele` and others). Names may be separated by
  spaces, commas or dashes, in any case. Lowercase names run together (`aea`) work only without a
  `b`: in `ebe` the `b` could be a flat or the note B, so write `e b e` or `eb e`. Without octave
  numbers, the lowest string is placed between E3 and D#4 and each next string goes to the first
  matching note above it.
- `--tuning` on `parse`/`run` sets the source tuning, if the tab doesn't name its strings (6 unnamed strings are read as standard tuning).
- `--max-fret` (default 15) is the highest fret to use. Notes above it move down an octave, and the output says how many moved.
- `--max-span` sets the widest finger stretch, in frets.
- `--allow-mute` lets a chord leave a string unplayed.
- `--no-barre` treats each fretted note as its own finger.
- `--transpose N` changes key by N semitones. Chord names are renamed to match.

## How it works

- **parse**: reads text from the PDF on a monospace character grid, so tab columns stay exactly
  aligned. For drawn staves, [loogtab/staffpdf.py](loogtab/staffpdf.py) rebuilds each staff as
  typed tab first. It finds the tab blocks, the note columns ("events"), the chord names above them,
  and the lyrics below.
- **convert**: lists candidate shapes for each event on the new strings, each with a difficulty
  cost (fingers, stretch, position, missing chord tones). It then picks the cheapest path
  through the song, counting hand movement between shapes. A second pass prefers reusing each
  chord's usual shape.
- **render**: re-lays the tab with the new string names. Columns widen where a fret becomes
  two digits. Finger numbers come from a one-finger-per-fret hand position.

## Tests

```
python -m unittest discover -s tests -t .
```

Coverage (install with `pip install -e .[dev]` first; settings are in `pyproject.toml`):

```
python -m coverage run -m unittest discover -s tests -t .
python -m coverage report
```

GitHub runs the tests on every push (`.github/workflows/tests.yml`). The sample PDF is not in the
repository, so the tests that need it are skipped there.
