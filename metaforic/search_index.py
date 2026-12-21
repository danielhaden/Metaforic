"""The library's search index: every book's text, a page at a time, in SQLite.

There's one index for the whole library, in data_dir(). It only ever copies
from the books, so it can be deleted and is built again. `Indexer` brings it up
to date in the background: it reads books that are new or have changed, and
forgets ones that have gone.

A PDF is read from the text inside it. One that has none, or whose umlauts were
lost, is read with text recognition instead, after everything else since that
takes about a second a page; it carries on where it stopped the next time.
"""

import os
import re
import sqlite3
import tempfile
import time
import unicodedata
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtPdf import QPdfDocument

from metaforic import config, ocr, typeset
from metaforic.journal import is_journal
from metaforic.library import is_book
from metaforic.project import is_own_file, is_project, project_for
from metaforic.search_text import (
    Match,
    PageText,
    Query,
    from_embedded,
    from_words,
    lost_umlauts,
    snippet,
)
from metaforic.text_layer import load_words

VERSION = 1  # raise when what's kept changes, so the index is built again
PAGES_PER_BOOK = 1_000_000  # a page's row is book id × this + page number
MANY_FORMS = 2000  # past this many different words, reading every page is quicker
JUST_CHANGED = 10  # seconds; a file this new may still be being copied in

_SCHEMA = """
CREATE TABLE books(
    id INTEGER PRIMARY KEY, path TEXT UNIQUE, stamp TEXT, done INTEGER, problem TEXT);
CREATE VIRTUAL TABLE pages USING fts5(text, tokenize = "unicode61 remove_diacritics 0");
CREATE VIRTUAL TABLE forms USING fts5vocab(pages, 'row');
"""


def natural(path: Path) -> list:
    """Sorts "GA 9" before "GA 10"."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part)
            for part in re.split(r"(\d+)", str(path).casefold()) if part]


def books_in(root: Path) -> list[Path]:
    """Every book in the library, as the library tree shows them."""
    found = []
    for folder, folders, files in os.walk(root):
        here = Path(folder)
        project = is_project(here)
        folders[:] = [f for f in folders if f[0] != "." and not (project and f == "notes")
                      and not is_journal(here / f)]
        found += [here / f for f in files
                  if f[0] != "." and is_book(here / f) and not is_own_file(here / f)]
    return sorted(found, key=natural)


def folders_in(root: Path) -> list[Path]:
    """The folders where books could appear."""
    found = []
    for folder, folders, _ in os.walk(root):
        folders[:] = [f for f in folders if f[0] != "." and f != "notes"
                      and not is_journal(os.path.join(folder, f))]
        found.append(Path(folder))
    return found


def _stamp(book: Path) -> str:
    """Changes when the book does, or the way it's laid out."""
    stat = book.stat()
    layout = typeset.LAYOUT_VERSION if typeset.is_markdown(book) else 0
    return f"{layout}:{stat.st_mtime_ns}:{stat.st_size}"


def connect() -> sqlite3.Connection:
    """The index, made first if it's missing, damaged, or from another version."""
    path = config.search_index_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    for fresh in (False, True):
        if fresh:
            for suffix in ("", "-wal", "-shm"):
                path.with_name(path.name + suffix).unlink(missing_ok=True)
        db = sqlite3.connect(path, timeout=30)
        try:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == VERSION:
                db.execute("SELECT count(*) FROM books").fetchone()
                return db
            if version == 0 and not db.execute("SELECT name FROM sqlite_master").fetchone():
                db.execute("PRAGMA journal_mode = WAL")  # so searching never waits
                db.executescript(_SCHEMA + f"PRAGMA user_version = {VERSION};")
                return db
        except sqlite3.OperationalError:
            db.close()
            if fresh or not path.is_file():
                raise
            continue
        except sqlite3.DatabaseError:
            pass
        db.close()
    raise sqlite3.DatabaseError("the search index could not be made")


# Searching

@dataclass
class Found:
    """A book with matches."""

    book: Path
    key: int
    pages: dict[int, int] = field(default_factory=dict)  # page → matches on it

    @property
    def count(self) -> int:
        return sum(self.pages.values())


@dataclass(frozen=True)
class Hit:
    page: int
    place: int  # which of the page's matches, from 0
    context: tuple[str, str, str]  # before, the match, after


