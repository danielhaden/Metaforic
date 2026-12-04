# Metaforic

A desktop reader, translator and learning tool for German texts, built with
PySide6.

Right now it is a PDF reader: continuous scrolling, page navigation, zoom and
fit modes, a contents sidebar for PDFs that carry an outline, and it reopens
the last book at the page you left it.

To the right of the PDF is a notes buffer: one plain text file per book, kept
in `~/Library/Application Support/Metaforic/notes/<book file name>.txt`. Lines
like `--- p. 21 ---` start a page's section. The two panes scroll together in
both directions: a marker reaches the top of the notes when its page's top
reaches the top of the PDF, and positions in between are interpolated. The
marker for the page on screen (or the nearest one before it) is highlighted.
**Notes → Note This Page** (Ctrl+N) jumps to the current page's section,
creating it in page order if it doesn't exist. Notes save automatically.

## Setup

Needs Python 3.12+.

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
- `metaforic/notes.py`: the notes buffer and its page sections
- `metaforic/config.py`: library paths and saved settings
