"""The notes margin: note cards beside the PDF, each pinned to a point in it.

The margin has no scroll position of its own. It reads the PDF's, so a note
stays level with the line it was written against as the pages move. When
notes are too close together to fit, later cards are pushed down and a
leader line runs back to the point they belong to.
"""

from bisect import bisect_right
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QPoint, QTimer, Qt, Signal
from PySide6.QtGui import QCursor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QMenu, QTextEdit, QWidget

from metaforic.notes import Note, format_notes, parse_notes
from metaforic.pdf_viewer import PdfViewer

GUTTER = 14  # left strip for the anchor ticks
PAD = 8  # right padding, and the least gap between stacked cards
NEW_NOTE_OFFSET = 24  # Ctrl+N without a pointer: this far below the view's top
AUTOSAVE_MS = 1000


class NoteCard(QTextEdit):
    """One note: plain text that grows to fit instead of scrolling."""

    edited = Signal()
    delete_requested = Signal()
    hide_margin_requested = Signal()

    def __init__(self, note: Note, parent: QWidget):
        super().__init__(parent)
        self.note = note
        self.setAcceptRichText(False)
        self.setPlainText(note.text)
        self.setPlaceholderText("Note…")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet(
            "NoteCard { background: palette(base); border: 1px solid palette(mid);"
            " border-radius: 4px; }"
            "NoteCard:focus { border: 1px solid palette(highlight); }"
        )
        self.textChanged.connect(self._on_text_changed)

    def fit_height(self) -> None:
        self.document().setTextWidth(self.viewport().width())
        margins = self.contentsMargins()
        height = round(self.document().size().height()) + margins.top() + margins.bottom()
        if height != self.height():
            self.setFixedHeight(height)

    def _on_text_changed(self) -> None:
        self.note.text = self.toPlainText()
        self.edited.emit()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        # Switching to another app shouldn't discard a note not yet begun.
        if event.reason() == Qt.FocusReason.ActiveWindowFocusReason:
            return
        if not self.toPlainText().strip():
            self.delete_requested.emit()

    def wheelEvent(self, event) -> None:
        # Cards never scroll; let the margin pass the wheel to the PDF.
        event.ignore()

    def contextMenuEvent(self, event) -> None:
        menu = self.createStandardContextMenu()
        menu.addSeparator()
        menu.addAction("Delete Note", self.delete_requested.emit)
        menu.addAction("Hide Notes Margin", self.hide_margin_requested.emit)
        menu.exec(event.globalPos())