class SearchIndex:
    def __init__(self):
        self.db = connect()

    def close(self) -> None:
        self.db.close()

    def books(self) -> list[tuple[Path, bool, str]]:
        """(book, fully read, what went wrong) for every book known."""
        return [(Path(path), bool(done), problem) for path, done, problem in
                self.db.execute("SELECT path, done, problem FROM books")]

    def search(self, query: Query) -> list[Found]:
        """The books with the query in them, in the library's order."""
        if not query.words:
            return []
        paths = dict(self.db.execute("SELECT id, path FROM books"))
        wanted = self._candidates(query)
        rows = (self.db.execute("SELECT rowid, text FROM pages") if wanted is None else
                self.db.execute("SELECT rowid, text FROM pages WHERE pages MATCH ?", (wanted,))
                if wanted else ())
        found: dict[int, Found] = {}
        for row, text in rows:
            key, page = divmod(row, PAGES_PER_BOOK)
            if key in paths and (spans := query.spans(text)):
                book = found.setdefault(key, Found(Path(paths[key]), key))
                book.pages[page] = len(spans)
        return sorted(found.values(), key=lambda f: natural(f.book))

    def hits(self, query: Query, found: Found) -> list[Hit]:
        """Each match in one of the books found, with the text around it."""
        first = found.key * PAGES_PER_BOOK
        hits = []
        for page in sorted(found.pages):
            row = self.db.execute(
                "SELECT text FROM pages WHERE rowid = ?", (first + page,)).fetchone()
            if row is not None:
                hits += [Hit(page, place, snippet(row[0], *span))
                         for place, span in enumerate(query.spans(row[0]))]
        return hits

    def _candidates(self, query: Query) -> str | None:
        """The pages worth reading, as an FTS5 query: "" for none, and None
        when it's quicker to read them all."""
        if query.match != Match.CONTAINS:
            phrase = " ".join(query.words)
            return f'"{phrase}"' + (" *" if query.match == Match.STARTS else "")
        each = []
        for word in query.words:
            forms = [form for form, in self.db.execute(
                "SELECT term FROM forms WHERE instr(term, ?) LIMIT ?", (word, MANY_FORMS + 1))]
            if not forms:
                return ""
            if len(forms) <= MANY_FORMS:
                each.append("(" + " OR ".join(f'"{form}"' for form in forms) + ")")
        return " AND ".join(each) if each else None


# Indexing

