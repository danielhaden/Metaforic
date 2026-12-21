"""Paths and persistent settings."""

import json
import os
from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths

ORGANIZATION = "Metaforic"
APPLICATION = "Metaforic"

# The folder the library tree shows, where project folders live, until
# another is chosen.
LIBRARY_DIR = Path.home() / "study"

# The book Metaforic opens on first launch, before anything has been opened.
DEFAULT_BOOK = Path.home() / "biblio" / "Projektive Geometrie - Louis Locher-Ernst.pdf"


def data_dir() -> Path:
    """Where Metaforic keeps its own files; METAFORIC_DATA_DIR overrides it."""
    if override := os.environ.get("METAFORIC_DATA_DIR"):
        return Path(override)
    # GenericDataLocation, since AppDataLocation nests organization/application.
    location = QStandardPaths.StandardLocation.GenericDataLocation
    return Path(QStandardPaths.writableLocation(location)) / APPLICATION


def notes_path(book: Path) -> Path:
    return data_dir() / "notes" / f"{book.name}.txt"


def highlights_path(book: Path) -> Path:
    return data_dir() / "highlights" / f"{book.name}.json"


def highlight_color() -> str:
    """The color last highlighted with."""
    return settings().value("reader/highlight_color", "", type=str)


def remember_highlight_color(color: str) -> None:
    settings().setValue("reader/highlight_color", color)


def ding_source_path() -> Path:
    """Where the Ding de-en dictionary file is expected (it isn't bundled)."""
    return data_dir() / "dictionaries" / "de-en.txt.gz"


def dictionary_index_path() -> Path:
    return data_dir() / "dictionaries" / "de-en.sqlite"


def conjugations_path(book: Path) -> Path:
    return data_dir() / "conjugations" / f"{book.name}.md"


def learning_path(book: Path) -> Path:
    """How the flashcards from a lone book's glossary are going."""
    return data_dir() / "learning" / f"{book.name}.json"


def voices_dir() -> Path:
    """Where Piper voices are expected (they aren't bundled)."""
    return data_dir() / "voices"


def speech_cache_dir() -> Path:
    """Spoken words, kept so each is synthesised only once."""
    return data_dir() / "speech"


def glossary_path(book: Path) -> Path:
    return data_dir() / "glossaries" / f"{book.name}.md"


def text_cache_path(book: Path) -> Path:
    """The book's recognised words, so each page is only read once."""
    return data_dir() / "text" / f"{book.name}.json"


def pages_path(book: Path) -> Path:
    """A Markdown book's pages, once typeset."""
    return data_dir() / "pages" / f"{book.name}.pdf"


def search_index_path() -> Path:
    """The text of every book in the library, for searching."""
    return data_dir() / "search.sqlite"


# The Pollen website the Site tab shows, until another is chosen.
SITE_DIR = Path.home() / "projects" / "steiner-parallel"


def site_root() -> Path:
    stored = settings().value("site/root", "", type=str)
    return Path(stored) if stored else SITE_DIR


def remember_site_root(path: Path) -> None:
    settings().setValue("site/root", str(path))


def journal_root() -> Path:
    """The journal's folder: at first a Journal folder in the library."""
    stored = settings().value("journal/root", "", type=str)
    return Path(stored) if stored else library_root() / "Journal"


def remember_journal_root(path: Path) -> None:
    settings().setValue("journal/root", str(path))


def settings() -> QSettings:
    # QSettings(org, app) would always use the native store; going through
    # defaultFormat() lets tests redirect settings to a scratch INI file.
    return QSettings(QSettings.defaultFormat(), QSettings.Scope.UserScope,
                     ORGANIZATION, APPLICATION)


def library_root() -> Path:
    stored = settings().value("library/root", "", type=str)
    if stored and Path(stored).is_dir():
        return Path(stored)
    LIBRARY_DIR.mkdir(exist_ok=True)
    return LIBRARY_DIR


def remember_library_root(path: Path) -> None:
    settings().setValue("library/root", str(path))


def last_book() -> Path | None:
    """The book open when the app last closed, falling back to the default."""
    stored = settings().value("reader/last_book", "", type=str)
    for candidate in (Path(stored) if stored else None, DEFAULT_BOOK):
        if candidate is not None and candidate.is_file():
            return candidate
    return None


def remember_book(path: Path) -> None:
    settings().setValue("reader/last_book", str(path))


def last_view(path: Path) -> dict:
    """Where the book was left, as PdfViewer.view() gives it."""
    s = settings()
    try:
        view = json.loads(s.value(f"views/{_key(path)}", "", type=str))
    except ValueError:
        view = None
    if isinstance(view, dict):
        return view
    # Before views, only the page was kept.
    return {"position": float(s.value(f"pages/{_key(path)}", 0, type=int))}


def remember_view(path: Path, view: dict) -> None:
    settings().setValue(f"views/{_key(path)}", json.dumps(view))


def _key(path: Path) -> str:
    # QSettings treats "/" as a group separator, so flatten the path.
    return str(path).replace("/", "|")


def beside_book(reader: str = "beside") -> Path | None:
    """The book open in a reader beside the main one ("beside", or "third"
    to its right) when the app last closed, if any."""
    stored = settings().value(f"reader/{reader}_book", "", type=str)
    return Path(stored) if stored and Path(stored).is_file() else None


def remember_beside_book(path: Path | None, reader: str = "beside") -> None:
    settings().setValue(f"reader/{reader}_book", str(path) if path else "")
