"""Translation projects: folders that hold their books and everything made
from them.

A project is a folder in the library with a `metaforic.json` manifest:

    Locher-Ernst/
      metaforic.json        the books, each with an id that never changes
      Projektive Geometrie.pdf
      glossary.md           one glossary for the whole project
      links.tsv             links between points in its books
      conjugations.md       verb tables, filled in by hand
      learning.json         how the glossary's flashcards are going
      notes/<book id>/      each book's margin notes: one file per set
        Notes.txt           (one set per book for now)
        highlights.json     the passages marked in color
      .metaforic/           recognised text and the like; can be rebuilt

Books are copied in, so a project is complete on its own. Its files refer to
books by id rather than file name, so a book can be renamed without losing
anything. Books outside any project keep their files in data_dir(), as before.
"""

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from metaforic import config
from metaforic.conjugation import Conjugations
from metaforic.glossary import format_glossary, read_glossary

MANIFEST = "metaforic.json"
GLOSSARY = "glossary.md"
CONJUGATIONS = "conjugations.md"
# A book's margin notes come in named sets, one file each. Only this one is
# used so far; a book could later have several (study notes, translation
# notes) without the files moving.
DEFAULT_NOTES = "Notes"
NEW_PROJECT = "New Project"


def is_project(folder: Path) -> bool:
    return (folder / MANIFEST).is_file()


def is_own_file(path: Path) -> bool:
    """A Markdown file the app keeps in a project, rather than a book in it."""
    return path.name in (GLOSSARY, CONJUGATIONS) and is_project(path.parent)


def project_for(book: Path) -> "Project | None":
    """The project a book belongs to: the nearest folder above it with a manifest."""
    for folder in book.parents:
        if is_project(folder):
            return Project(folder)
    return None


def _slug(text: str) -> str:
    return re.sub(r"[^\w]+", "-", text.casefold()).strip("-") or "book"


def _unused(path: Path) -> Path:
    """path, or "name 2.pdf", "name 3.pdf"… whichever doesn't exist."""
    candidate, n = path, 1
    while candidate.exists():
        n += 1
        candidate = path.with_name(f"{path.stem} {n}{path.suffix}")
    return candidate


