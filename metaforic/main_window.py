"""The main application window."""

from pathlib import Path

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtPdf import QPdfBookmarkModel
from PySide6.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSpinBox,
    QSplitter,
    QToolBar,
    QTreeView,
)

from metaforic import config
from metaforic.notes import NotesEditor
from metaforic.pdf_viewer import PdfViewer


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(config.APPLICATION)
        self.resize(1500, 900)

        self.viewer = PdfViewer()
        self.notes = NotesEditor()
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.viewer)
        self.splitter.addWidget(self.notes)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        self.setCentralWidget(self.splitter)

        self._build_outline()
        self._build_actions()
        self._build_toolbar()
        self._build_status_bar()

        self.viewer.page_changed.connect(self._on_page_changed)
        self.viewer.page_changed.connect(self.notes.highlight_page)
        self.viewer.scrolled.connect(self._sync_notes)
        self.notes.scrolled.connect(self._sync_viewer)
        # Rewrapping the notes moves their lines, so let the PDF lead.
        self.splitter.splitterMoved.connect(self._sync_notes)
        self._linking = False
        self.viewer.zoom_changed.connect(self._update_zoom_label)
        self._restore_geometry()

    # Construction

    def _build_outline(self) -> None:
        self.outline_model = QPdfBookmarkModel(self)
        self.outline_model.setDocument(self.viewer.document)

        self.outline = QTreeView()
        self.outline.setModel(self.outline_model)
        self.outline.setHeaderHidden(True)
        self.outline.activated.connect(self._on_outline_activated)
        self.outline.clicked.connect(self._on_outline_activated)

        self.outline_dock = QDockWidget("Contents", self)
        self.outline_dock.setObjectName("outline_dock")
        self.outline_dock.setWidget(self.outline)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.outline_dock)

    def _build_actions(self) -> None:
        def action(text, slot, shortcut=None):
            act = QAction(text, self)
            act.triggered.connect(slot)
            if shortcut is not None:
                act.setShortcut(shortcut)
            return act

        v = self.viewer
        self.open_action = action("Open…", self.choose_book, QKeySequence.StandardKey.Open)
        self.prev_action = action("Previous", v.previous_page, Qt.Key.Key_PageUp)
        self.next_action = action("Next", v.next_page, Qt.Key.Key_PageDown)
        self.zoom_in_action = action("Zoom In", v.zoom_in, QKeySequence.StandardKey.ZoomIn)
        self.zoom_out_action = action("Zoom Out", v.zoom_out, QKeySequence.StandardKey.ZoomOut)
        self.actual_size_action = action("Actual Size", v.actual_size, "Ctrl+0")
        self.fit_width_action = action("Fit Width", v.fit_width, "Ctrl+1")
        self.fit_page_action = action("Fit Page", v.fit_page, "Ctrl+2")
        self.add_note_action = action("Note This Page", self.add_note, "Ctrl+N")
        self.add_note_action.setEnabled(False)

        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(self.open_action)

        view_menu = self.menuBar().addMenu("&View")
        for act in (self.zoom_in_action, self.zoom_out_action, self.actual_size_action,
                    self.fit_width_action, self.fit_page_action):
            view_menu.addAction(act)
        view_menu.addSeparator()
        view_menu.addAction(self.outline_dock.toggleViewAction())

        go_menu = self.menuBar().addMenu("&Go")
        go_menu.addAction(self.prev_action)
        go_menu.addAction(self.next_action)

        notes_menu = self.menuBar().addMenu("&Notes")
        notes_menu.addAction(self.add_note_action)

    def _build_toolbar(self) -> None:
        bar = QToolBar("Navigation", self)
        bar.setObjectName("navigation_toolbar")
        bar.setMovable(False)
        self.addToolBar(bar)

        bar.addAction(self.open_action)
        bar.addSeparator()
        bar.addAction(self.prev_action)

        self.page_box = QSpinBox()
        self.page_box.setMinimum(1)
        self.page_box.setKeyboardTracking(False)
        self.page_box.valueChanged.connect(lambda n: self.viewer.go_to(n - 1))
        bar.addWidget(self.page_box)
        self.page_count_label = QLabel(" of 0 ")
        bar.addWidget(self.page_count_label)

        bar.addAction(self.next_action)
        bar.addSeparator()
        bar.addAction(self.zoom_out_action)
        bar.addAction(self.zoom_in_action)
        bar.addAction(self.fit_width_action)
        bar.addAction(self.fit_page_action)
        bar.addSeparator()
        bar.addAction(self.add_note_action)

    def _build_status_bar(self) -> None:
        self.zoom_label = QLabel()
        self.statusBar().addPermanentWidget(self.zoom_label)
        self._update_zoom_label(self.viewer.effective_zoom())

    # Books

    def choose_book(self) -> None:
        start = str(self.viewer.path.parent if self.viewer.path else config.LIBRARY_DIR)
        # No "*.pdf" filter alone: some books in the library have no extension.
        name, _ = QFileDialog.getOpenFileName(
            self, "Open Book", start, "PDF files (*.pdf);;All files (*)"
        )
        if name:
            self.open_book(Path(name))

    def open_book(self, path: Path) -> bool:
        self._save_position()
        error = self.viewer.load(path)
        if error:
            QMessageBox.warning(self, "Could not open book", f"{path.name}\n\n{error}")
            return False

        config.remember_book(path)
        self.setWindowTitle(f"{self.viewer.title()} — {config.APPLICATION}")
        self.page_box.setMaximum(self.viewer.page_count)
        self.page_count_label.setText(f" of {self.viewer.page_count} ")
        self.outline.expandToDepth(0)
        self.outline_dock.setVisible(self.outline_model.rowCount() > 0)
        self.notes.load(config.notes_path(path), self.viewer.page_count)
        self.add_note_action.setEnabled(True)
        self.viewer.go_to(config.last_page(path))
        self._on_page_changed(self.viewer.current_page)
        self.notes.highlight_page(self.viewer.current_page)
        self._sync_notes()
        return True

    def add_note(self) -> None:
        self.notes.add_note(self.viewer.current_page)
        # The new marker moved the anchors; realign, then let the cursor show.
        self.notes.highlight_page(self.viewer.current_page)
        self._sync_notes()
        self.notes.ensureCursorVisible()

    # Scroll linking

    def _sync_notes(self, *_) -> None:
        self._link(lambda: self.notes.set_position(self.viewer.position()))

    def _sync_viewer(self, position: float) -> None:
        self._link(lambda: self.viewer.set_position(position))

    def _link(self, move) -> None:
        # One side follows the other; never let the follower echo back.
        if self._linking:
            return
        self._linking = True
        try:
            move()
        finally:
            self._linking = False

    # Slots

    def _on_page_changed(self, page: int) -> None:
        self.page_box.blockSignals(True)
        self.page_box.setValue(page + 1)
        self.page_box.blockSignals(False)
        self.prev_action.setEnabled(page > 0)
        self.next_action.setEnabled(page < self.viewer.page_count - 1)

    def _on_outline_activated(self, index: QModelIndex) -> None:
        page = index.data(int(QPdfBookmarkModel.Role.Page))
        if page is not None:
            self.viewer.go_to(page)

    def _update_zoom_label(self, factor: float) -> None:
        self.zoom_label.setText(f"{factor:.0%}")

    # Persistence

    def _save_position(self) -> None:
        if self.viewer.path is not None:
            config.remember_page(self.viewer.path, self.viewer.current_page)

    def _restore_geometry(self) -> None:
        s = config.settings()
        if geometry := s.value("window/geometry"):
            self.restoreGeometry(geometry)
        if state := s.value("window/state"):
            self.restoreState(state)
        if splitter := s.value("window/splitter"):
            self.splitter.restoreState(splitter)

    def closeEvent(self, event) -> None:
        self._save_position()
        self.notes.save()
        s = config.settings()
        s.setValue("window/splitter", self.splitter.saveState())
        s.setValue("window/geometry", self.saveGeometry())
        s.setValue("window/state", self.saveState())
        super().closeEvent(event)
