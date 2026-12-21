"""A reader: one book's pages with its notes margin beside them.

The window has two: the main one, and one that opens beside it for reading
a second book alongside, such as a translation.
"""

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from metaforic import config
from metaforic.highlights import Highlights
from metaforic.margin import NotesMargin
from metaforic.pdf_viewer import PdfViewer
from metaforic.project import Storage, storage_for
from metaforic.typeset import is_markdown, typeset

REMEMBER_DELAY_MS = 800  # how long after the last scroll the place is saved


class ReaderPane(QWidget):
    activated = Signal()  # clicked or focused: the window's commands act on it
    close_requested = Signal()
    notes_toggled = Signal(bool)  # the notes margin shown or hidden

    def __init__(self, name: str, closable: bool = False, parent=None):
        super().__init__(parent)
        self.name = name  # "main", "beside" or "third", for remembering its settings
        self.viewer = PdfViewer()
        self.notes = NotesMargin(self.viewer)
        self.notes.hide_requested.connect(lambda: self.set_notes_visible(False))
        self.viewer.menu_extensions.append(self._notes_menu)
        self.storage: Storage | None = None  # where the open book's files are

        # The place is saved as it changes, not only when the book is closed,
        # so it survives the app being stopped. The timer runs while there's a
        # change to save.
        self._remember_timer = QTimer(self)
        self._remember_timer.setSingleShot(True)
        self._remember_timer.setInterval(REMEMBER_DELAY_MS)
        self._remember_timer.timeout.connect(self._remember)
        self.viewer.moved.connect(self._remember_timer.start)

        self.title = QLabel()
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.header = QFrame()
        self.header.setFixedHeight(26)  # the same with or without a close button
        header = QHBoxLayout(self.header)
        header.setContentsMargins(8, 2, 2, 2)
        header.addWidget(self.title, 1)
        if closable:
            close = QToolButton()
            close.setText("✕")
            close.setToolTip("Close this book")
            close.setAutoRaise(True)
            close.clicked.connect(self.close_requested)
            header.addWidget(close)
        self.header.hide()  # shown while two books are open

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.viewer)
        self.splitter.addWidget(self.notes)
        self.splitter.setStretchFactor(0, 2)
        self.splitter.setStretchFactor(1, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.header)
        layout.addWidget(self.splitter, 1)

        for widget in (self.viewer, self.viewer.viewport(), self.notes):
            widget.installEventFilter(self)
        visible = config.settings().value(f"reader/{name}_notes", True, type=bool)
        self.notes.setVisible(visible)

    # The notes margin can be hidden, for more room for the pages.

    @property
    def notes_visible(self) -> bool:
        return not self.notes.isHidden()

    def set_notes_visible(self, visible: bool) -> None:
        if visible == self.notes_visible:
            return
        if not visible:
            self.notes.save()
        self.notes.setVisible(visible)
        config.settings().setValue(f"reader/{self.name}_notes", visible)
        self.notes_toggled.emit(visible)

    def _notes_menu(self, menu, pos) -> None:
        if self.notes_visible:
            menu.addAction("Hide Notes Margin", lambda: self.set_notes_visible(False))
        else:
            menu.addAction("Show Notes Margin", lambda: self.set_notes_visible(True))

    @property
    def path(self) -> Path | None:
        return self.viewer.path

    @property
    def book_id(self) -> str:
        return self.storage.book_id if self.storage is not None else ""

    @property
    def project(self):
        return self.storage.project if self.storage is not None else None

    def open(self, path: Path) -> str | None:
        """Open a book with its notes; an error message, or None."""
        self.save()
        storage = storage_for(path)
        pages = None
        if is_markdown(path):
            try:
                typeset(path, storage.pages, storage.text_cache)
            except UnicodeDecodeError:
                return "The file isn't plain UTF-8 text."
            except OSError as problem:
                return f"The file could not be opened: {problem.strerror or problem}"
            pages = storage.pages
        error = self.viewer.load(path, storage.text_cache, pages)
        if error:
            return error
        self.storage = storage
        self.viewer.set_highlights(Highlights(storage.highlights))
        self.notes.load(storage.notes)
        # The file's name: a translation's PDF often carries the original's title.
        self.title.setText(path.stem)
        self.title.setToolTip(str(path))
        self.viewer.show_view(config.last_view(path))
        return None

    def save(self) -> None:
        if self._remember_timer.isActive():
            self._remember()
        self.notes.save()

    def _remember(self) -> None:
        self._remember_timer.stop()
        if self.viewer.path is not None:
            config.remember_view(self.viewer.path, self.viewer.view())

    def close_book(self) -> None:
        self.save()
        self.viewer.text_layer.close()

    def set_active(self, active: bool) -> None:
        """Mark the pane the window's commands act on, when there are two."""
        self.title.setStyleSheet("font-weight: bold;" if active else "color: palette(mid);")

    def default_split(self) -> None:
        total = sum(self.splitter.sizes())
        self.splitter.setSizes([total * 2 // 3, total - total * 2 // 3])

    # The middle of the visible pages, which following another book lines up.

    def middle_position(self) -> float:
        bar = self.viewer.verticalScrollBar()
        return self.viewer.position_at(bar.value() + self.viewer.viewport().height() / 2)

    def show_position_at(self, position: float, viewport_y: float) -> None:
        """Scroll so a point in the book sits at viewport_y."""
        bar = self.viewer.verticalScrollBar()
        bar.setValue(round(self.viewer.y_for(position) - viewport_y))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.FocusIn):
            self.activated.emit()
        return False
