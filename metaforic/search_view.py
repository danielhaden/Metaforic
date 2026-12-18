"""The Search view: every place a word is used in the library's books."""

import sqlite3
from html import escape
from pathlib import Path

from PySide6.QtCore import (
    QFileSystemWatcher,
    QModelIndex,
    QRectF,
    QSize,
    Qt,
    QThread,
    QTimer,
    Signal,
)
from PySide6.QtGui import QAbstractTextDocumentLayout, QPalette, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from metaforic import config
from metaforic.project import project_for
from metaforic.search_index import Found, Hit, Indexer, SearchIndex, folders_in
from metaforic.search_text import Match, Query
from metaforic.typeset import is_markdown

MATCHES = {Match.WORD: "Exact word", Match.STARTS: "Words starting with it",
           Match.CONTAINS: "Words containing it"}
MIN_CONTAINS = 2  # letters; fewer are in nearly every word
TYPING_MS = 300  # search once typing has paused this long
SETTLE_MS = 2000  # look at the library once its files have stopped changing
ROLE = Qt.ItemDataRole.UserRole


def _count(n: int, noun: str, plural: str = "") -> str:
    return f"{n:,} {noun if n == 1 else plural or noun + 's'}"


class _Rich(QStyledItemDelegate):
    """Draws a row's text as rich text, for the bold match in its sentence."""

    def _document(self, option, index) -> QTextDocument:
        document = QTextDocument()
        document.setDefaultFont(option.font)
        document.setDocumentMargin(3)
        document.setHtml(index.data() or "")
        return document

    def paint(self, painter, option, index: QModelIndex) -> None:
        option = QStyleOptionViewItem(option)
        self.initStyleOption(option, index)
        option.text = ""
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
        context = QAbstractTextDocumentLayout.PaintContext()
        chosen = option.state & QStyle.StateFlag.State_Selected
        context.palette.setColor(QPalette.ColorRole.Text, option.palette.color(
            QPalette.ColorRole.HighlightedText if chosen else QPalette.ColorRole.Text))
        painter.save()
        painter.translate(option.rect.topLeft())
        painter.setClipRect(QRectF(0, 0, option.rect.width(), option.rect.height()))
        document = self._document(option, index)  # held, or its layout goes with it
        document.documentLayout().draw(painter, context)
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        return self._document(option, index).size().toSize()


