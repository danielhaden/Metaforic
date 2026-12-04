"""The notes buffer: one plain text file per book, divided into page sections.

A section starts with a marker line such as ``--- p. 21 ---`` (pages are
1-based in the file, 0-based everywhere in code). Text before the first
marker belongs to no page.

The markers also pin the notes' scroll position to the PDF's: a marker's line
sits at the top when its page's top does, and positions in between are
interpolated, so both panes scroll together.
"""

import re
from bisect import bisect_right
from pathlib import Path

from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QFontDatabase, QPalette, QTextBlock, QTextCursor, QTextFormat
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit

MARKER = re.compile(r"^--- p\. (\d+) ---\s*$")
AUTOSAVE_MS = 1000


def marker_line(page: int) -> str:
    return f"--- p. {page + 1} ---"


def marker_page(block: QTextBlock) -> int | None:
    match = MARKER.match(block.text())
    return int(match.group(1)) - 1 if match else None


class NotesEditor(QPlainTextEdit):
    """Plain text notes whose sections follow the page shown in the PDF."""

    # Reading position in pages, as PdfViewer.scrolled, when the user scrolls.
    scrolled = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        # Leaves room below the last line, so late sections can scroll up.
        self.setCenterOnScroll(True)
        self.setPlaceholderText("Notes for this book. Ctrl+N starts a note for the current page.")
        self.setEnabled(False)
        self.path: Path | None = None
        self.page_count = 0

        # Set while the editor moves itself, so its own scrolling isn't
        # reported as the user's.
        self._syncing = False
        # QPlainTextEdit sets its scroll bar several times per scroll, some
        # repeating the old value, so only a new value counts as a move.
        self._scroll_value = 0

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(AUTOSAVE_MS)
        self._save_timer.timeout.connect(self.save)
        self.textChanged.connect(self._on_text_changed)
        self.verticalScrollBar().valueChanged.connect(self._on_scrolled)

    # Files

    def load(self, path: Path, page_count: int) -> None:
        self.save()
        self.path = path
        self.page_count = page_count
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        self._syncing = True
        self.setPlainText(text)
        self.document().setModified(False)
        self._syncing = False
        self.setEnabled(True)

    def save(self) -> None:
        self._save_timer.stop()
        if self.path is None or not self.document().isModified():
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(self.toPlainText(), encoding="utf-8")
        self.document().setModified(False)

    # Sections

    def section_page(self, block: QTextBlock) -> int | None:
        """The page whose section contains `block`."""
        while block.isValid():
            page = marker_page(block)
            if page is not None:
                return page
            block = block.previous()
        return None

    def marker_for(self, page: int) -> QTextBlock | None:
        """The marker of the last section at or before `page`."""
        best = None
        block = self.document().firstBlock()
        while block.isValid():
            found = marker_page(block)
            if found is not None and found <= page:
                if best is None or found >= marker_page(best):
                    best = block
            block = block.next()
        return best

    def highlight_page(self, page: int) -> None:
        """Mark the section for `page`, or the nearest one before it."""
        marker = self.marker_for(page)
        if marker is None:
            self.setExtraSelections([])
            return
        selection = QTextEdit.ExtraSelection()
        selection.cursor = QTextCursor(marker)
        tint = self.palette().color(QPalette.ColorRole.Highlight)
        tint.setAlpha(60)
        selection.format.setBackground(tint)
        selection.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        self.setExtraSelections([selection])

    def add_note(self, page: int) -> None:
        """Put the cursor in `page`'s section, creating it in page order if needed."""
        doc = self.document()
        block = doc.firstBlock()
        insert_before = None
        while block.isValid():
            found = marker_page(block)
            if found == page:
                self._place_cursor(block.next() if block.next().isValid() else block)
                return
            if found is not None and found > page:
                insert_before = block
                break
            block = block.next()

        cursor = QTextCursor(doc)
        self._syncing = True
        cursor.beginEditBlock()
        if insert_before is not None:
            cursor.setPosition(insert_before.position())
            cursor.insertText(f"{marker_line(page)}\n\n\n")
            cursor.movePosition(QTextCursor.MoveOperation.PreviousBlock, n=2)
        else:
            cursor.movePosition(QTextCursor.MoveOperation.End)
            if doc.toPlainText().strip():
                cursor.insertText("\n" if doc.lastBlock().text() == "" else "\n\n")
            cursor.insertText(f"{marker_line(page)}\n")
        cursor.endEditBlock()
        self._syncing = False
        self._place_cursor(cursor.block())

    def _place_cursor(self, block: QTextBlock) -> None:
        cursor = QTextCursor(block)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        self._syncing = True
        self.setTextCursor(cursor)
        self._syncing = False
        self.setFocus()

    # Scroll position

    def anchors(self) -> tuple[list[float], list[int]]:
        """Matching page positions and line numbers that scroll together.

        The document's start and end bracket the markers. A marker out of page
        order is skipped, since it can't sit between its neighbours.
        """
        pages, lines = [0.0], [0]
        block = self.document().firstBlock()
        while block.isValid():
            page = marker_page(block)
            if page is not None and page < self.page_count:
                # QPlainTextEdit's scroll bar counts visual lines from the top.
                line = block.firstLineNumber()
                if page == 0 or line == 0:
                    pages[0], lines[0] = max(pages[0], page), max(lines[0], line)
                elif page > pages[-1] and line > lines[-1]:
                    pages.append(page)
                    lines.append(line)
            block = block.next()
        last = self.document().lastBlock()
        end_line = last.firstLineNumber() + last.lineCount()
        if self.page_count > pages[-1] and end_line > lines[-1]:
            pages.append(self.page_count)
            lines.append(end_line)
        return pages, lines

    def position(self) -> float:
        pages, lines = self.anchors()
        return _interpolate(self.verticalScrollBar().value(), lines, pages)

    def set_position(self, position: float) -> None:
        pages, lines = self.anchors()
        self._syncing = True
        self.verticalScrollBar().setValue(round(_interpolate(position, pages, lines)))
        self._syncing = False

    # Slots

    def _on_text_changed(self) -> None:
        # save() skips unmodified documents, so loading a file costs nothing.
        if self.path is not None:
            self._save_timer.start()

    def _on_scrolled(self, value: int) -> None:
        if value == self._scroll_value:
            return
        self._scroll_value = value
        if not self._syncing:
            self.scrolled.emit(self.position())


def _interpolate(x: float, xs: list, ys: list) -> float:
    """Piecewise-linear map through the points (xs[i], ys[i]); xs ascending."""
    if len(xs) < 2:
        return float(ys[0])
    i = min(max(bisect_right(xs, x) - 1, 0), len(xs) - 2)
    fraction = min(max((x - xs[i]) / (xs[i + 1] - xs[i]), 0.0), 1.0)
    return ys[i] + fraction * (ys[i + 1] - ys[i])