class Project:
    def __init__(self, root: Path):
        self.root = root
        try:
            body = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            body = {}
        self.books: list[dict] = body.get("books", [])

    @classmethod
    def create(cls, folder: Path) -> "Project":
        folder.mkdir(parents=True, exist_ok=True)
        project = cls(folder)
        project.save()
        return project

    @property
    def title(self) -> str:
        return self.root.name

    @property
    def glossary_path(self) -> Path:
        return self.root / GLOSSARY

    @property
    def learning_path(self) -> Path:
        return self.root / "learning.json"

    @property
    def conjugations_path(self) -> Path:
        return self.root / CONJUGATIONS

    @property
    def links_path(self) -> Path:
        return self.root / "links.tsv"

    def save(self) -> None:
        body = {"version": 1, "books": self.books}
        text = json.dumps(body, ensure_ascii=False, indent=2) + "\n"
        (self.root / MANIFEST).write_text(text, encoding="utf-8")

    def book_path(self, book_id: str) -> Path | None:
        entry = next((b for b in self.books if b["id"] == book_id), None)
        return self.root / entry["file"] if entry else None

    def book_names(self) -> dict[str, str]:
        """Each book's id and the name it's shown by."""
        return {b["id"]: Path(b["file"]).stem for b in self.books}

    def known_id(self, book: Path) -> str | None:
        """The book's id if it has been registered."""
        file = book.relative_to(self.root).as_posix()
        return next((b["id"] for b in self.books if b["file"] == file), None)

    def book_id(self, book: Path) -> str:
        """The book's id, registering it first if it was put in the folder by hand."""
        if known := self.known_id(book):
            return known
        file = book.relative_to(self.root).as_posix()
        taken = {b["id"] for b in self.books}
        book_id, n = _slug(book.stem), 1
        while book_id in taken:
            n += 1
            book_id = f"{_slug(book.stem)}-{n}"
        self.books.append({"id": book_id, "file": file})
        self.save()
        return book_id

    def notes_path(self, book_id: str, name: str = DEFAULT_NOTES) -> Path:
        return self.root / "notes" / book_id / f"{name}.txt"

    def notes_sets(self, book_id: str) -> dict[str, Path]:
        """A book's sets of margin notes by name, the default first, whether
        or not it has been written yet."""
        sets = {DEFAULT_NOTES: self.notes_path(book_id)}
        folder = self.root / "notes" / book_id
        if folder.is_dir():
            for file in sorted(folder.glob("*.txt")):
                sets.setdefault(file.stem, file)
        return sets

    def highlights_path(self, book_id: str) -> Path:
        return self.root / "notes" / book_id / "highlights.json"

    def text_cache_path(self, book_id: str) -> Path:
        return self.root / ".metaforic" / "text" / f"{book_id}.json"

    def pages_path(self, book_id: str) -> Path:
        return self.root / ".metaforic" / "pages" / f"{book_id}.pdf"

    def add_book(self, source: Path) -> Path:
        """Copy a book into the project, bringing its notes, highlights,
        recognised text, and glossary terms along. Returns the copy's path."""
        name = source.name if source.suffix else f"{source.name}.pdf"
        destination = _unused(self.root / name)
        shutil.copy2(source, destination)
        book_id = self.book_id(destination)
        for old, new in ((config.notes_path(source), self.notes_path(book_id)),
                         (config.highlights_path(source), self.highlights_path(book_id)),
                         (config.text_cache_path(source), self.text_cache_path(book_id))):
            if old.is_file() and not new.exists():
                new.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(old, new)
        self.merge_glossary(config.glossary_path(source), book_id)
        self.merge_conjugations(config.conjugations_path(source))
        return destination

    def merge_conjugations(self, source: Path) -> int:
        """Add another file's verbs that this project lacks; how many were added."""
        incoming = Conjugations(source)
        if not incoming.verbs:
            return 0
        mine = Conjugations(self.conjugations_path)
        added = [v for v in incoming.verbs if mine.find(v.name) is None]
        mine.verbs += added
        mine.save()
        return len(added)

    def merge_glossary(self, source: Path, book_id: str = "") -> int:
        """Add another glossary's terms that this one lacks; how many were added."""
        incoming = read_glossary(source)
        if not incoming:
            return 0
        path = self.glossary_path
        terms = read_glossary(path)
        known = {t.german.casefold() for t in terms}
        added = 0
        for term in incoming:
            if term.german.casefold() in known:
                continue
            term.book = term.book or book_id
            terms.append(term)
            known.add(term.german.casefold())
            added += 1
        path.write_text(format_glossary(terms), encoding="utf-8")
        return added


@dataclass
class Storage:
    """Where one book's notes, glossary, and recognised text are kept."""

    notes_sets: dict[str, Path]  # set name → file, the default first
    glossary: Path
    text_cache: Path
    pages: Path  # a Markdown book, typeset; unused for a PDF
    highlights: Path
    project: Project | None = None
    book_id: str = ""
    conjugations: Path | None = None
    learning: Path | None = None

    @property
    def notes(self) -> Path:
        """The set of margin notes shown: for now always the default."""
        return self.notes_sets[DEFAULT_NOTES]


def storage_for(book: Path) -> Storage:
    project = project_for(book)
    if project is None:
        # Books outside projects keep the single file they've always had.
        return Storage({DEFAULT_NOTES: config.notes_path(book)}, config.glossary_path(book),
                       config.text_cache_path(book), config.pages_path(book),
                       config.highlights_path(book),
                       conjugations=config.conjugations_path(book),
                       learning=config.learning_path(book))
    book_id = project.book_id(book)
    return Storage(project.notes_sets(book_id), project.glossary_path,
                   project.text_cache_path(book_id), project.pages_path(book_id),
                   project.highlights_path(book_id), project, book_id,
                   project.conjugations_path, project.learning_path)
