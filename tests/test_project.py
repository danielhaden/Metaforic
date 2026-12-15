import json

import pytest
from PySide6.QtCore import Qt

from metaforic import config
from metaforic.glossary import Term, format_glossary, parse_glossary
from metaforic.library import LibraryPanel
from metaforic.main_window import MainWindow
from metaforic.project import MANIFEST, Project, project_for, storage_for

from test_library import names, wait_for


@pytest.fixture
def book(tmp_path):
    shelf = tmp_path / "biblio"
    shelf.mkdir()
    path = shelf / "Raumesgeometrie"  # no extension, like some in ~/biblio
    path.write_bytes(b"%PDF-1.4\n")
    return path


def test_books_outside_projects_keep_their_files_in_data_dir(book):
    storage = storage_for(book)
    assert storage.project is None
    assert storage.notes == config.notes_path(book)
    assert storage.glossary == config.glossary_path(book)


def test_adding_a_book_copies_it_with_its_notes_and_glossary(tmp_path, book):
    config.notes_path(book).parent.mkdir(parents=True)
    config.notes_path(book).write_text("--- p. 3, 10.0% ---\nEin Punkt.\n", encoding="utf-8")
    config.glossary_path(book).parent.mkdir(parents=True)
    config.glossary_path(book).write_text(format_glossary([Term("Leib", "body", 2)]),
                                          encoding="utf-8")

    project = Project.create(tmp_path / "study" / "Locher-Ernst")
    copy = project.add_book(book)
    assert copy == project.root / "Raumesgeometrie.pdf" and copy.read_bytes() == book.read_bytes()
    assert book.is_file()  # copied, not moved
    assert project.add_book(book).name == "Raumesgeometrie 2.pdf"

    manifest = json.loads((project.root / MANIFEST).read_text(encoding="utf-8"))
    assert manifest["books"] == [
        {"id": "raumesgeometrie", "file": "Raumesgeometrie.pdf"},
        {"id": "raumesgeometrie-2", "file": "Raumesgeometrie 2.pdf"},
    ]
    storage = storage_for(copy)
    assert storage.project.root == project.root and storage.book_id == "raumesgeometrie"
    assert storage.notes == project.root / "notes" / "raumesgeometrie" / "Notes.txt"
    assert "Ein Punkt." in storage.notes.read_text(encoding="utf-8")
    assert storage.glossary == project.root / "glossary.md"
    # Both copies brought the same term; the project keeps it once.
    assert parse_glossary(storage.glossary.read_text(encoding="utf-8")) == [
        Term("Leib", "body", 2, "raumesgeometrie")
    ]


def test_a_pdf_dropped_into_a_project_gets_registered(tmp_path):
    project = Project.create(tmp_path / "P")
    (project.root / "Sub").mkdir()
    dropped = project.root / "Sub" / "Übersetzung.pdf"
    dropped.write_bytes(b"%PDF-1.4\n")
    assert storage_for(dropped).book_id == "übersetzung"
    assert Project(project.root).book_path("übersetzung") == dropped
    assert project_for(dropped).root == project.root


def test_library_makes_projects_and_adds_books(app, tmp_path, book, monkeypatch):
    shelf = tmp_path / "study"
    shelf.mkdir()
    (shelf / "Loose.pdf").write_bytes(b"%PDF-1.4\n")
    panel = LibraryPanel(shelf)
    panel.resize(300, 400)
    panel.show()
    assert wait_for(app, lambda: names(panel) == ["Loose.pdf"])

    blank = panel.tree.viewport().rect().bottomLeft()
    blank.setY(blank.y() - 2)
    texts = [a.text() for a in panel.context_menu(blank).actions()]
    assert texts == ["New Folder", "New Project"]
    panel.context_menu(blank).actions()[1].trigger()
    folder = shelf / "New Project"
    assert (folder / MANIFEST).is_file()
    assert wait_for(app, lambda: "New Project" in names(panel))
    index = panel.tree.currentIndex()
    assert panel._path(index) == folder
    assert index.data(Qt.ItemDataRole.FontRole).bold()

    # Inside a project: add books to it, not another project.
    pos = panel.tree.visualRect(index).center()
    texts = [a.text() for a in panel.context_menu(pos).actions()]
    assert texts == ["New Folder", "Add Book to “New Project”…", "Rename Folder"]
    monkeypatch.setattr("metaforic.library.QFileDialog.getOpenFileName",
                        lambda *args: (str(book), ""))
    chosen = []
    panel.book_chosen.connect(chosen.append)
    panel.context_menu(pos).actions()[1].trigger()
    assert chosen == [folder / "Raumesgeometrie.pdf"]


def test_project_glossary_spans_books_and_jumps_between_them(app, tmp_path):
    if not config.DEFAULT_BOOK.is_file():
        pytest.skip("default book not in ~/biblio")
    project = Project.create(tmp_path / "study" / "Locher-Ernst")
    first = project.root / "Erste.pdf"
    second = project.root / "Zweite.pdf"
    first.symlink_to(config.DEFAULT_BOOK)
    second.symlink_to(config.DEFAULT_BOOK)

    window = MainWindow()
    window.show()
    window.open_book(first)
    window.add_to_glossary(Term("Leib", page=20))
    window.open_book(second)
    window.add_to_glossary(Term("Ebene", page=5))
    panel = window.glossary
    assert [(t.german, t.book) for t in panel.model.terms] == [("Leib", "erste"), ("Ebene", "zweite")]
    leib = panel.proxy.mapFromSource(panel.model.index(0, 0))
    menu = panel.context_menu(leib)
    assert menu.actions()[0].text() == "Go to Where It Was Found (p. 21 of Erste)"
    menu.actions()[0].trigger()
    assert window.viewer.path == first and window.viewer.current_page == 20



def test_a_book_has_one_set_of_notes_now_and_room_for_more(tmp_path):
    project = Project.create(tmp_path / "P")
    book = project.root / "Buch.pdf"
    book.write_bytes(b"%PDF-1.4\n")
    storage = storage_for(book)
    assert list(storage.notes_sets) == ["Notes"]
    assert storage.notes == project.root / "notes" / "buch" / "Notes.txt"
    # A second set is just another file beside it; the default stays first.
    (project.root / "notes" / "buch").mkdir(parents=True)
    (project.root / "notes" / "buch" / "Translation.txt").write_text("", encoding="utf-8")
    assert list(storage_for(book).notes_sets) == ["Notes", "Translation"]
    assert storage_for(book).notes == storage.notes
