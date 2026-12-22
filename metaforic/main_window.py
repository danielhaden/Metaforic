"""The main application window."""

from pathlib import Path

from PySide6.QtCore import QModelIndex, QPointF, Qt, QThread, QTimer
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
    QSizePolicy,
    QStackedWidget,
    QTabBar,
    QToolBar,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from metaforic import config, dictionary
from metaforic.glossary import Term
from metaforic.conjugator_panel import ConjugatorPanel
from metaforic.glossary_panel import GlossaryPanel
from metaforic.learn_view import LearnView
from metaforic.library import BOOK_FILES, LibraryPanel
from metaforic.links import Anchor, Link, Links
from metaforic.pdf_viewer import add_colors, color_icon
from metaforic.reader import ReaderPane
from metaforic.search_index import Hit
from metaforic.search_text import Query
from metaforic.search_view import SearchView
from metaforic.find_bar import FindBar
from metaforic.journal_view import JournalView
from metaforic.site_view import SiteView
from metaforic.speech import Speaker

INDEX_DELAY_MS = 1500  # after starting, before looking for new books to index
TRANSLATE, LEARN, SEARCH, JOURNAL, SITE = range(5)  # the tabs


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(config.APPLICATION)
        self.resize(1500, 900)

        # Up to three readers: the main one, and two to its right for more
        # books, such as translations. The window's commands act on the
        # active one.
        self.main = ReaderPane("main")
        self.beside = ReaderPane("beside", closable=True)
        self.third = ReaderPane("third", closable=True)
        self.besides = [self.beside, self.third]  # left to right
        self.readers = [self.main, *self.besides]
        for pane in self.besides:
            pane.hide()
            pane.close_requested.connect(lambda pane=pane: self.close_beside(pane))
        self.active = self.main
        self._links: dict[Path, Links] = {}  # by project folder
        self._link_start: tuple[Path, Anchor] | None = None  # (project, first end)
        self._following = False

        self.library = LibraryPanel(config.library_root())
        self.library.book_chosen.connect(self.open_book)
        self.library.book_beside.connect(self.open_beside)
        self.library.pair_chosen.connect(self.open_side_by_side)
        self.library.root_changed.connect(config.remember_library_root)
        self.glossary = GlossaryPanel()
        self.glossary.page_requested.connect(self.go_to_book_page)
        # The ☰ menu's panels share the left pane, one at a time.
        self.side_pane = QStackedWidget()
        self.side_pane.addWidget(self.library)
        self.side_pane.addWidget(self.glossary)
        self.conjugator = ConjugatorPanel()
        self.side_pane.addWidget(self.conjugator)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.splitterMoved.connect(self._on_splitter_moved)
        self._last_panel: QWidget | None = None  # the sidebar's panel when last open
        self.splitter.addWidget(self.side_pane)
        self.splitter.addWidget(self.main)
        self.splitter.addWidget(self.beside)
        self.splitter.addWidget(self.third)
        # The sidebar can also be dragged shut; the books can't.
        self.splitter.setCollapsible(0, True)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 1)
        self.splitter.setStretchFactor(3, 1)

        # Three views of the whole window, chosen by the tabs at the top:
        # Translate (the books, notes, and panels), Learn (flashcards), and
        # Search (a word in every book), Journal (a page a day), and Site (the
        # Pollen website).
        translate = QWidget()
        layout = QHBoxLayout(translate)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_side_strip())
        layout.addWidget(self.splitter)
        self.learn = LearnView()
        self.views = QStackedWidget()
        self.views.addWidget(translate)
        self.views.addWidget(self.learn)
        self.search = SearchView(self.library.root)
        self.search.hit_chosen.connect(self.open_hit)
        self.library.root_changed.connect(self.search.set_root)
        self.views.addWidget(self.search)
        self.journal = JournalView()
        self.journal.status.connect(lambda text: self.statusBar().showMessage(text, 6000))
        self.views.addWidget(self.journal)
        self.site = SiteView()
        self.site.status.connect(lambda text: self.statusBar().showMessage(text, 6000))
        self.views.addWidget(self.site)
        self.setCentralWidget(self.views)

        self._build_outline()
        self._build_actions()
        self._build_toolbar()
        self._build_status_bar()
        self.speaker = Speaker(self)
        self.speaker.status.connect(lambda text: self.statusBar().showMessage(text, 6000))
        for pane in self.readers:
            self._connect(pane)
        self.main.set_active(True)

        self._restore_geometry()
        self._dictionary_build: _BuildDictionary | None = None
        QTimer.singleShot(0, self._open_dictionary)
        # Once the book is open and drawn, so starting up isn't slowed.
        self._index_timer = QTimer(self, singleShot=True, interval=INDEX_DELAY_MS)
        self._index_timer.timeout.connect(self.search.update_index)
        self._index_timer.start()

    # The active reader's parts, which most commands act on.

    @property
    def viewer(self):
        return self.active.viewer

    @property
    def notes(self):
        return self.active.notes

    @property
    def storage(self):
        return self.active.storage

    def open_readers(self) -> list[ReaderPane]:
        """The readers showing, left to right."""
        return [self.main] + [pane for pane in self.besides if not pane.isHidden()]

    def others(self, pane: ReaderPane) -> list[ReaderPane]:
        """The other readers showing."""
        return [each for each in self.open_readers() if each is not pane]

    # Construction

    def _connect(self, pane: ReaderPane) -> None:
        viewer = pane.viewer
        viewer.speaker = self.speaker
        self.learn.speaker = self.speaker
        viewer.card.can_speak = self.speaker.available()
        viewer.card.speak_tooltip = "Say it (or press P)"
        viewer.card.shown.connect(lambda _: self._update_say_action())
        pane.activated.connect(lambda: self.set_active(pane))
        pane.notes_toggled.connect(lambda _: self._sync_notes_action())
        viewer.page_changed.connect(lambda page: self._on_page_changed(pane, page))
        viewer.zoom_changed.connect(
            lambda factor: pane is self.active and self._update_zoom_label(factor))
        viewer.highlights_changed.connect(lambda: self._on_highlighted(pane))
        viewer.status.connect(lambda text: self.statusBar().showMessage(text, 4000))
        viewer.glossary_requested.connect(lambda term: self._add_from(pane, term))
        viewer.conjugation_requested.connect(lambda word: self._conjugate_from(pane, word))
        viewer.mark_clicked.connect(lambda link: self.follow_link(pane, link))
        viewer.find_requested.connect(lambda word: self.find_in(pane, word))
        viewer.link_requested.connect(lambda: self.link_selection(pane))
        viewer.menu_extensions.append(lambda menu, pos: self._link_menu(pane, menu, pos))
        viewer.verticalScrollBar().valueChanged.connect(lambda _: self._on_scrolled(pane))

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
        # Hidden until asked for, with View → Contents; then remembered.
        self.outline_dock.hide()

    def _build_actions(self) -> None:
        def action(text, slot, shortcut=None):
            act = QAction(text, self)
            act.triggered.connect(slot)
            if shortcut is not None:
                act.setShortcut(shortcut)
            return act

        self.open_action = action("Open…", self.choose_book, QKeySequence.StandardKey.Open)
        self.open_beside_action = action("Open Beside…", self.choose_beside, "Ctrl+Shift+O")
        self.close_beside_action = action("Close Book Beside", self.close_beside)
        self.close_beside_action.setEnabled(False)
        self.choose_library_action = action("Choose Library Folder…", self.choose_library_folder)
        self.prev_action = action("Previous", lambda: self.viewer.previous_page(),
                                  Qt.Key.Key_PageUp)
        self.next_action = action("Next", lambda: self.viewer.next_page(), Qt.Key.Key_PageDown)
        self.zoom_in_action = action("Zoom In", lambda: self.viewer.zoom_in(),
                                     QKeySequence.StandardKey.ZoomIn)
        self.zoom_out_action = action("Zoom Out", lambda: self.viewer.zoom_out(),
                                      QKeySequence.StandardKey.ZoomOut)
        self.actual_size_action = action("Actual Size", lambda: self.viewer.actual_size(),
                                         "Ctrl+0")
        self.fit_width_action = action("Fit Width", lambda: self.viewer.fit_width(), "Ctrl+1")
        self.fit_page_action = action("Fit Page", lambda: self.viewer.fit_page(), "Ctrl+2")
        self.add_note_action = action("Add Note", self.add_note, "Ctrl+N")
        self.add_note_action.setEnabled(False)
        self.notes_margin_action = action(
            "Show Notes Margin", lambda on: self.active.set_notes_visible(on), "Ctrl+Shift+N")
        self.notes_margin_action.setCheckable(True)
        # P says the word on a showing hover card, for when reaching the card
        # with the pointer would make it go away. Enabled only while a card
        # shows, so P types as usual everywhere else.
        self.say_action = action("Say Hovered Word", self.say_hovered_word, "P")
        self.say_action.setEnabled(False)
        self.follow_action = action("Follow Links While Scrolling", self._on_follow_toggled)
        self.follow_action.setCheckable(True)
        self.follow_action.setChecked(config.settings().value("reader/follow", True, type=bool))
        self.follow_action.setToolTip(
            "Scroll the books beside along with this one, matched by their links")
        self.find_action = action("Search in Text…", lambda: self.find_in(self.active),
                                  QKeySequence.StandardKey.Find)
        self.search_action = action("Search Library", self.show_search, "Ctrl+Shift+F")
        self.journal_action = action("Journal", self.show_journal, "Ctrl+Shift+J")
        self.choose_journal_action = action("Choose Journal Folder…", lambda: (
            self.show_journal(), self.journal.choose_folder()))
        self.site_action = action("Site", self.show_site, "Ctrl+Shift+W")
        self.choose_site_action = action("Choose Site Folder…", lambda: (
            self.show_site(), self.site.choose_folder()))
        self.library_action = action("Library", lambda: self._show_side(self.library),
                                     "Ctrl+Shift+L")
        self.glossary_action = action("Glossary", lambda: self._show_side(self.glossary),
                                      "Ctrl+Shift+G")
        # Choosing the panel that's showing hides the pane again.
        self.side_group = QActionGroup(self)
        self.side_group.setExclusionPolicy(QActionGroup.ExclusionPolicy.ExclusiveOptional)
        self.conjugator_action = action(
            "Conjugator", lambda: self._show_side(self.conjugator), "Ctrl+Shift+K")
        self.side_actions = {self.library: self.library_action, self.glossary: self.glossary_action,
                             self.conjugator: self.conjugator_action}
        for act in self.side_actions.values():
            act.setCheckable(True)
            self.side_group.addAction(act)
        self.library_action.setChecked(True)
        self.sidebar_action = action("Show Sidebar", self.set_sidebar, "Meta+Ctrl+S")
        self.sidebar_action.setCheckable(True)
        self.sidebar_action.setChecked(True)

        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(self.open_action)
        file_menu.addAction(self.open_beside_action)
        file_menu.addAction(self.close_beside_action)
        file_menu.addSeparator()
        file_menu.addAction(self.choose_library_action)
        file_menu.addAction(self.choose_journal_action)
        file_menu.addAction(self.choose_site_action)

        # Each reader has its own Copy and Highlight, for the shortcuts to work
        # in it; the menu shows the active one's.
        self.edit_menu = self.menuBar().addMenu("&Edit")
        self.edit_menu.addAction(self.viewer.copy_action)
        self.edit_menu.addAction(self.viewer.highlight_action)
        self.edit_menu.addAction(self.viewer.link_action)

        view_menu = self.menuBar().addMenu("&View")
        for act in (self.zoom_in_action, self.zoom_out_action, self.actual_size_action,
                    self.fit_width_action, self.fit_page_action):
            view_menu.addAction(act)
        view_menu.addSeparator()
        view_menu.addAction(self.follow_action)
        view_menu.addAction(self.say_action)
        view_menu.addSeparator()
        view_menu.addAction(self.sidebar_action)
        view_menu.addAction(self.library_action)
        view_menu.addAction(self.glossary_action)
        view_menu.addAction(self.conjugator_action)
        view_menu.addAction(self.outline_dock.toggleViewAction())
        # The strip's menu is built before the actions exist; fill it now.
        self.side_menu.addAction(self.library_action)
        self.side_menu.addAction(self.glossary_action)
        self.side_menu.addAction(self.conjugator_action)

        go_menu = self.menuBar().addMenu("&Go")
        go_menu.addAction(self.prev_action)
        go_menu.addAction(self.next_action)
        go_menu.addSeparator()
        go_menu.addAction(self.find_action)
        go_menu.addAction(self.search_action)
        go_menu.addAction(self.journal_action)
        go_menu.addAction(self.site_action)

        notes_menu = self.menuBar().addMenu("&Notes")
        notes_menu.addAction(self.add_note_action)
        notes_menu.addAction(self.notes_margin_action)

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

        # Below it, a button that folds the sidebar away and back.
        self.sidebar_button = QToolButton()
        self.sidebar_button.setAutoRaise(True)
        self.sidebar_button.setStyleSheet("QToolButton { font-size: 16px; padding: 2px 8px; }")
        self.sidebar_button.clicked.connect(lambda: self.set_sidebar(not self.side_pane.isVisible()))

        strip = QFrame()
        strip.setFrameShape(QFrame.Shape.NoFrame)
        strip.setFixedWidth(40)
        layout = QVBoxLayout(strip)
        layout.setContentsMargins(2, 4, 2, 4)
        layout.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.sidebar_button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        return strip

    def _show_side(self, panel: QWidget) -> None:
        if self.side_actions[panel].isChecked():
            self._last_panel = panel
            self.side_pane.setCurrentWidget(panel)
            self._open_sidebar()
        else:
            self.side_pane.hide()
        self._sync_sidebar_controls()

    def set_sidebar(self, visible: bool) -> None:
        """Fold the sidebar away, or bring it back with the panel it last showed."""
        if visible:
            self.show_panel(self._last_panel or self.library)
        else:
            checked = self.side_group.checkedAction()
            if checked is not None:
                checked.setChecked(False)
            self.side_pane.hide()
            self._sync_sidebar_controls()

    def _open_sidebar(self) -> None:
        self.side_pane.show()
        if self.splitter.sizes()[0] < 120:  # dragged shut, or never sized: give it room again
            self._share_width(260)

    def _on_splitter_moved(self, *_) -> None:
        if self.side_pane.isVisible() and self.splitter.sizes()[0] == 0:
            self.set_sidebar(False)  # dragged shut

    def _sync_sidebar_controls(self) -> None:
        shown = not self.side_pane.isHidden()
        self.sidebar_action.blockSignals(True)
        self.sidebar_action.setChecked(shown)
        self.sidebar_action.blockSignals(False)
        self.sidebar_button.setText("«" if shown else "»")
        self.sidebar_button.setToolTip("Hide the sidebar" if shown else "Show the sidebar")

    def choose_library_folder(self) -> None:
        self.show_panel(self.library)
        self.library.choose_root()

    def show_panel(self, panel: QWidget) -> None:
        self.side_actions[panel].setChecked(True)
        self._show_side(panel)

    def _build_mode_bar(self) -> None:
        """The Translate, Learn, Search, Journal, and Site tabs, across the top of the window."""
        bar = QToolBar("Views", self)
        bar.setObjectName("views_toolbar")
        bar.setMovable(False)
        bar.toggleViewAction().setEnabled(False)  # always there
        self.addToolBar(bar)
        self.addToolBarBreak()
        self.mode_tabs = QTabBar()
        self.mode_tabs.addTab("Translate")
        self.mode_tabs.addTab("Learn")
        self.mode_tabs.addTab("Search")
        self.mode_tabs.addTab("Journal")
        self.mode_tabs.addTab("Site")
        self.mode_tabs.setDrawBase(False)
        self.mode_tabs.setExpanding(False)
        self.mode_tabs.currentChanged.connect(self._on_mode_changed)
        left, right = QWidget(), QWidget()
        for spacer in (left, right):
            spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(left)
        bar.addWidget(self.mode_tabs)
        bar.addWidget(right)

    def show_learn(self) -> None:
        self.mode_tabs.setCurrentIndex(LEARN)

    def show_translate(self) -> None:
        self.mode_tabs.setCurrentIndex(TRANSLATE)

    def show_search(self) -> None:
        self.mode_tabs.setCurrentIndex(SEARCH)
        self.search.box.setFocus()
        self.search.box.selectAll()

    def find_in(self, pane: ReaderPane, word: str = "") -> None:
        """Open the find bar on a reader's book."""
        if pane.path is None:
            return
        self.set_active(pane)
        self.find_toolbar.show()
        self.find_bar.open_for(pane.viewer, word)

    def show_journal(self) -> None:
        self.mode_tabs.setCurrentIndex(JOURNAL)

    def show_site(self) -> None:
        self.mode_tabs.setCurrentIndex(SITE)

    def open_hit(self, book: Path, query: Query, hit: Hit) -> None:
        """Show a match found by Search, in the reader that has the book open
        or else the active one."""
        self.show_translate()
        pane = next((p for p in [self.active, *self.others(self.active)] if p.path == book), None)
        if pane is not None:
            self.set_active(pane)
        elif not self.open_book(book):
            return
        self.viewer.show_match(query, hit.page, hit.place)

    def _on_mode_changed(self, index: int) -> None:
        translating = index == TRANSLATE
        if not translating and self.views.currentIndex() == TRANSLATE:
            self._outline_was_visible = self.outline_dock.isVisible()
            self.outline_dock.hide()
        elif translating and getattr(self, "_outline_was_visible", False):
            self.outline_dock.show()
        if self.views.currentIndex() == JOURNAL:
            self.journal.save()
        if index == LEARN:
            self.glossary.save_notes()  # so the cards have the latest notes
            storage = self.active.storage
            if storage is None:
                self.learn.load(None, None, "")
            else:
                title = (storage.project.title if storage.project is not None
                         else self.viewer.title())
                self.learn.load(storage.glossary, storage.learning, title)
        elif index == SEARCH:
            self.search.update_index()
        elif index == JOURNAL:
            self.journal.activate()
        elif index == SITE:
            self.site.activate()
        self.navigation_bar.setVisible(translating)
        self.find_toolbar.setVisible(translating and self.find_bar.viewer is not None)
        self.find_action.setEnabled(translating)
        self.views.setCurrentIndex(index)
        if index != JOURNAL:  # the journal puts you on the page itself
            (self.viewer, self.learn, self.search, None, self.site)[index].setFocus()

    def _build_toolbar(self) -> None:
        self._build_mode_bar()
        bar = QToolBar("Navigation", self)
        self.navigation_bar = bar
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

        # Click to highlight the selection; the arrow picks the color.
        self.highlighter = QToolButton()
        self.highlighter.setText("Highlight")
        self.highlighter.setToolTip("Highlight the selected text (H)")
        self.highlighter.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.highlighter.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.highlighter.clicked.connect(lambda: self.highlight())
        colors = QMenu(self.highlighter)
        add_colors(colors, self.highlight)
        self.highlighter.setMenu(colors)
        bar.addWidget(self.highlighter)
        self._sync_highlighter()

        # In a row of its own, so it fits a narrow window; shown while finding.
        self.addToolBarBreak()
        self.find_toolbar = QToolBar("Find", self)
        self.find_toolbar.setObjectName("find_toolbar")
        self.find_toolbar.setMovable(False)
        self.find_toolbar.toggleViewAction().setVisible(False)
        self.find_bar = FindBar()
        self.find_toolbar.addWidget(self.find_bar)
        self.find_bar.closed.connect(self.find_toolbar.hide)
        self.addToolBar(self.find_toolbar)
        self.find_toolbar.hide()

    def _build_status_bar(self) -> None:
        self.zoom_label = QLabel()
        self.statusBar().addPermanentWidget(self.zoom_label)
        self._update_zoom_label(self.viewer.effective_zoom())

    # Books

    def choose_book(self) -> None:
        if name := self._pick_book("Open Book"):
            self.open_book(name)

    def choose_beside(self) -> None:
        if name := self._pick_book("Open Beside"):
            self.open_beside(name)

    def _pick_book(self, caption: str) -> Path | None:
        start = str(self.viewer.path.parent if self.viewer.path else config.library_root())
        # Not books' extensions alone: some books in the library have no extension.
        name, _ = QFileDialog.getOpenFileName(
            self, caption, start, BOOK_FILES
        )
        return Path(name) if name else None

    def open_book(self, path: Path, pane: ReaderPane | None = None) -> bool:
        """Open a book in a reader, the active one unless another is given."""
        pane = pane or self.active
        error = pane.open(path)
        if error:
            QMessageBox.warning(self, "Could not open book", f"{path.name}\n\n{error}")
            return False
        if pane is self.main:
            config.remember_book(path)
        else:
            if pane.isHidden():
                self._show_beside(pane)
            config.remember_beside_book(path, pane.name)
        self.set_active(pane, refresh=True)
        self._refresh_marks()
        self._on_page_changed(pane, pane.viewer.current_page)
        return True

    def open_beside(self, path: Path) -> bool:
        """Open a book to the right of those open, for reading them together;
        with three open already, in place of the right-most."""
        pane = next((p for p in self.besides if p.isHidden()), self.besides[-1])
        return self.open_book(path, pane)

    def open_side_by_side(self, first: Path, second: Path) -> bool:
        """Open two books together: the first as the main one, the second beside."""
        if not self.open_book(first, self.main) or not self.open_beside(second):
            return False
        self.set_active(self.main)
        return True

    def close_beside(self, pane: ReaderPane | None = None) -> None:
        """Close a book beside the main one: the given one, else the active
        one if it's beside, else the right-most."""
        shown = self.others(self.main)
        if pane is None:
            pane = self.active if self.active in shown else (shown[-1] if shown else None)
        if pane is None or pane.isHidden() or pane is self.main:
            return
        if self.find_bar.viewer is pane.viewer:
            self.find_bar.close_find()
        pane.close_book()
        pane.hide()
        config.remember_beside_book(None, pane.name)
        self._sync_readers()
        self._share_width(self.splitter.sizes()[0])
        self.set_active(self.main if self.active is pane else self.active, refresh=True)
        self._refresh_marks()

    def _show_beside(self, pane: ReaderPane) -> None:
        pane.show()
        self._sync_readers()
        self._share_width(self.splitter.sizes()[0])  # the books share the room equally
        QTimer.singleShot(0, pane.default_split)

    def _sync_readers(self) -> None:
        """Names over the books when there's more than one."""
        several = len(self.open_readers()) > 1
        for pane in self.readers:
            pane.header.setVisible(several and not pane.isHidden())
        self.close_beside_action.setEnabled(several)

    def _share_width(self, side: int) -> None:
        """The sidebar this wide, and the rest shared by the books showing."""
        sizes = self.splitter.sizes()
        open_ = self.open_readers()
        rest = max(sum(sizes) - side, 0)
        each = rest // len(open_)
        widths = [side] + [each if pane in open_ else 0 for pane in self.readers]
        widths[1] += rest - each * len(open_)
        self.splitter.setSizes(widths)

    def set_active(self, pane: ReaderPane, refresh: bool = False) -> None:
        """Make a reader the one the window's commands, toolbar, and panels
        follow."""
        if pane is self.active and not refresh:
            return
        self.active = pane
        for each in self.readers:
            each.set_active(each is pane)
        viewer = pane.viewer
        self.outline_model.setDocument(viewer.document)
        self.outline.expandToDepth(0)
        self.edit_menu.clear()
        self.edit_menu.addAction(viewer.copy_action)
        self.edit_menu.addAction(viewer.highlight_action)
        self.edit_menu.addAction(viewer.link_action)
        self.add_note_action.setEnabled(pane.path is not None)
        self._sync_notes_action()
        self._update_zoom_label(viewer.effective_zoom())
        if pane.path is None:
            return
        self.setWindowTitle(f"{viewer.title()} — {config.APPLICATION}")
        self.page_box.blockSignals(True)
        self.page_box.setMaximum(viewer.page_count)
        self.page_box.blockSignals(False)
        self.page_count_label.setText(f" of {viewer.page_count} ")
        self._on_page_changed(pane, viewer.current_page)
        self.library.show_book(pane.path)
        storage = pane.storage
        if storage.project is not None:
            self.glossary.load(storage.glossary, storage.project.title,
                               storage.project.book_names())
        else:
            self.glossary.load(storage.glossary, viewer.title())
        title = storage.project.title if storage.project is not None else viewer.title()
        self.conjugator.load(storage.conjugations, title)

    def add_note(self) -> None:
        """Add a note in the active book, bringing its margin back if hidden."""
        self.active.set_notes_visible(True)
        self.notes.add_note_here()

    def highlight(self, color: str | None = None) -> None:
        """Highlight the active book's selection. A color is kept for next
        time, even when nothing's selected."""
        if color is not None:
            config.remember_highlight_color(color)
        if self.viewer.highlight_selection(color) is None and color is None:
            self.statusBar().showMessage("Select some text to highlight first", 4000)
        self._sync_highlighter()

    def _sync_highlighter(self) -> None:
        self.highlighter.setIcon(color_icon(config.highlight_color()))

    def _on_highlighted(self, pane: ReaderPane) -> None:
        """Show the change in the other readers too, where they have the same book."""
        self._sync_highlighter()
        for other in self.others(pane):
            if other.viewer.highlights.path == pane.viewer.highlights.path:
                other.viewer.highlights.reload()
                other.viewer.viewport().update()

    def _sync_notes_action(self) -> None:
        self.notes_margin_action.blockSignals(True)
        self.notes_margin_action.setChecked(self.active.notes_visible)
        self.notes_margin_action.blockSignals(False)

    def go_to_book_page(self, book_id: str, page: int) -> None:
        """Turn to a page, in another of the project's books if need be."""
        pane = self.active
        if book_id and pane.project is not None and book_id != pane.book_id:
            other = next((o for o in self.others(pane)
                          if o.book_id == book_id and self._same_project(pane, o)), None)
            if other is not None:
                self.set_active(other)
            else:
                path = pane.project.book_path(book_id)
                if path is None or not path.is_file() or not self.open_book(path):
                    self.statusBar().showMessage("That book isn't in this project", 4000)
                    return
        self.viewer.go_to(page)

    # Links

    def links_for(self, pane: ReaderPane) -> Links | None:
        """The links of the project the pane's book is in, if it's in one."""
        project = pane.project
        if project is None:
            return None
        if project.root not in self._links:
            self._links[project.root] = Links(project.links_path)
        return self._links[project.root]

    def _same_project(self, a: ReaderPane, b: ReaderPane) -> bool:
        return a.project is not None and b.project is not None \
            and a.project.root == b.project.root

    def _refresh_marks(self) -> None:
        for pane in self.readers:
            links = self.links_for(pane)
            ends = links.in_book(pane.book_id) if links is not None and pane.isVisible() else []
            pane.viewer.set_link_marks([(end.position, link) for end, link in ends],
                                       [(end.pages(), link) for end, link in ends
                                        if end.is_passage])
            start = self._link_start
            pending = start is not None and pane.isVisible() and pane.project is not None \
                and start[0] == pane.project.root and start[1].book == pane.book_id \
                and start[1].is_passage
            pane.viewer.set_pending_passage(start[1].pages() if pending else None)

    def _position_at(self, pane: ReaderPane, pos: QPointF) -> float:
        return pane.viewer.position_at(pane.viewer.verticalScrollBar().value() + pos.y())

    def _link_menu(self, pane: ReaderPane, menu: QMenu, pos: QPointF) -> None:
        """The linking commands in a reader's right-click menu."""
        links = self.links_for(pane)
        if links is None:
            return  # links are between a project's books
        if (link := pane.viewer.mark_at(pos) or pane.viewer.passage_at(pos)) is not None:
            menu.addAction("Follow Link", lambda: self.follow_link(pane, link))
            menu.addAction("Remove Link", lambda: self.remove_link(pane, link))
            return
        here = Anchor(pane.book_id, round(self._position_at(pane, pos), 4))
        passage = self._selected_anchor(pane)
        start = self._link_start
        if start is not None and start[0] == pane.project.root:
            if passage is not None and passage != start[1]:
                menu.addAction("Link to Selection", lambda: self.finish_link(pane, passage))
            if start[1] != here:
                menu.addAction("Link to Here", lambda: self.finish_link(pane, here))
            menu.addAction("Cancel Link", self.cancel_link)
        else:
            if passage is not None:
                menu.addAction("Start Link from Selection",
                               lambda: self.start_link(pane, passage))
            menu.addAction("Start Link Here", lambda: self.start_link(pane, here))

    def _selected_anchor(self, pane: ReaderPane) -> Anchor | None:
        passage = pane.viewer.selected_passage()
        if passage is None or pane.project is None:
            return None
        text, position, bands = passage
        return Anchor(pane.book_id, position, text, bands)

    def link_selection(self, pane: ReaderPane) -> None:
        """L: start a link from the selected passage, or finish one there."""
        if self.links_for(pane) is None:
            self.statusBar().showMessage("Links are between the books of a project", 4000)
            return
        passage = self._selected_anchor(pane)
        if passage is None:
            return
        start = self._link_start
        if start is not None and start[0] == pane.project.root and start[1] != passage:
            self.finish_link(pane, passage)
        else:
            self.start_link(pane, passage)

    def start_link(self, pane: ReaderPane, here: Anchor) -> None:
        self._link_start = (pane.project.root, here)
        if here.is_passage:
            pane.viewer.clear_selection()
            what = f"“{_shortened(here.text)}”"
            how = "select the matching passage and press L, or right-click it"
        else:
            what = f"p. {int(here.position) + 1} of {pane.viewer.title()}"
            how = "right-click the matching place and choose Link to Here"
        self._refresh_marks()
        self.statusBar().showMessage(f"Linking from {what}: {how}")

    def finish_link(self, pane: ReaderPane, here: Anchor) -> Link | None:
        if self._link_start is None:
            return None
        _, start = self._link_start
        self._link_start = None
        link = self.links_for(pane).add(start, here)
        pane.viewer.clear_selection()
        self._refresh_marks()
        self.statusBar().showMessage("Linked", 4000)
        return link

    def cancel_link(self) -> None:
        self._link_start = None
        self._refresh_marks()
        self.statusBar().clearMessage()

    def remove_link(self, pane: ReaderPane, link: Link) -> None:
        self.links_for(pane).remove(link)
        self._refresh_marks()

    def follow_link(self, pane: ReaderPane, link: Link) -> None:
        """Show a link's other end, level with this end, in the reader that has
        its book, or else opening it beside: to the right of this book, or in
        the middle when this is the right-most."""
        here = link.end_in(pane.book_id)
        if here is None:
            return
        there = link.other_end(here)
        level = pane.viewer.y_for(here.position) - pane.viewer.verticalScrollBar().value()
        showing = next((o for o in self.others(pane)
                        if o.book_id == there.book and self._same_project(pane, o)), None)
        if there.book == pane.book_id:
            target = pane
        elif showing is not None:
            target = showing
        else:
            path = pane.project.book_path(there.book)
            if path is None or not path.is_file():
                self.statusBar().showMessage("The linked book isn't in this project", 4000)
                return
            if pane is self.main:
                target = next((p for p in self.besides if p.isHidden()), self.besides[-1])
            else:
                target = self.besides[1] if pane is self.besides[0] else self.besides[0]
            if not self.open_book(path, target):
                return
            self.set_active(pane)

        def show() -> None:
            self._following = True
            target.show_position_at(there.position, level)
            self._following = False

        show()
        QTimer.singleShot(0, show)  # again once a newly shown reader has its size
        if there.is_passage:
            target.viewer.flash(there.pages())

    def _on_scrolled(self, pane: ReaderPane) -> None:
        """Keep the books beside level with this one, by their links."""
        if pane.viewer.settling:
            return  # its layout changed; nobody scrolled
        if self._following or not self.follow_action.isChecked():
            return
        middle = pane.viewer.viewport().height() / 2
        for other in self.others(pane):
            if not self._same_project(pane, other):
                continue
            target = self.links_for(pane).follow(pane.book_id, other.book_id,
                                                 pane.middle_position())
            if target is not None:
                self._following = True
                other.show_position_at(target, middle)
                self._following = False

    def _on_follow_toggled(self, on: bool) -> None:
        config.settings().setValue("reader/follow", on)
        if on:
            self._on_scrolled(self.active)

    # Slots

    def _on_page_changed(self, pane: ReaderPane, page: int) -> None:
        # Read ahead, so the text is usually ready before it's selected.
        viewer = pane.viewer
        viewer.text_layer.request(page)
        viewer.text_layer.request(min(page + 1, viewer.page_count - 1))
        if pane is not self.active:
            return
        self.page_box.blockSignals(True)
        self.page_box.setValue(page + 1)
        self.page_box.blockSignals(False)
        self.prev_action.setEnabled(page > 0)
        self.next_action.setEnabled(page < viewer.page_count - 1)

    def _on_outline_activated(self, index: QModelIndex) -> None:
        page = index.data(int(QPdfBookmarkModel.Role.Page))
        if page is not None:
            self.viewer.go_to(page)

    def _update_zoom_label(self, factor: float) -> None:
        self.zoom_label.setText(f"{factor:.0%}")

    # Persistence

    def _restore_geometry(self) -> None:
        s = config.settings()
        if geometry := s.value("window/geometry"):
            self.restoreGeometry(geometry)
        if state := s.value("window/state"):
            self.restoreState(state)
        # Its own key, so it starts hidden even where a saved layout showed it.
        self.outline_dock.setVisible(s.value("outline/visible", False, type=bool))
        self._splitter_restored = False
        # A new key: the layout changed when the third reader came.
        if splitter := s.value("window/splitter5"):
            self._splitter_restored = self.splitter.restoreState(splitter)
        for pane in self.readers:
            if inner := s.value(f"window/reader_{pane.name}"):
                pane.splitter.restoreState(inner)
        shown = s.value("side/panel", "library", type=str)
        panels = {"library": self.library, "glossary": self.glossary,
                  "conjugator": self.conjugator}
        if shown in panels:
            self.show_panel(panels[shown])
        else:
            self.set_sidebar(False)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._splitter_restored:
            # First run: a narrow library, the rest for the book, once the
            # layout has given the splitter its width (sizes set before that
            # get redistributed).
            self._splitter_restored = True
            QTimer.singleShot(0, self._default_split)

    def _default_split(self) -> None:
        self._share_width(260 if self.side_pane.isVisible() else 0)
        for pane in self.readers:
            pane.default_split()

    # Speech

    def _showing_card(self):
        return next((pane.viewer.card for pane in self.readers
                     if pane.viewer.card.isVisible() and pane.viewer.card.forms), None)

    def _update_say_action(self) -> None:
        self.say_action.setEnabled(self._showing_card() is not None)

    def say_hovered_word(self) -> None:
        """Say the word on the hover card that's showing, as written."""
        if (card := self._showing_card()) is not None:
            self.speaker.say(card.forms[0])

    # Glossary

    def _conjugate_from(self, pane: ReaderPane, word: str) -> None:
        self.set_active(pane)
        self.send_to_conjugator(word)

    def send_to_conjugator(self, word: str) -> None:
        """Show a verb's table in the conjugator, starting one if it's new."""
        self.show_panel(self.conjugator)
        if self.conjugator.add_verb(word):
            self.statusBar().showMessage(f"Added “{word}” to the conjugator", 4000)
        else:
            self.statusBar().showMessage(f"“{word}” is already in the conjugator", 4000)

    def _add_from(self, pane: ReaderPane, term: Term) -> None:
        self.set_active(pane)
        self.add_to_glossary(term)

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
            self._use_dictionary(dictionary.Dictionary(index))
        elif not source.is_file():
            self.statusBar().showMessage(
                f"No dictionary yet: put Ding's de-en.txt.gz in {source.parent}", 10000)
        elif self._dictionary_build is None:
            self.statusBar().showMessage("Preparing the dictionary…")
            self._dictionary_build = _BuildDictionary(source, index, self)
            self._dictionary_build.finished.connect(self._on_dictionary_built)
            self._dictionary_build.start()

    def _use_dictionary(self, ding: dictionary.Dictionary) -> None:
        for pane in self.readers:
            pane.viewer.dictionary = ding

    def _on_dictionary_built(self) -> None:
        build, self._dictionary_build = self._dictionary_build, None
        if build.error:
            self.statusBar().showMessage(f"Could not build the dictionary: {build.error}", 10000)
        elif dictionary.Dictionary.is_current(config.dictionary_index_path()):
            self._use_dictionary(dictionary.Dictionary(config.dictionary_index_path()))
            self.statusBar().showMessage("Dictionary ready", 4000)

    def closeEvent(self, event) -> None:
        self.find_bar.close_find()
        self.show_translate()  # so the saved layout is Translate's, toolbar and all
        if self._dictionary_build is not None:
            self._dictionary_build.wait()
        self._index_timer.stop()
        self.journal.save()
        self.search.close_index()
        self.site.close_site()
        for pane in self.readers:
            pane.close_book()
        self.speaker.close()
        self.conjugator.save()
        s = config.settings()
        s.setValue("window/splitter5", self.splitter.saveState())
        for pane in self.readers:
            s.setValue(f"window/reader_{pane.name}", pane.splitter.saveState())
        checked = self.side_group.checkedAction()
        shown = next((name for name, panel in (("library", self.library),
                                               ("glossary", self.glossary),
                                               ("conjugator", self.conjugator))
                      if self.side_actions[panel] is checked), "")
        s.setValue("side/panel", shown)
        s.setValue("window/geometry", self.saveGeometry())
        s.setValue("window/state", self.saveState())
        s.setValue("outline/visible", self.outline_dock.isVisible())
        super().closeEvent(event)


def _shortened(text: str, words: int = 8) -> str:
    parts = text.split()
    return " ".join(parts[:words]) + ("…" if len(parts) > words else "")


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
