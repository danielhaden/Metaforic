"""The glossary pane: the open book's terms in an editable, filterable table."""

from pathlib import Path

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QSizePolicy,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from metaforic.glossary import BOOK, ENGLISH, GERMAN, PAGE, GlossaryModel, Term

FONT_SCALE = 0.85  # matches the library tree


class GlossaryPanel(QWidget):
    page_requested = Signal(str, int)  # book id ("" for the open book), page

    def __init__(self, parent=None):
        super().__init__(parent)
        self.model = GlossaryModel(self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.ItemDataRole.EditRole)  # pages sort as numbers
        self.proxy.setSortCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setFilterKeyColumn(-1)  # German or English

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
        self.filter.setPlaceholderText("Filter")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self.proxy.setFilterFixedString)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(GERMAN, Qt.SortOrder.AscendingOrder)
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.AnyKeyPressed
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(GERMAN, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(ENGLISH, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(PAGE, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(BOOK, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(GERMAN, 120)
        header.resizeSection(BOOK, 70)  # long titles elide; the tooltip has them
        font = self.table.font()
        font.setPointSizeF(font.pointSizeF() * FONT_SCALE)
        self.table.setFont(font)
        self.table.verticalHeader().setDefaultSectionSize(self.table.fontMetrics().height() + 6)
        self.table.doubleClicked.connect(self._on_double_clicked)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)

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
        layout.addWidget(self.table)
        self.setEnabled(False)

    def load(self, path: Path, title: str, book_names: dict[str, str] | None = None) -> None:
        """Show a glossary: a project's, with its books' names, or one book's."""
        self.model.load(path, book_names)
        self.title.setText(f"Glossary — {title}" if book_names is not None else "Glossary")
        self.title.setToolTip(f"Terms for {title}\n{path}")
        self.table.setColumnHidden(BOOK, book_names is None)
        self.setEnabled(True)

    def add_term(self, term: Term) -> bool:
        """Add a term and select it; False if the book already has it."""
        row, new = self.model.add(term)
        self.filter.clear()
        self.select_row(row)
        return new

    def add_blank(self) -> None:
        row, _ = self.model.add(Term(""))
        self.filter.clear()
        index = self.select_row(row)
        self.table.edit(index)

    def select_row(self, row: int) -> QModelIndex:
        index = self.proxy.mapFromSource(self.model.index(row, GERMAN))
        self.table.setCurrentIndex(index)
        self.table.scrollTo(index)
        return index

    def remove_selected(self) -> None:
        rows = [self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()]
        if rows:
            self.model.remove_rows(rows)

    def keyPressEvent(self, event) -> None:
        editing = self.table.state() == QAbstractItemView.State.EditingState
        if not editing and (event.matches(QKeySequence.StandardKey.Delete)
                            or event.key() == Qt.Key.Key_Backspace):
            self.remove_selected()
            return
        super().keyPressEvent(event)

    def _on_double_clicked(self, index: QModelIndex) -> None:
        if index.column() == PAGE:
            term = self.model.terms[self.proxy.mapToSource(index).row()]
            if term.page is not None:
                self.page_requested.emit(term.book, term.page)

    def _context_menu(self, pos) -> None:
        if not self.table.indexAt(pos).isValid():
            return
        menu = QMenu(self)
        menu.addAction("Remove", self.remove_selected)
        menu.exec(self.table.viewport().mapToGlobal(pos))
