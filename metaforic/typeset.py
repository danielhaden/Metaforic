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
import threading
from itertools import pairwise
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
LAYOUT_VERSION = 2  # raise when the look changes, so books are laid out again

PAGE = QSizeF(432, 648)  # points: 6 × 9 inches, a common book size
MARGIN = 54
FONTS = ["Charter", "Georgia", "Times New Roman"]
FONT_SIZE = 11
LINE_HEIGHT = 135  # percent
PARAGRAPH_GAP = 8
LIST_INDENT = 18
RESOLUTION = 1200
SCALE = RESOLUTION / 72  # layout units in a point


# A line ending in Markdown's hard break, and what can't follow one within a
# paragraph: a blank line, or the start of some other kind of block.
HARD_BREAK = re.compile(r"(?:[ ]{2,}|(?<!\\)(?:\\\\)*\\)$")
QUOTED = re.compile(r"(?:[ ]{0,3}>[ ]?)*")
FENCE = re.compile(r"\s*(`{3,}|~{3,})")
NEW_BLOCK = re.compile(r"\s*(?:$|>|\||#{1,6}(?:\s|$)|[-+*]\s|\d{1,9}[.)]\s|`{3}|~{3}|[-=_*\s]+$)")
LINE_SEPARATOR = "\u2028"


# The reader and the search index can both want a book laid out.
_laying_out = threading.Lock()


def is_markdown(path: Path) -> bool:
    return path.suffix.lower() in SUFFIXES


def typeset(book: Path, pages: Path, text_cache: Path) -> None:
    """Lay the book out as a PDF at `pages`, with its words in `text_cache`,
    unless that's been done since the book last changed.

    Raises OSError or UnicodeDecodeError when the book can't be read.
    """
    with _laying_out:
        _typeset(book, pages, text_cache)


def _typeset(book: Path, pages: Path, text_cache: Path) -> None:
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
    document.setMarkdown(_keep_lines(text), features.MarkdownDialectGitHub | features.MarkdownNoHTML)
    # Spacing is given in screen pixels, which the layout scales up itself; the
    # page size, below, is in the writer's own dots.
    point = QGuiApplication.primaryScreen().logicalDotsPerInchY() / 72
    document.setIndentWidth(LIST_INDENT * point)
    document.setDocumentMargin(MARGIN * point)

    cursor = QTextCursor(document)
    block = document.begin()
    while block.isValid():
        for at in reversed([m.end() for m in re.finditer(f"{LINE_SEPARATOR}(?= )", block.text())]):
            cursor.setPosition(block.position() + at)
            cursor.deleteChar()  # only there for the Markdown parser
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


def _keep_lines(text: str) -> str:
    """The Markdown with its hard line breaks as line separators.

    Qt makes each hard break a new paragraph, which spreads verse out; a
    separator breaks the line and stays inside the paragraph.
    """
    kept: list[str] = []
    fence = ""
    joined = False  # whether the last kept line is waiting for this one
    for line, after in pairwise([*text.splitlines(), ""]):
        if joined:
            line = line[QUOTED.match(line).end():].lstrip()
        mark = FENCE.match(line)
        if mark and (not fence or mark[1].startswith(fence)):
            fence = "" if fence else mark[1]
        hard = HARD_BREAK.search(line)
        breaks = (
            hard and not fence and not mark and line.strip()
            and not re.match(r"(?: {4}|\t|\s*\||[\s>]*#{1,6}\s)", line)
            and not NEW_BLOCK.match(after[QUOTED.match(after).end():])
            and (joined or after[:QUOTED.match(after).end()].count(">")
                 <= line[:QUOTED.match(line).end()].count(">"))
        )
        if breaks:
            # The spaces are for emphasis, which must touch one to start or end
            # beside punctuation. A leading one would show, so _layout drops it.
            opens = re.match(r"[\s>]*[*_]+[^\w\s]", after)
            line = line[:hard.start()] + " " + LINE_SEPARATOR + (" " if opens else "")
        if joined:
            kept[-1] += line
        else:
            kept.append(line)
        joined = bool(breaks)
    return "\n".join(kept)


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
            broken = text[:line.textStart() + line.textLength()].endswith(LINE_SEPARATOR)
            for match in found:
                x0, x1 = (origin.x() + _x(line, line.textStart() + at) for at in match.span())
                rect = (x0, top, x1, top + line.ascent() + line.descent())
                pages[page].append(
                    Word(match.group(), tuple(v / SCALE for v in rect), lines[page],
                         ends=broken and match is found[-1]))
            lines[page] += 1
        block = block.next()
    return pages


def _x(line, position: int) -> float:
    x = line.cursorToX(position)
    return x[0] if isinstance(x, tuple) else x  # PySide returns (x, position)