class SearchView(QWidget):
    hit_chosen = Signal(object, object, object)  # book's Path, Query, Hit
    status = Signal(str)

    def __init__(self, root: Path, parent=None):
        super().__init__(parent)
        self.root = root
        self.index: SearchIndex | None = None
        self.found: list[Found] = []
        self.query = Query("")

        self.box = QLineEdit()
        self.box.setPlaceholderText("Search every book for a word")
        self.box.setClearButtonEnabled(True)
        self.box.setStyleSheet("font-size: 16px; padding: 5px;")
        self.match_box = QComboBox()
        for match, label in MATCHES.items():
            self.match_box.addItem(label, match.value)
        self.markdown_only = QCheckBox("Markdown only")
        self.markdown_only.setToolTip("Leave out PDFs, for books kept as both")
        settings = config.settings()
        self.match_box.setCurrentIndex(max(0, self.match_box.findData(
            settings.value("search/match", Match.WORD.value, type=str))))
        self.markdown_only.setChecked(settings.value("search/markdown_only", False, type=bool))

        self.summary = QLabel()
        self.results = QTreeWidget()
        self.results.setHeaderHidden(True)
        self.results.setUniformRowHeights(True)
        self.results.setItemDelegate(_Rich(self.results))
        self.results.setExpandsOnDoubleClick(False)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.library_state = QLabel()
        self.library_state.setStyleSheet("color: palette(placeholder-text);")

        top = QHBoxLayout()
        top.addWidget(self.box, 1)
        top.addWidget(self.match_box)
        top.addWidget(self.markdown_only)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 12)
        layout.setSpacing(10)
        layout.addLayout(top)
        layout.addWidget(self.summary)
        layout.addWidget(self.results, 1)
        layout.addWidget(self.library_state)
        self.setFocusProxy(self.box)

        self._typing = QTimer(self, singleShot=True, interval=TYPING_MS)
        self._typing.timeout.connect(self.search)
        self.box.textEdited.connect(lambda _: self._typing.start())
        self.box.textChanged.connect(lambda text: text or self.search())  # the clear button
        self.box.returnPressed.connect(self.search)
        self.match_box.currentIndexChanged.connect(self._on_options)
        self.markdown_only.toggled.connect(self._on_options)
        self.results.itemExpanded.connect(self._fill)
        self.results.itemClicked.connect(self._on_clicked)
        self.results.itemActivated.connect(self._on_activated)

        # Keeping the index up to date with the library.
        self._indexer: Indexer | None = None
        self._again = False  # the library changed while it was being read
        self._closed = False
        self._settle = QTimer(self, singleShot=True, interval=SETTLE_MS)
        self._settle.timeout.connect(self.update_index)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(lambda _: self._settle.start())

    # Searching

    def search(self) -> None:
        """Look for what's in the box."""
        self._typing.stop()
        query = Query(self.box.text(), Match(self.match_box.currentData()))
        if query != self.query:
            self.results.scrollToTop()
        kept = self._open_files() if query == self.query else set()
        at = self.results.verticalScrollBar().value()
        self.query = query
        self.found = []
        self.results.clear()
        if not query.words:
            self.summary.setText("")
            return
        if query.match == Match.CONTAINS and min(map(len, query.words)) < MIN_CONTAINS:
            self.summary.setText("Type a little more")
            return
        try:
            if self.index is None:
                self.index = SearchIndex()
            self.found = self.index.search(query)
        except (sqlite3.Error, OSError) as problem:
            self._drop_index()
            self.summary.setText(f"Could not search: {problem}")
            return
        if self.markdown_only.isChecked():
            self.found = [f for f in self.found if is_markdown(f.book)]
        self.summary.setText(
            f"{_count(sum(f.count for f in self.found), 'match', 'matches')} in "
            f"{_count(len(self.found), 'file')}" if self.found
            else f"No matches for “{query.text.strip()}”")
        self._show_files(kept)
        if kept:
            self.results.verticalScrollBar().setValue(at)

    def _show_files(self, opened: set[str]) -> None:
        shelves: dict[Path, QTreeWidgetItem] = {}
        for found in self.found:
            project = project_for(found.book)
            folder = project.root if project is not None else found.book.parent
            shelf = shelves.get(folder)
            if shelf is None:
                shelf = shelves[folder] = QTreeWidgetItem(
                    self.results, [f"<b>{escape(folder.name)}</b>"])
                shelf.setToolTip(0, str(folder))
                shelf.setExpanded(True)
            kind = "Markdown" if is_markdown(found.book) else "PDF"
            # A name like "Vol. 2" without an extension isn't cut at its dot.
            name = found.book.stem if found.book.suffix.lower() in (
                ".pdf", ".md", ".markdown") else found.book.name
            row = QTreeWidgetItem(shelf, [
                f"{escape(name)} &nbsp;<small>{kind} · "
                f"{_count(found.count, 'match', 'matches')}</small>"])
            row.setToolTip(0, str(found.book))
            row.setData(0, ROLE, found)
            # Its matches are only looked up when it's opened.
            row.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            if str(found.book) in opened or len(self.found) == 1:
                row.setExpanded(True)

    def _open_files(self) -> set[str]:
        files = set()
        for n in range(self.results.topLevelItemCount()):
            shelf = self.results.topLevelItem(n)
            files |= {str(row.data(0, ROLE).book) for row in map(shelf.child, range(
                shelf.childCount())) if row.isExpanded()}
        return files

    def _fill(self, row: QTreeWidgetItem) -> None:
        found = row.data(0, ROLE)
        if not isinstance(found, Found) or row.childCount():
            return
        try:
            hits = self.index.hits(self.query, found)
        except sqlite3.Error as problem:
            self.status.emit(f"Could not search: {problem}")
            return
        items = []
        for hit in hits:
            before, match, after = map(escape, hit.context)
            item = QTreeWidgetItem([f"<small>p. {hit.page + 1}</small> &nbsp; "
                                    f"{before}<b>{match}</b>{after}"])
            item.setData(0, ROLE, hit)
            items.append(item)
        row.addChildren(items)

    def _on_clicked(self, row: QTreeWidgetItem) -> None:
        if isinstance(row.data(0, ROLE), Hit):
            self._choose(row)
        else:
            row.setExpanded(not row.isExpanded())

    def _on_activated(self, row: QTreeWidgetItem) -> None:
        # Return; a double-click also lands here, its first click having done it.
        if not QApplication.mouseButtons() and self.isVisible():
            self._on_clicked(row)

    def _choose(self, row: QTreeWidgetItem) -> None:
        self.hit_chosen.emit(row.parent().data(0, ROLE).book, self.query, row.data(0, ROLE))

    def _on_options(self, *_) -> None:
        settings = config.settings()
        settings.setValue("search/match", self.match_box.currentData())
        settings.setValue("search/markdown_only", self.markdown_only.isChecked())
        self.search()

    # The index

    def set_root(self, root: Path) -> None:
        self.root = root
        if self._indexer is not None:
            self._indexer.requestInterruption()
        self.update_index()

    def update_index(self) -> None:
        """Read whatever's new in the library, in the background."""
        self._settle.stop()
        if self._closed:
            return
        if self._indexer is not None:
            self._again = True
            return
        self._watch()
        self._indexer = Indexer(self.root, self)
        self._indexer.progress.connect(self.library_state.setText)
        self._indexer.caught_up.connect(self._on_caught_up)
        self._indexer.start(QThread.Priority.LowPriority)

    def _watch(self) -> None:
        wanted = {str(folder) for folder in folders_in(self.root)}
        watched = set(self._watcher.directories())
        if watched - wanted:
            self._watcher.removePaths(list(watched - wanted))
        if wanted - watched:
            self._watcher.addPaths(list(wanted - watched))

    def _on_caught_up(self, changed: bool, fresh: bool) -> None:
        indexer, self._indexer = self._indexer, None
        indexer.wait()
        indexer.deleteLater()
        if self._closed:
            return
        self._show_library_state(indexer.error)
        if changed and self.query.words:
            self.search()
        if self._again:
            self._again = False
            self.update_index()
        elif fresh:  # a file may still have been being copied in
            self._settle.start()

    def _show_library_state(self, error: str) -> None:
        if error:
            self._drop_index()
            self.library_state.setText(f"Could not index the library: {error}")
            return
        try:
            if self.index is None:
                self.index = SearchIndex()
            books = self.index.books()
        except (sqlite3.Error, OSError) as problem:
            self._drop_index()
            self.library_state.setText(f"Could not open the index: {problem}")
            return
        unread = [(book, problem) for book, done, problem in books if problem or not done]
        text = f"{_count(len(books) - len(unread), 'book')} searchable"
        if unread:
            text += f" · {len(unread)} not yet: " + ", ".join(
                f"{book.stem} ({problem})" for book, problem in unread[:3])
            text += "…" if len(unread) > 3 else ""
        self.library_state.setText(text)

    def _drop_index(self) -> None:
        if self.index is not None:
            self.index.close()
            self.index = None

    def close_index(self) -> None:
        """Stop indexing; what's left is done the next time."""
        self._closed = True
        self._settle.stop()
        self._typing.stop()
        if self._indexer is not None:
            self._indexer.stop()
        self._drop_index()
