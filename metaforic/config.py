"""Paths and persistent settings."""

from pathlib import Path

from PySide6.QtCore import QSettings

ORGANIZATION = "Metaforic"
APPLICATION = "Metaforic"

LIBRARY_DIR = Path.home() / "biblio"

# The book Metaforic opens on first launch, before anything has been opened.
DEFAULT_BOOK = LIBRARY_DIR / "Projektive Geometrie - Louis Locher-Ernst.pdf"


def settings() -> QSettings:
    return QSettings(ORGANIZATION, APPLICATION)


def last_book() -> Path | None:
    """The book open when the app last closed, falling back to the default."""
    stored = settings().value("reader/last_book", "", type=str)
    for candidate in (Path(stored) if stored else None, DEFAULT_BOOK):
        if candidate is not None and candidate.is_file():
            return candidate
    return None


def remember_book(path: Path) -> None:
    settings().setValue("reader/last_book", str(path))


def last_page(path: Path) -> int:
    return settings().value(f"pages/{_key(path)}", 0, type=int)


def remember_page(path: Path, page: int) -> None:
    settings().setValue(f"pages/{_key(path)}", page)


def _key(path: Path) -> str:
    # QSettings treats "/" as a group separator, so flatten the path.
    return str(path).replace("/", "|")
