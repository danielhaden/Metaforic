"""A reader: one book's pages with its notes margin beside them.

The window has two: the main one, and one that opens beside it for reading
a second book alongside, such as a translation.
"""

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, Signal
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
from metaforic.margin import NotesMargin
from metaforic.pdf_viewer import PdfViewer
from metaforic.project import Storage, storage_for


class ReaderPane(QWidget):
    activated = Signal()  # clicked or focused: the window's commands act on it
    close_requested = Signal()

    def __init__(self, closable: bool = False, parent=None):
        super().__init__(parent)
        self.viewer = PdfViewer()
        self.notes = NotesMargin(self.viewer)
        self.storage: Storage | None = None  # where the open book's files are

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
        error = self.viewer.load(path, storage.text_cache)
        if error:
            return error
        self.storage = storage
        self.notes.load(storage.notes)
        # The file's name: a translation's PDF often carries the original's title.
        self.title.setText(path.stem)
        self.title.setToolTip(str(path))
        self.viewer.go_to(config.last_page(path))
        return None

    def save(self) -> None:
        if self.viewer.path is not None:
            config.remember_page(self.viewer.path, self.viewer.current_page)
        self.notes.save()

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
