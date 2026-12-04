"""The notes buffer: one plain text file per book, divided into page sections.

A section starts with a marker line such as ``--- p. 21 ---`` (pages are
1-based in the file, 0-based everywhere in code). Text before the first
marker belongs to no page.
"""

import re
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

    # The page of the section the cursor moved into, when the user moves it.
    page_requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        # Leaves room below the last line, so late sections can scroll up.
        self.setCenterOnScroll(True)
        self.setPlaceholderText("Notes for this book. Ctrl+N starts a note for the current page.")
        self.setEnabled(False)
        self.path: Path | None = None

        # Set while the editor moves itself, so programmatic moves don't
        # bounce back to the PDF.
        self._syncing = False
        self._cursor_page: int | None = None

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(AUTOSAVE_MS)
        self._save_timer.timeout.connect(self.save)
        self.textChanged.connect(self._on_text_changed)
        self.cursorPositionChanged.connect(self._on_cursor_moved)

    # Files

    def load(self, path: Path) -> None:
        self.save()
        self.path = path
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        self._syncing = True
        self.setPlainText(text)
        self.document().setModified(False)
        self._syncing = False
        self._cursor_page = self.section_page(self.textCursor().block())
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

    def show_page(self, page: int) -> None:
        """Scroll so the section for `page` (or the nearest before it) is on top."""
        block = self.marker_for(page)
        self._highlight(block)
        if block is None:
            return
        # QPlainTextEdit's scroll bar counts visual lines from the top.
        self.verticalScrollBar().setValue(block.firstLineNumber())

    def _highlight(self, marker: QTextBlock | None) -> None:
        """Mark the section that matches the page shown in the PDF."""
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
        self._cursor_page = self.section_page(block)
        self.show_page(self._cursor_page)
        self.setFocus()

    # Slots

    def _on_text_changed(self) -> None:
        # save() skips unmodified documents, so loading a file costs nothing.
        if self.path is not None:
            self._save_timer.start()

    def _on_cursor_moved(self) -> None:
        if self._syncing:
            return
        page = self.section_page(self.textCursor().block())
        if page is not None and page != self._cursor_page:
            self.page_requested.emit(page)
        self._cursor_page = page
