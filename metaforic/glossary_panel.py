"""The glossary pane: the German terms, and the notes for the one selected."""

import re
from pathlib import Path

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt, QTimer, Signal
from PySide6.QtGui import (
    QFont,
    QKeySequence,
    QPalette,
    QSyntaxHighlighter,
    QTextCharFormat,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMenu,
    QPlainTextEdit,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from metaforic.glossary import GERMAN, SEARCH_ROLE, GlossaryModel, Term

FONT_SCALE = 0.85  # matches the library tree
SAVE_DELAY_MS = 800  # notes save this long after typing stops


class MarkdownHighlighter(QSyntaxHighlighter):
    """Just enough Markdown to see the shape of a note: headings, emphasis,
    code, and list markers."""

    _RULES = (
        (re.compile(r"\*\*[^*]+\*\*|__[^_]+__"), "bold"),
        (re.compile(r"(?<![*\w])\*[^*\s][^*]*\*(?!\*)|(?<![_\w])_[^_\s][^_]*_(?!\w)"), "italic"),
        (re.compile(r"`[^`]+`"), "code"),
    )

    def __init__(self, editor: QPlainTextEdit):
        super().__init__(editor.document())
        self.heading = QTextCharFormat()
        self.heading.setFontWeight(QFont.Weight.Bold)
        self.bold = QTextCharFormat()
        self.bold.setFontWeight(QFont.Weight.Bold)
        self.italic = QTextCharFormat()
        self.italic.setFontItalic(True)
        self.code = QTextCharFormat()
        self.code.setFontFamilies(["Menlo", "monospace"])
        self.marker = QTextCharFormat()
        self.marker.setForeground(editor.palette().color(QPalette.ColorRole.PlaceholderText))

    def highlightBlock(self, text: str) -> None:
        if re.match(r"#{1,6}\s", text):
            self.setFormat(0, len(text), self.heading)
            return
        if match := re.match(r"\s*([-*+]|\d+\.)\s", text):
            self.setFormat(0, match.end(), self.marker)
        for pattern, style in self._RULES:
            for found in pattern.finditer(text):
                self.setFormat(found.start(), found.end() - found.start(), getattr(self, style))


class GlossaryPanel(QWidget):
    page_requested = Signal(str, int)  # book id ("" for the open book), page

    def __init__(self, parent=None):
        super().__init__(parent)
        self.model = GlossaryModel(self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setSortLocaleAware(True)  # Ä with A, not after Z
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setFilterRole(SEARCH_ROLE)  # terms and their notes
        self.proxy.setDynamicSortFilter(True)
        self.proxy.sort(GERMAN)
        self._book_names: dict[str, str] = {}

        self.title = QLabel("Glossary")
        self.title.setStyleSheet("font-weight: bold;")
        # Long project names clip rather than widening the pane.
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        add = QToolButton()
        add.setText("+")
        add.setToolTip("Add a term")
        add.setAutoRaise(True)
        add.clicked.connect(self.add_blank)
        remove = QToolButton()
        remove.setText("−")
        remove.setToolTip("Remove the selected terms")
        remove.setAutoRaise(True)
        remove.clicked.connect(self.remove_selected)

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter terms and notes")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self.proxy.setFilterFixedString)

        self.terms = QListView()
        self.terms.setModel(self.proxy)
        self.terms.setAlternatingRowColors(True)
        self.terms.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.terms.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed)
        font = self.terms.font()
        font.setPointSizeF(font.pointSizeF() * FONT_SCALE)
        self.terms.setFont(font)
        self.terms.selectionModel().currentChanged.connect(self._show_notes)
        self.terms.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.terms.customContextMenuRequested.connect(self._context_menu)

        self.notes_label = QLabel()
        self.notes_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.notes = QPlainTextEdit()
        self.notes.setTabChangesFocus(True)
        self.notes.setFont(font)
        self.highlighter = MarkdownHighlighter(self.notes)
        self.notes.textChanged.connect(self._on_notes_edited)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.save_notes)
        self._editing: Term | None = None  # whose notes the editor holds
        notes_box = QWidget()
        notes_layout = QVBoxLayout(notes_box)
        notes_layout.setContentsMargins(0, 4, 0, 0)
        notes_layout.setSpacing(2)
        notes_layout.addWidget(self.notes_label)
        notes_layout.addWidget(self.notes)

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.terms)
        self.splitter.addWidget(notes_box)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)

        top = QHBoxLayout()
        top.setContentsMargins(8, 6, 4, 2)
        top.addWidget(self.title, 1)
        top.addWidget(add)
        top.addWidget(remove)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addLayout(top)
        layout.addWidget(self.filter)
        layout.addWidget(self.splitter)
        self._show_notes(QModelIndex())
        self.setEnabled(False)

    def load(self, path: Path, title: str, book_names: dict[str, str] | None = None) -> None:
        """Show a glossary: a project's, or one book's."""
        self._book_names = book_names or {}
        self.title.setText(f"Glossary — {title}" if book_names is not None else "Glossary")
        self.title.setToolTip(f"Terms for {title}\n{path}")
        self.setEnabled(True)
        self.save_notes()
        selected = self.selected_term()
        self._editing = None
        self.model.load(path)
        # Reading the same glossary again (another of the project's books):
        # stay on the term that was selected.
        row = self.model.find(selected.german) if selected is not None else None
        if row is not None:
            self.select_row(row)
        self._show_notes(self.terms.currentIndex())

    def add_term(self, term: Term) -> bool:
        """Add a term and select it; False if the glossary already has it."""
        self.save_notes()
        row, new = self.model.add(term)
        self.filter.clear()
        self.select_row(row)
        return new

    def add_blank(self) -> None:
        self.save_notes()
        row, _ = self.model.add(Term(""))
        self.filter.clear()
        index = self.select_row(row)
        self.terms.edit(index)

    def select_row(self, row: int) -> QModelIndex:
        index = self.proxy.mapFromSource(self.model.index(row, GERMAN))
        self.terms.setCurrentIndex(index)
        self.terms.scrollTo(index)
        return index

    def remove_selected(self) -> None:
        rows = [self.proxy.mapToSource(i).row() for i in self.terms.selectionModel().selectedRows()]
        if rows:
            self.save_notes()
            self._editing = None
            self.model.remove_rows(rows)
            self._show_notes(self.terms.currentIndex())

    def selected_term(self) -> Term | None:
        index = self.terms.currentIndex()
        if not index.isValid():
            return None
        return self.model.terms[self.proxy.mapToSource(index).row()]

    # Notes

    def _show_notes(self, current: QModelIndex, *_) -> None:
        self.save_notes()
        term = self.model.terms[self.proxy.mapToSource(current).row()] \
            if current.isValid() else None
        self._editing = term
        self.notes.blockSignals(True)
        self.notes.setPlainText(term.notes if term else "")
        self.notes.blockSignals(False)
        self.notes.setEnabled(term is not None)
        if term is None:
            self.notes_label.setText("Notes")
            self.notes.setPlaceholderText("Select a term to write its notes.")
        else:
            self.notes_label.setText(f"Notes on {term.german}")
            self.notes.setPlaceholderText(
                "Translations, examples, anything you're learning about it. Markdown.")

    def _on_notes_edited(self) -> None:
        self._save_timer.start()

    def save_notes(self) -> None:
        """Write the editor's text into its term, if it has changed."""
        self._save_timer.stop()
        term = self._editing
        if term is None or not any(t is term for t in self.model.terms):
            return
        text = self.notes.toPlainText()
        if text != term.notes:
            row = next(i for i, t in enumerate(self.model.terms) if t is term)
            self.model.set_notes(row, text)

    # Events

    def keyPressEvent(self, event) -> None:
        editing = self.terms.state() == QAbstractItemView.State.EditingState
        if self.terms.hasFocus() and not editing and (
                event.matches(QKeySequence.StandardKey.Delete)
                or event.key() == Qt.Key.Key_Backspace):
            self.remove_selected()
            return
        super().keyPressEvent(event)

    def _context_menu(self, pos) -> None:
        index = self.terms.indexAt(pos)
        if index.isValid():
            self.context_menu(index).exec(self.terms.viewport().mapToGlobal(pos))

    def context_menu(self, index: QModelIndex) -> QMenu:
        term = self.model.terms[self.proxy.mapToSource(index).row()]
        menu = QMenu(self)
        if term.page is not None:
            where = f"p. {term.page + 1}"
            if self._book_names.get(term.book):
                where += f" of {self._book_names[term.book]}"
            menu.addAction(f"Go to Where It Was Found ({where})",
                           lambda: self.page_requested.emit(term.book, term.page))
        menu.addAction("Rename", lambda: self.terms.edit(index))
        menu.addAction("Remove", self.remove_selected)
        return menu
