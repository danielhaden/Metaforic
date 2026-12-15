"""A glossary: German terms, each with the reader's own notes in Markdown.

A glossary is one Markdown file, so it reads well anywhere and can be copied
from one project to another. Each term is a second-level heading, and its
notes (translations, examples, whatever is being learned) follow it:

    # Glossary

    ## Leib
    <!-- from projektive-geometrie, p. 21 -->

    the living body, as against *Körper*

A comment under the heading records where the term was first met, which the
app keeps but doesn't show. A project has one glossary for all its books; a
book outside a project has its own.

Glossaries used to be tab-separated files (German, English, page, book);
those are still read, the English becoming the notes.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal

TITLE = "# Glossary"
GERMAN = 0
# Item data role for what the filter searches: the term and its notes.
SEARCH_ROLE = Qt.ItemDataRole.UserRole + 1

_SOURCE = re.compile(r"^<!--\s*from\s+(?P<book>[^,]*?)\s*(?:,?\s*p\.\s*(?P<page>\d+))?\s*-->$")
_TSV_HEADER = ["German", "English", "Page"]


@dataclass
class Term:
    german: str
    notes: str = ""  # Markdown
    page: int | None = None  # 0-based page it was first met on, if any
    book: str = ""  # the id of the project book it was met in, if any


def _line(text: str) -> str:
    return " ".join(text.split())


def _source_comment(term: Term) -> str:
    parts = [term.book] if term.book else []
    if term.page is not None:
        parts.append(f"p. {term.page + 1}")
    return f"<!-- from {', '.join(parts)} -->" if parts else ""


def parse_glossary(text: str) -> list[Term]:
    """Terms from a Markdown glossary, or from an older tab-separated one."""
    lines = text.splitlines()
    if lines and lines[0].split("\t")[:3] == _TSV_HEADER:
        return _parse_tsv(lines)
    terms: list[Term] = []
    current: Term | None = None
    body: list[str] = []

    def close() -> None:
        if current is None:
            return
        notes = "\n".join(body).strip()
        first, _, rest = notes.partition("\n")
        if match := _SOURCE.match(first.strip()):
            current.book = match["book"] or ""
            current.page = int(match["page"]) - 1 if match["page"] else None
            notes = rest.strip()
        current.notes = notes

    for line in lines:
        if line.startswith("## "):
            close()
            german = _line(line[3:])
            current = Term(german) if german else None
            if current is not None:
                terms.append(current)
            body = []
        elif current is not None:
            body.append(line)
    close()
    return terms


def _parse_tsv(lines: list[str]) -> list[Term]:
    terms = []
    for line in lines[1:]:
        if not line.strip():
            continue
        german, english, page, book = (line.split("\t") + ["", "", ""])[:4]
        page_number = int(page) - 1 if page.strip().isdigit() else None
        terms.append(Term(german.strip(), english.strip(), page_number, book.strip()))
    return terms


def read_glossary(path: Path) -> list[Term]:
    """A glossary's terms, from its Markdown file or, failing that, an older
    tab-separated one beside it."""
    for candidate in (path, path.with_suffix(".tsv")):
        if candidate.is_file():
            return parse_glossary(candidate.read_text(encoding="utf-8"))
    return []


def format_glossary(terms: list[Term]) -> str:
    parts = [TITLE]
    for term in terms:
        section = [f"## {_line(term.german)}"]
        if comment := _source_comment(term):
            section.append(comment)
        notes = _demote_headings(term.notes.strip())
        if notes:
            section += ["", notes]
        parts.append("\n".join(section))
    return "\n\n".join(parts) + "\n"


def _demote_headings(notes: str) -> str:
    """A heading at the top two levels in a term's notes would read back as
    the glossary's title or a new term; make it a third-level one."""
    return re.sub(r"^#{1,2}(?=\s)", "###", notes, flags=re.MULTILINE)


class GlossaryModel(QAbstractTableModel):
    """The terms of the open book or its project, saved as they change."""

    saved = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path: Path | None = None
        self.terms: list[Term] = []

    def load(self, path: Path) -> None:
        """Read a glossary, converting an older tab-separated one beside it."""
        self.beginResetModel()
        self.path = path
        self.terms = read_glossary(path)
        self.endResetModel()
        if self.terms and not path.is_file():
            self.save()  # converted; the old file stays, untouched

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

    def set_notes(self, row: int, notes: str, save: bool = True) -> None:
        self.terms[row].notes = notes
        index = self.index(row, GERMAN)
        self.dataChanged.emit(index, index, [SEARCH_ROLE])
        if save:
            self.save()

    # Qt model interface

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.terms)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else 1

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return "German"
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        term = self.terms[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return term.german
        if role == SEARCH_ROLE:
            return f"{term.german}\n{term.notes}"
        return None

    def setData(self, index: QModelIndex, value, role=Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.EditRole:
            return False
        self.terms[index.row()].german = _line(str(value))
        self.dataChanged.emit(index, index)
        self.save()
        return True

    def flags(self, index: QModelIndex):
        return super().flags(index) | Qt.ItemFlag.ItemIsEditable
