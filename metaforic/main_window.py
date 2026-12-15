"""The main application window."""

from pathlib import Path

from PySide6.QtCore import QModelIndex, Qt, QThread, QTimer
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtPdf import QPdfBookmarkModel
from PySide6.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QToolBar,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from metaforic import config, dictionary
from metaforic.glossary import Term
from metaforic.glossary_panel import GlossaryPanel
from metaforic.library import LibraryPanel
from metaforic.margin import NotesMargin
from metaforic.pdf_viewer import PdfViewer
from metaforic.project import Storage, storage_for


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(config.APPLICATION)
        self.resize(1500, 900)

        self.viewer = PdfViewer()
        self.storage: Storage | None = None  # where the open book's files are
        self.notes = NotesMargin(self.viewer)
        self.library = LibraryPanel(config.library_root())
        self.library.book_chosen.connect(self.open_book)
        self.library.root_changed.connect(config.remember_library_root)
        self.glossary = GlossaryPanel()
        self.glossary.page_requested.connect(self.go_to_book_page)
        self.viewer.glossary_requested.connect(self.add_to_glossary)
        # The ☰ menu's panels share the left pane, one at a time.
        self.side_pane = QStackedWidget()
        self.side_pane.addWidget(self.library)
        self.side_pane.addWidget(self.glossary)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.side_pane)
        self.splitter.addWidget(self.viewer)
        self.splitter.addWidget(self.notes)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 2)
        self.splitter.setStretchFactor(2, 1)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_side_strip())
        layout.addWidget(self.splitter)
        self.setCentralWidget(central)

        self._build_outline()
        self._build_actions()
        self._build_toolbar()
        self._build_status_bar()

        self.viewer.page_changed.connect(self._on_page_changed)
        self.viewer.zoom_changed.connect(self._update_zoom_label)
        self._restore_geometry()
        self._dictionary_build: _BuildDictionary | None = None
        QTimer.singleShot(0, self._open_dictionary)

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
        self.choose_library_action = action("Choose Library Folder…", self.choose_library_folder)
        self.prev_action = action("Previous", v.previous_page, Qt.Key.Key_PageUp)
        self.next_action = action("Next", v.next_page, Qt.Key.Key_PageDown)
        self.zoom_in_action = action("Zoom In", v.zoom_in, QKeySequence.StandardKey.ZoomIn)
        self.zoom_out_action = action("Zoom Out", v.zoom_out, QKeySequence.StandardKey.ZoomOut)
        self.actual_size_action = action("Actual Size", v.actual_size, "Ctrl+0")
        self.fit_width_action = action("Fit Width", v.fit_width, "Ctrl+1")
        self.fit_page_action = action("Fit Page", v.fit_page, "Ctrl+2")
        self.add_note_action = action("Add Note", self.notes.add_note_here, "Ctrl+N")
        self.add_note_action.setEnabled(False)
        self.library_action = action("Library", lambda: self._show_side(self.library),
                                     "Ctrl+Shift+L")
        self.glossary_action = action("Glossary", lambda: self._show_side(self.glossary),
                                      "Ctrl+Shift+G")
        # Choosing the panel that's showing hides the pane again.
        self.side_group = QActionGroup(self)
        self.side_group.setExclusionPolicy(QActionGroup.ExclusionPolicy.ExclusiveOptional)
        self.side_actions = {self.library: self.library_action, self.glossary: self.glossary_action}
        for act in self.side_actions.values():
            act.setCheckable(True)
            self.side_group.addAction(act)
        self.library_action.setChecked(True)

        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(self.open_action)
        file_menu.addSeparator()
        file_menu.addAction(self.choose_library_action)

        edit_menu = self.menuBar().addMenu("&Edit")
        edit_menu.addAction(self.viewer.copy_action)

        view_menu = self.menuBar().addMenu("&View")
        for act in (self.zoom_in_action, self.zoom_out_action, self.actual_size_action,
                    self.fit_width_action, self.fit_page_action):
            view_menu.addAction(act)
        view_menu.addSeparator()
        view_menu.addAction(self.library_action)
        view_menu.addAction(self.glossary_action)
        view_menu.addAction(self.outline_dock.toggleViewAction())
        # The strip's menu is built before the actions exist; fill it now.
        self.side_menu.addAction(self.library_action)
        self.side_menu.addAction(self.glossary_action)

        go_menu = self.menuBar().addMenu("&Go")
        go_menu.addAction(self.prev_action)
        go_menu.addAction(self.next_action)

        notes_menu = self.menuBar().addMenu("&Notes")
        notes_menu.addAction(self.add_note_action)

    def _build_side_strip(self) -> QWidget:
        """A narrow strip on the far left whose ☰ menu holds the panel commands."""
        self.side_menu = QMenu(self)
        button = QToolButton()
        button.setText("☰")
        button.setToolTip("Menu")
        button.setAutoRaise(True)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setMenu(self.side_menu)
        button.setStyleSheet("QToolButton { font-size: 18px; padding: 4px 8px; }"
                             "QToolButton::menu-indicator { image: none; }")

        strip = QFrame()
        strip.setFrameShape(QFrame.Shape.NoFrame)
        strip.setFixedWidth(40)
        layout = QVBoxLayout(strip)
        layout.setContentsMargins(2, 4, 2, 4)
        layout.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        return strip

    def _show_side(self, panel: QWidget) -> None:
        if self.side_actions[panel].isChecked():
            self.side_pane.setCurrentWidget(panel)
            self.side_pane.show()
        else:
            self.side_pane.hide()

    def choose_library_folder(self) -> None:
        self.show_panel(self.library)
        self.library.choose_root()

    def show_panel(self, panel: QWidget) -> None:
        self.side_actions[panel].setChecked(True)
        self._show_side(panel)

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
        self.viewer.status.connect(lambda text: self.statusBar().showMessage(text, 4000))
        self._update_zoom_label(self.viewer.effective_zoom())

    # Books

    def choose_book(self) -> None:
        start = str(self.viewer.path.parent if self.viewer.path else config.library_root())
        # No "*.pdf" filter alone: some books in the library have no extension.
        name, _ = QFileDialog.getOpenFileName(
            self, "Open Book", start, "PDF files (*.pdf);;All files (*)"
        )
        if name:
            self.open_book(Path(name))

    def open_book(self, path: Path) -> bool:
        self._save_position()
        storage = storage_for(path)
        error = self.viewer.load(path, storage.text_cache)
        if error:
            QMessageBox.warning(self, "Could not open book", f"{path.name}\n\n{error}")
            return False

        self.storage = storage
        config.remember_book(path)
        self.setWindowTitle(f"{self.viewer.title()} — {config.APPLICATION}")
        self.page_box.setMaximum(self.viewer.page_count)
        self.page_count_label.setText(f" of {self.viewer.page_count} ")
        self.outline.expandToDepth(0)
        self.outline_dock.setVisible(self.outline_model.rowCount() > 0)
        self.notes.load(storage.notes)
        self.library.show_book(path)
        if storage.project is not None:
            self.glossary.load(storage.glossary, storage.project.title,
                               storage.project.book_names())
        else:
            self.glossary.load(storage.glossary, self.viewer.title())
        self.add_note_action.setEnabled(True)
        self.viewer.go_to(config.last_page(path))
        self._on_page_changed(self.viewer.current_page)
        return True

    def go_to_book_page(self, book_id: str, page: int) -> None:
        """Turn to a page, in another of the project's books if need be."""
        if book_id and self.storage is not None and self.storage.project is not None \
                and book_id != self.storage.book_id:
            path = self.storage.project.book_path(book_id)
            if path is None or not path.is_file() or not self.open_book(path):
                self.statusBar().showMessage("That book isn't in this project", 4000)
                return
        self.viewer.go_to(page)

    # Slots

    def _on_page_changed(self, page: int) -> None:
        # Read ahead, so the text is usually ready before it's selected.
        self.viewer.text_layer.request(page)
        self.viewer.text_layer.request(min(page + 1, self.viewer.page_count - 1))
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
        self._splitter_restored = False
        # A new key: layouts saved before the library pane had two panes.
        if splitter := s.value("window/splitter3"):
            self._splitter_restored = self.splitter.restoreState(splitter)
        shown = s.value("side/panel", "library", type=str)
        panels = {"library": self.library, "glossary": self.glossary}
        if shown in panels:
            self.show_panel(panels[shown])
        else:
            self.library_action.setChecked(False)
            self.side_pane.hide()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._splitter_restored:
            # First run: a narrow library, then two thirds of the rest for the
            # pages, once the layout has given the splitter its width (sizes
            # set before that get redistributed).
            self._splitter_restored = True
            QTimer.singleShot(0, self._default_split)

    def _default_split(self) -> None:
        side = 260 if self.side_pane.isVisible() else 0
        rest = sum(self.splitter.sizes()) - side
        self.splitter.setSizes([side, rest * 2 // 3, rest - rest * 2 // 3])

    # Glossary

    def add_to_glossary(self, term: Term) -> None:
        if self.storage is not None:
            term.book = self.storage.book_id
        self.show_panel(self.glossary)
        if self.glossary.add_term(term):
            self.statusBar().showMessage(f"Added “{term.german}” to the glossary", 4000)
        else:
            self.statusBar().showMessage(f"“{term.german}” is already in the glossary", 4000)

    # Dictionary

    def _open_dictionary(self) -> None:
        """Open the word-lookup index, building it from Ding's file if needed."""
        index, source = config.dictionary_index_path(), config.ding_source_path()
        if dictionary.Dictionary.is_current(index):
            self.viewer.dictionary = dictionary.Dictionary(index)
        elif not source.is_file():
            self.statusBar().showMessage(
                f"No dictionary yet: put Ding's de-en.txt.gz in {source.parent}", 10000)
        elif self._dictionary_build is None:
            self.statusBar().showMessage("Preparing the dictionary…")
            self._dictionary_build = _BuildDictionary(source, index, self)
            self._dictionary_build.finished.connect(self._on_dictionary_built)
            self._dictionary_build.start()

    def _on_dictionary_built(self) -> None:
        build, self._dictionary_build = self._dictionary_build, None
        if build.error:
            self.statusBar().showMessage(f"Could not build the dictionary: {build.error}", 10000)
        elif dictionary.Dictionary.is_current(config.dictionary_index_path()):
            self.viewer.dictionary = dictionary.Dictionary(config.dictionary_index_path())
            self.statusBar().showMessage("Dictionary ready", 4000)

    def closeEvent(self, event) -> None:
        if self._dictionary_build is not None:
            self._dictionary_build.wait()
        self.viewer.text_layer.close()
        self._save_position()
        self.notes.save()
        s = config.settings()
        s.setValue("window/splitter3", self.splitter.saveState())
        checked = self.side_group.checkedAction()
        shown = next((name for name, panel in (("library", self.library),
                                               ("glossary", self.glossary))
                      if self.side_actions[panel] is checked), "")
        s.setValue("side/panel", shown)
        s.setValue("window/geometry", self.saveGeometry())
        s.setValue("window/state", self.saveState())
        super().closeEvent(event)


class _BuildDictionary(QThread):
    def __init__(self, source: Path, index: Path, parent=None):
        super().__init__(parent)
        self.source, self.index = source, index
        self.error = ""

    def run(self) -> None:
        try:
            dictionary.build(self.source, self.index)
        except Exception as error:  # a damaged or unexpected file
            self.error = str(error)
