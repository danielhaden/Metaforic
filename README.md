# Metaforic

A desktop reader, translator and learning tool for German texts, built with
PySide6.

Right now it is a PDF reader: continuous scrolling, page navigation, zoom and
fit modes, a contents sidebar for PDFs that carry an outline, and it reopens
the last book at the page you left it.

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
- `metaforic/config.py`: library paths and saved settings