class NotesMargin(QWidget):
    hide_requested = Signal()

    def __init__(self, viewer: PdfViewer, parent=None):
        super().__init__(parent)
        self.viewer = viewer
        self.path: Path | None = None
        self.cards: list[NoteCard] = []
        self._dirty = False
        self._hover_y: int | None = None
        # (anchor y, card top) per card, in margin coordinates, for painting.
        self._leaders: list[tuple[float, float]] = []
        self.setMouseTracking(True)
        self.setMinimumWidth(160)
        self.setToolTip("Double-click beside a line to add a note")

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(AUTOSAVE_MS)
        self._save_timer.timeout.connect(self.save)

        bar = viewer.verticalScrollBar()
        bar.valueChanged.connect(self.relayout)
        # Zooming and resizing reflow the pages, which changes the range.
        bar.rangeChanged.connect(self.relayout)
        viewer.zoom_changed.connect(self.relayout)

    # Files

    def load(self, path: Path) -> None:
        self.save()
        for card in self.cards:
            card.deleteLater()
        self.cards = []
        self.path = path
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        for note in parse_notes(text):
            self._add_card(note)
        self._dirty = False
        self.relayout()

    def save(self) -> None:
        self._save_timer.stop()
        if self.path is None or not self._dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        text = format_notes([card.note for card in self.cards])
        self.path.write_text(text, encoding="utf-8")
        self._dirty = False

    # Notes

    def add_note_at(self, y: int) -> NoteCard:
        """Start a note pinned to the point of the book level with margin `y`."""
        position = self.viewer.position_at(self._scroll_y(y))
        card = self._add_card(Note(position, ""))
        self.relayout()
        card.setFocus()
        return card

    def add_note_here(self) -> NoteCard:
        """At the pointer when it's over the pages or the margin, else near the top."""
        viewport = self.viewer.viewport()
        pointer = QCursor.pos()
        over_margin = self.rect().contains(self.mapFromGlobal(pointer))
        over_pages = viewport.rect().contains(viewport.mapFromGlobal(pointer))
        if over_margin or over_pages:
            y = self.mapFromGlobal(pointer).y()
        else:
            y = self._viewport_top() + NEW_NOTE_OFFSET
        return self.add_note_at(y)

    def _add_card(self, note: Note) -> NoteCard:
        card = NoteCard(note, self)
        card.edited.connect(self._on_edited)
        card.delete_requested.connect(lambda: self._remove(card))
        card.hide_margin_requested.connect(self.hide_requested)
        positions = [c.note.position for c in self.cards]
        self.cards.insert(bisect_right(positions, note.position), card)
        card.show()
        return card

    def _remove(self, card: NoteCard) -> None:
        if card not in self.cards:
            return
        self.cards.remove(card)
        card.deleteLater()
        self._on_edited()

    def _on_edited(self) -> None:
        self._dirty = True
        self._save_timer.start()
        self.relayout()

    # Layout

    def _viewport_top(self) -> int:
        """Margin y level with the top of the PDF's visible area."""
        origin = self.viewer.viewport().mapToGlobal(QPoint(0, 0))
        return self.mapFromGlobal(origin).y()

    def _scroll_y(self, margin_y: float) -> float:
        return self.viewer.verticalScrollBar().value() + margin_y - self._viewport_top()

    def _margin_y(self, scroll_y: float) -> float:
        return scroll_y - self.viewer.verticalScrollBar().value() + self._viewport_top()

    def relayout(self, *_) -> None:
        width = max(self.width() - GUTTER - PAD, 40)
        bottom = float("-inf")
        self._leaders = []
        for card in self.cards:
            if card.width() != width:
                card.setFixedWidth(width)
            card.fit_height()
            anchor = self._margin_y(self.viewer.y_for(card.note.position))
            top = max(anchor, bottom + PAD)
            card.move(GUTTER, round(top))
            bottom = top + card.height()
            self._leaders.append((anchor, top))
        self.update()

    # Events

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        palette = self.palette()
        painter.fillRect(self.rect(), palette.color(QPalette.ColorRole.Window))

        x = GUTTER - 5
        painter.setPen(QPen(palette.color(QPalette.ColorRole.Highlight), 1.5))
        for anchor, top in self._leaders:
            painter.drawLine(0, round(anchor), x, round(anchor))
            if top - anchor > 1:
                elbow = round(top) + 10
                painter.drawLine(x, round(anchor), x, elbow)
                painter.drawLine(x, elbow, GUTTER, elbow)

        if self._hover_y is not None:
            pen = QPen(palette.color(QPalette.ColorRole.Mid), 1, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawLine(0, self._hover_y, self.width(), self._hover_y)

        if not self.cards and self.path is not None:
            painter.setPen(palette.color(QPalette.ColorRole.PlaceholderText))
            painter.drawText(
                self.rect().adjusted(GUTTER, self._viewport_top() + 12, -PAD, 0),
                Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter
                | Qt.TextFlag.TextWordWrap,
                "Double-click beside a line to add a note.",
            )

    def mouseMoveEvent(self, event) -> None:
        self._hover_y = round(event.position().y())
        self.update()

    def leaveEvent(self, event) -> None:
        self._hover_y = None
        self.update()

    def context_menu(self, y: int) -> QMenu:
        """The right-click menu for a point in the margin."""
        menu = QMenu(self)
        if self.path is not None:
            menu.addAction("Add Note Here", lambda: self.add_note_at(y))
        menu.addAction("Hide Notes Margin", self.hide_requested.emit)
        return menu

    def contextMenuEvent(self, event) -> None:
        self.context_menu(event.pos().y()).exec(event.globalPos())

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.path is not None:
            self.add_note_at(round(event.position().y()))

    def wheelEvent(self, event) -> None:
        QCoreApplication.sendEvent(self.viewer.viewport(), event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.relayout()
