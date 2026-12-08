"""A glossary per book: German terms with the English the reader settled on.

Each book's glossary is a tab-separated text file (German, English, page),
so it can be opened in a spreadsheet or an editor as well as in the app.
"""

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal

HEADER = "German\tEnglish\tPage"
COLUMNS = ("German", "English", "Page")
GERMAN, ENGLISH, PAGE = range(3)


@dataclass
class Term:
    german: str
    english: str = ""
    page: int | None = None  # 0-based page it was taken from, if any


def _field(text: str) -> str:
    # Tabs and line breaks would split the row; nothing in a term needs them.
    return " ".join(text.split())


def parse_glossary(text: str) -> list[Term]:
    terms = []
    for line in text.splitlines():
        if not line.strip() or line == HEADER:
            continue
        german, english, page = (line.split("\t") + ["", ""])[:3]
        page_number = int(page) - 1 if page.strip().isdigit() else None
        terms.append(Term(german.strip(), english.strip(), page_number))
    return terms


def format_glossary(terms: list[Term]) -> str:
    lines = [HEADER]
    for term in terms:
        page = str(term.page + 1) if term.page is not None else ""
        lines.append(f"{_field(term.german)}\t{_field(term.english)}\t{page}")
    return "\n".join(lines) + "\n"


class GlossaryModel(QAbstractTableModel):
    """The open book's terms; every edit is saved straight away."""

    saved = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path: Path | None = None
        self.terms: list[Term] = []

    def load(self, path: Path) -> None:
        self.beginResetModel()
        self.path = path
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        self.terms = parse_glossary(text)
        self.endResetModel()

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(format_glossary(self.terms), encoding="utf-8")
        self.saved.emit()

    def find(self, german: str) -> int | None:
        key = german.casefold()
        return next((row for row, t in enumerate(self.terms) if t.german.casefold() == key), None)

    def add(self, term: Term) -> tuple[int, bool]:
        """Add a term unless it's there already; (its row, whether it's new)."""
        if term.german and (row := self.find(term.german)) is not None:
            return row, False
        row = len(self.terms)
        self.beginInsertRows(QModelIndex(), row, row)
        self.terms.append(term)
        self.endInsertRows()
        self.save()
        return row, True

    def remove_rows(self, rows: list[int]) -> None:
        for row in sorted(set(rows), reverse=True):
            self.beginRemoveRows(QModelIndex(), row, row)
            del self.terms[row]
            self.endRemoveRows()
        self.save()

    # Qt model interface

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.terms)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        term = self.terms[index.row()]
        column = index.column()
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            if column == GERMAN:
                return term.german
            if column == ENGLISH:
                return term.english
            if role == Qt.ItemDataRole.EditRole:  # sorts pages as numbers
                return term.page if term.page is not None else -1
            return str(term.page + 1) if term.page is not None else ""
        if role == Qt.ItemDataRole.ToolTipRole and column == PAGE and term.page is not None:
            return "Double-click to go to this page"
        return None

    def setData(self, index: QModelIndex, value, role=Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.EditRole or index.column() not in (GERMAN, ENGLISH):
            return False
        term = self.terms[index.row()]
        text = _field(str(value))
        if index.column() == GERMAN:
            term.german = text
        else:
            term.english = text
        self.dataChanged.emit(index, index)
        self.save()
        return True

    def flags(self, index: QModelIndex):
        flags = super().flags(index)
        if index.column() in (GERMAN, ENGLISH):
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags
