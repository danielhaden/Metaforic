# Metaforic

A desktop reader, translator and learning tool for German texts, built with
PySide6.

Right now it is a PDF reader: continuous scrolling, page navigation, zoom and
fit modes, a contents sidebar for PDFs that carry an outline, and it reopens
the last book at the page you left it.

Drag across the page to select text, double-click to select a word, and
shift-click to extend; **Edit → Copy** (Ctrl+C) copies it. The text comes from
macOS's own text recognition (Vision, set to German), not the PDF's embedded
text layer, which on older scans loses umlauts. Pages are read in the
background as you reach them and cached in
`~/Library/Application Support/Metaforic/text/`, so each is read only once.
Copied text is reflowed: lines join into running text, words hyphenated across
a line break are rejoined, and indented or spaced lines start new paragraphs.

Rest the pointer on a German word for about half a second and a card shows
its English translations from the offline Ding dictionary (TU Chemnitz).
Inflected words are traced back to forms Ding lists ("gegenseitigen" →
gegenseitig, "aufzusteigen" → aufsteigen), compounds Ding doesn't have fall
back to their last part, and a word hyphenated across a line is looked up
whole. Esc or moving away hides the card.

Ding is GPL and isn't bundled. Download `de-en.txt.gz` from
<https://ftp.tu-chemnitz.de/pub/Local/urz/ding/de-en-devel/> into
`~/Library/Application Support/Metaforic/dictionaries/`; Metaforic indexes it
on the next launch (about a second), or run
`.venv/bin/python -m metaforic.dictionary build`.

On the left, the ☰ menu holds **Library** (Ctrl+Shift+L), a folder tree of the
PDFs in `~/study`, where project folders will live (it's made on first run if
missing); click a book to switch to it. **File → Choose Library Folder…** or the
**…** button picks a different folder. Books are recognised by content, so PDFs without a
`.pdf` extension are listed too. Right-click in the tree for **New Folder**
(inside the folder clicked, beside the book clicked, or at the top) and
**Rename Folder**. Books themselves aren't renamed there, since their notes and
glossary are kept under their file names, and the folder holding the open book
keeps its name while it's open.

The ☰ menu's **Glossary** (Ctrl+Shift+G) is the open book's own table of German
terms and English renderings. Double-click a cell to edit either side, **+**
adds a row, **−** or Delete removes the selected ones, the filter searches
both columns, and double-clicking a page number turns to that page.
Right-click a word on the page and choose **Add … to Glossary** to add it in
its dictionary form with Ding's first sense as a starting translation
("Leibe" → Leib, body); with a short phrase selected, the phrase is offered
too. Each glossary is a tab-separated file in
`~/Library/Application Support/Metaforic/glossaries/`, so it opens in a
spreadsheet as well.

To the right of the PDF is a notes margin. Each note is pinned to a point on
a page and moves with it as you scroll, like a comment in the margin of a
ledger. Double-click in the margin beside any line to start a note there, or
press Ctrl+N (**Notes → Add Note**) to add one at the pointer. Notes too close
together to fit stack downward, with a leader line back to their point.
Clearing a note's text, or **Delete Note** in its context menu, removes it.
Scrolling over the margin scrolls the pages.

Notes save automatically to one plain text file per book in
`~/Library/Application Support/Metaforic/notes/<book file name>.txt`. Each note
starts with a marker line giving its page and how far down the page it sits:

```
--- p. 21, 45.0% ---
Urphänomene: the ordering comes before the measuring.
```

## Setup

Needs Python 3.12+ and macOS (for text recognition).

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
```

## Run

```bash
.venv/bin/python -m metaforic            # reopens the last book
.venv/bin/python -m metaforic path/to.pdf
```

On first launch it opens `~/biblio/Projektive Geometrie - Louis Locher-Ernst.pdf`.

## Test

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest
```

## Layout

- `metaforic/app.py`: entry point
- `metaforic/main_window.py`: window, menus, toolbar, contents sidebar
- `metaforic/pdf_viewer.py`: the PDF pane (`QPdfView` subclass)
- `metaforic/glossary.py`, `glossary_panel.py`: the per-book glossary and its table
- `metaforic/library.py`: the library folder tree
- `metaforic/ocr.py`: German text recognition with Apple Vision
- `metaforic/text_layer.py`: background reading, caching, and reflowing copied text
- `metaforic/dictionary.py`: the Ding index and word lookups
- `metaforic/lookup_card.py`: the hover card
- `metaforic/margin.py`: the notes margin and its note cards
- `metaforic/notes.py`: the notes file format
- `metaforic/config.py`: library paths and saved settings
