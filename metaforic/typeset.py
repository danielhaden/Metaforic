"""Markdown books, laid out as pages.

Notes, links, selection, and word lookup all work in pages and word positions,
so a Markdown file is typeset as a PDF and read like any other book. The words
and where they fell come straight from the layout, so nothing needs
recognising. Both are kept with the book's other rebuildable files, and made
again when the Markdown has changed.
"""

import hashlib
import os
import re
from pathlib import Path

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, QUrl
from PySide6.QtGui import (
    QFont,
    QGuiApplication,
    QPageSize,
    QPainter,
    QPdfWriter,
    QTextBlockFormat,
    QTextCursor,
    QTextDocument,
    QTextTable,
)

from metaforic.ocr import Word
from metaforic.text_layer import cached_source, save_words

SUFFIXES = {".md", ".markdown"}
LAYOUT_VERSION = 1  # raise when the look changes, so books are laid out again

PAGE = QSizeF(432, 648)  # points: 6 × 9 inches, a common book size
MARGIN = 54
FONTS = ["Charter", "Georgia", "Times New Roman"]
FONT_SIZE = 11
LINE_HEIGHT = 135  # percent
PARAGRAPH_GAP = 8
LIST_INDENT = 18
RESOLUTION = 1200
SCALE = RESOLUTION / 72  # layout units in a point


def is_markdown(path: Path) -> bool:
    return path.suffix.lower() in SUFFIXES


def typeset(book: Path, pages: Path, text_cache: Path) -> None:
    """Lay the book out as a PDF at `pages`, with its words in `text_cache`,
    unless that's been done since the book last changed.

    Raises OSError or UnicodeDecodeError when the book can't be read.
    """
    raw = book.read_bytes()
    source = f"{LAYOUT_VERSION}:{hashlib.sha256(raw).hexdigest()}"
    if pages.is_file() and cached_source(text_cache) == source:
        return
    text = raw.decode("utf-8-sig")
    pages.parent.mkdir(parents=True, exist_ok=True)
    # Written aside and moved into place, since the other pane may have the
    # old pages open.
    partial = pages.with_suffix(".partial")
    words = _write_pdf(text, book, partial)
    os.replace(partial, pages)
    save_words(text_cache, words, engine="markdown", source=source)


def _write_pdf(text: str, book: Path, path: Path) -> dict[int, list[Word]]:
    writer = QPdfWriter(str(path))
    writer.setResolution(RESOLUTION)
    writer.setPageSize(QPageSize(PAGE, QPageSize.Unit.Point))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))
    writer.setTitle(book.stem)

    document = _layout(text, book, writer)
    page = document.pageSize()
    painter = QPainter()
    if not painter.begin(writer):
        raise OSError(f"Could not write {path.name}")
    for number in range(document.pageCount()):
        if number:
            writer.newPage()
        painter.save()
        painter.translate(0, -number * page.height())
        document.drawContents(
            painter, QRectF(0, number * page.height(), page.width(), page.height()))
        painter.restore()
    painter.end()
    return _words(document)


def _layout(text: str, book: Path, writer: QPdfWriter) -> QTextDocument:
    document = QTextDocument()
    document.documentLayout().setPaintDevice(writer)
    font = QFont(FONTS)
    font.setPointSizeF(FONT_SIZE)
    document.setDefaultFont(font)
    document.setBaseUrl(QUrl.fromLocalFile(f"{book.parent}/"))  # for its pictures
    features = QTextDocument.MarkdownFeature
    document.setMarkdown(text, features.MarkdownDialectGitHub | features.MarkdownNoHTML)
    # Spacing is given in screen pixels, which the layout scales up itself; the
    # page size, below, is in the writer's own dots.
    point = QGuiApplication.primaryScreen().logicalDotsPerInchY() / 72
    document.setIndentWidth(LIST_INDENT * point)
    document.setDocumentMargin(MARGIN * point)

    cursor = QTextCursor(document)
    block = document.begin()
    while block.isValid():
        cursor.setPosition(block.position())
        fmt = block.blockFormat()
        gap = PARAGRAPH_GAP * point
        if cursor.currentTable() is not None:
            fmt.setTopMargin(0)
            fmt.setBottomMargin(0)
        else:
            heading = fmt.headingLevel()
            fmt.setTopMargin(gap * 2 if heading and block != document.begin() else 0)
            more_list = block.textList() and block.next().textList()
            fmt.setBottomMargin(gap / 2 if more_list else gap)
            quoted = fmt.intProperty(QTextBlockFormat.Property.BlockQuoteLevel)
            fmt.setLeftMargin(quoted * LIST_INDENT * SCALE)  # unlike the rest, not scaled up
            fmt.setRightMargin(0)
        fmt.setLineHeight(LINE_HEIGHT, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cursor.setBlockFormat(fmt)
        block = block.next()
    for frame in document.rootFrame().childFrames():
        if isinstance(frame, QTextTable):
            fmt = frame.format()
            fmt.setCellPadding(4 * point)
            fmt.setBorder(0.5 * point)
            frame.setFormat(fmt)

    document.setPageSize(PAGE * SCALE)
    return document


def _words(document: QTextDocument) -> dict[int, list[Word]]:
    """Every page's words, placed in page points; a page without any is empty."""
    height = document.pageSize().height()
    pages: dict[int, list[Word]] = {n: [] for n in range(document.pageCount())}
    lines = dict.fromkeys(pages, 0)
    block = document.begin()
    while block.isValid():
        layout, text = block.layout(), block.text()
        origin = document.documentLayout().blockBoundingRect(block).topLeft()
        for number in range(layout.lineCount()):
            line = layout.lineAt(number)
            found = list(re.finditer(r"[^\s￼]+",
                                     text[line.textStart():line.textStart() + line.textLength()]))
            if not found:
                continue
            top = origin.y() + line.y()
            page = min(int((top + line.ascent() / 2) // height), len(pages) - 1)
            top -= page * height
            for match in found:
                x0, x1 = (origin.x() + _x(line, line.textStart() + at) for at in match.span())
                rect = (x0, top, x1, top + line.ascent() + line.descent())
                pages[page].append(
                    Word(match.group(), tuple(v / SCALE for v in rect), lines[page]))
            lines[page] += 1
        block = block.next()
    return pages


def _x(line, position: int) -> float:
    x = line.cursorToX(position)
    return x[0] if isinstance(x, tuple) else x  # PySide returns (x, position)