class Indexer(QThread):
    """Brings the index up to date with the library, then stops."""

    progress = Signal(str)
    caught_up = Signal(bool, bool)  # whether anything changed; whether to look again soon

    def __init__(self, root: Path, parent=None):
        super().__init__(parent)
        self.root = root
        self.error = ""

    def stop(self) -> None:
        """Stop after the book or page being read, and wait for that."""
        self.requestInterruption()
        self.wait()

    def run(self) -> None:
        try:
            with closing(connect()) as db:
                changed, fresh = self._update(db)
        except (sqlite3.Error, OSError) as problem:
            self.error = str(problem)
            changed = fresh = False
        self.caught_up.emit(changed, fresh)

    def _update(self, db: sqlite3.Connection) -> tuple[bool, bool]:
        if not self.root.is_dir():  # an unplugged disk isn't an empty library
            return False, False
        changed = fresh = False
        known = {path: (key, stamp, done) for key, path, stamp, done in
                 db.execute("SELECT id, path, stamp, done FROM books")}
        todo = []
        for book in books_in(self.root):
            try:
                stamp = _stamp(book)
                fresh = fresh or abs(time.time() - book.stat().st_mtime) < JUST_CHANGED
            except OSError:
                continue  # gone again already
            key, old, done = known.pop(str(book), (None, "", 0))
            if old != stamp:
                todo.append((book, key, stamp))
            elif not done:
                todo.append((book, key, None))  # partly recognised
        for key, *_ in known.values():
            with db:
                self._forget(db, key)
            changed = True

        to_recognise = []
        for n, (book, key, stamp) in enumerate(todo, 1):
            if self.isInterruptionRequested():
                return changed, False
            if stamp is None:
                to_recognise.append((book, key))
                continue
            self.progress.emit(f"Indexing {n} of {len(todo)}: {book.stem}")
            pages, problem = self._read(book)
            with db:
                if key is not None:
                    self._forget(db, key)
                key = db.execute(
                    "INSERT INTO books(path, stamp, done, problem) VALUES (?, ?, ?, ?)",
                    (str(book), stamp, pages is not None, problem)).lastrowid
                for page, text in enumerate(pages or []):
                    self._add(db, key, page, text)
            changed = True
            if pages is None:
                to_recognise.append((book, key))
        if to_recognise and ocr.available():
            for book, key in to_recognise:
                if self.isInterruptionRequested():
                    break
                changed = self._recognise(db, book, key) or changed
        return changed, fresh

    @staticmethod
    def _forget(db: sqlite3.Connection, key: int) -> None:
        db.execute("DELETE FROM pages WHERE rowid BETWEEN ? AND ?",
                   (key * PAGES_PER_BOOK, (key + 1) * PAGES_PER_BOOK - 1))
        db.execute("DELETE FROM books WHERE id = ?", (key,))

    @staticmethod
    def _add(db: sqlite3.Connection, key: int, page: int, text: str) -> None:
        db.execute("INSERT INTO pages(rowid, text) VALUES (?, ?)",
                   (key * PAGES_PER_BOOK + page, unicodedata.normalize("NFC", text)))

    def _read(self, book: Path) -> tuple[list[str] | None, str]:
        """(each page's text, what went wrong); None for a PDF whose text
        needs recognising."""
        if typeset.is_markdown(book):
            try:
                return [page.text for page in _markdown_pages(book)], ""
            except (OSError, UnicodeDecodeError):
                return [], "could not be read"
        document = QPdfDocument()
        try:
            if document.load(str(book)) != QPdfDocument.Error.None_:
                return [], "could not be opened"
            pages = [from_embedded(document.getAllText(page).text()).text
                     for page in range(document.pageCount())]
        finally:
            document.close()
        empty = sum(len(page.strip()) < 20 for page in pages)
        if empty > len(pages) / 2 or lost_umlauts(" ".join(pages)):
            return None, "its text has to be recognised first"
        return pages, ""

    def _recognise(self, db: sqlite3.Connection, book: Path, key: int) -> bool:
        """Read a book with text recognition, a page at a time, using pages
        the reader has already recognised. Whether any were added."""
        first = key * PAGES_PER_BOOK
        have = {row - first for row, in db.execute(
            "SELECT rowid FROM pages WHERE rowid BETWEEN ? AND ?",
            (first, first + PAGES_PER_BOOK - 1))}
        read = load_words(_text_cache(book))
        added = False
        document = QPdfDocument()
        try:
            if document.load(str(book)) != QPdfDocument.Error.None_:
                return False
            count = document.pageCount()
            for page in range(count):
                if page in have:
                    continue
                if self.isInterruptionRequested():
                    return added
                self.progress.emit(f"Recognising page {page + 1} of {count}: {book.stem}")
                words = read.get(page)
                if words is None:
                    try:
                        words = ocr.recognise_page(document, page)
                    except Exception:  # a page Vision can't read
                        words = []
                with db:
                    self._add(db, key, page, from_words(words).text)
                added = True
            with db:
                db.execute("UPDATE books SET done = 1, problem = '' WHERE id = ?", (key,))
        finally:
            document.close()
        return True


def _text_cache(book: Path) -> Path:
    project = project_for(book)
    known = project.known_id(book) if project is not None else None
    return project.text_cache_path(known) if known else config.text_cache_path(book)


def _markdown_pages(book: Path) -> list[PageText]:
    """The book's pages as it's laid out for reading, which is kept so it opens
    at once. A book its project hasn't registered yet is only laid out here:
    that's left to opening it."""
    project = project_for(book)
    known = project.known_id(book) if project is not None else None
    with tempfile.TemporaryDirectory() as scratch:
        if project is None:
            pages, cache = config.pages_path(book), config.text_cache_path(book)
        elif known:
            pages, cache = project.pages_path(known), project.text_cache_path(known)
        else:
            pages, cache = Path(scratch) / "pages.pdf", Path(scratch) / "text.json"
        typeset.typeset(book, pages, cache)
        words = load_words(cache)
    return [from_words(words[page]) for page in sorted(words)]
