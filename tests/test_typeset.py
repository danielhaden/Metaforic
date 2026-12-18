import json

import pytest

from metaforic.library import LibraryPanel, is_book
from metaforic.main_window import MainWindow
from metaforic.project import Project, storage_for
from metaforic.text_layer import join_words
from metaforic.typeset import PAGE, typeset
from tests.test_library import names, wait_for

LECTURE = """# Das Karma

Die *Ursache* liegt früher.

- erster Punkt
- zweiter Punkt

| Deutsch | English |
|---|---|
| das Schicksal | fate |

> Ein Zitat.

""" + "\n\n".join(f"Absatz {n}: " + "Die Wirkung folgt der Ursache nach. " * 12 for n in range(30))


@pytest.fixture
def project(app, tmp_path):
    project = Project.create(tmp_path / "shelf" / "GA 120")
    (project.root / "Vortrag.md").write_text(LECTURE, encoding="utf-8")
    return project


@pytest.fixture
def window(app):
    window = MainWindow()
    window.resize(1200, 800)
    window.show()
    return window


def all_words(viewer):
    return [w for page in range(viewer.page_count) for w in viewer.text_layer.words(page)]


def test_opens_as_pages_with_exact_words(window, project):
    book = project.root / "Vortrag.md"
    assert window.open_book(book)
    viewer = window.viewer
    assert viewer.path == book
    assert viewer.page_count > 3
    words = all_words(viewer)
    text = [w.text for w in words]
    assert text[:6] == ["Das", "Karma", "Die", "Ursache", "liegt", "früher."]
    assert text.count("Absatz") == 30 and text.count("Wirkung") == 360
    for word in words:
        x0, top, x1, bottom = word.rect
        assert 0 < x0 < x1 < PAGE.width() and 0 < top < bottom < PAGE.height()


def test_words_sit_where_the_ink_is(window, project):
    """A word's box has ink in it, and the gap just after it has none."""
    from PySide6.QtCore import QSize
    window.open_book(project.root / "Vortrag.md")
    viewer = window.viewer
    image = viewer.document.render(0, QSize(round(PAGE.width() * 2), round(PAGE.height() * 2)))

    def ink(x0, top, x1, bottom):
        return any(image.pixelColor(x, y).alpha() > 128 and image.pixelColor(x, y).lightness() < 128
                   for x in range(round(x0 * 2), round(x1 * 2))
                   for y in range(round(top * 2), round(bottom * 2)))

    for word in viewer.text_layer.words(0)[:40]:
        x0, top, x1, bottom = word.rect
        assert ink(*word.rect), word
        assert not ink(x1 + 0.6, top, x1 + 1.6, bottom), word


def test_paragraphs_copy_as_paragraphs(window, project):
    window.open_book(project.root / "Vortrag.md")
    words = window.viewer.text_layer.words(1)
    assert "\n\nAbsatz" in join_words([(words, words)])


def test_laid_out_again_only_when_it_changes(project):
    book = project.root / "Vortrag.md"
    storage = storage_for(book)
    typeset(book, storage.pages, storage.text_cache)
    first = storage.pages.stat().st_mtime_ns
    typeset(book, storage.pages, storage.text_cache)
    assert storage.pages.stat().st_mtime_ns == first
    book.write_text("Neu.", encoding="utf-8")
    typeset(book, storage.pages, storage.text_cache)
    body = json.loads(storage.text_cache.read_text(encoding="utf-8"))
    assert [w[0] for w in body["pages"]["0"]] == ["Neu."]


def test_an_empty_file_is_one_blank_page(window, project):
    book = project.root / "Leer.md"
    book.write_text("")
    assert window.open_book(book)
    assert window.viewer.page_count == 1
    assert window.viewer.text_layer.words(0) == []


def test_a_file_that_is_not_text_is_refused(window, project):
    book = project.root / "Kaputt.md"
    book.write_bytes(b"\xff\xfe\x00")
    assert "UTF-8" in window.main.open(book)


def test_library_lists_markdown_but_not_the_projects_own(app, project):
    for own in ("glossary.md", "conjugations.md"):
        (project.root / own).write_text("## Wort\n")
    panel = LibraryPanel(project.root)
    assert wait_for(app, lambda: names(panel) == ["Vortrag.md"])
    assert is_book(project.root / "Vortrag.md")


def test_adding_markdown_to_a_project_copies_it(project, tmp_path):
    source = tmp_path / "Zweiter Vortrag.md"
    source.write_text("Zweitens.")
    assert project.add_book(source) == project.root / "Zweiter Vortrag.md"


def test_reads_beside_another_book(window, project):
    """Two Markdown books share the project's links and glossary."""
    other = project.root / "Zweiter.md"
    other.write_text("Zweitens.")
    assert window.open_side_by_side(project.root / "Vortrag.md", other)
    assert window.main.project.root == window.beside.project.root
    assert window.main.book_id != window.beside.book_id


VERSE = """## Maria  
*(Sie tritt ein.)*  
Der Sonne Licht durchflutet  
Des Raumes Weiten,\\
*Der Vögel Singen.*

Prosa danach.

> Zitat eins  
> Zitat zwei

```
Code  
bleibt
```

Punkte  
- erster
"""


def test_verse_lines_stay_together(window, project):
    book = project.root / "Verse.md"
    book.write_text(VERSE, encoding="utf-8")
    window.open_book(book)
    words = window.viewer.text_layer.words(0)
    assert join_words([(words, words)]).startswith(
        "Maria\n\n(Sie tritt ein.)\nDer Sonne Licht durchflutet\nDes Raumes Weiten,"
        "\nDer Vögel Singen.\n\nProsa danach.\n\nZitat eins\nZitat zwei\n\nCode")
    assert words[-1].text == "erster"
    tops = {w.text: w.rect[1] for w in words}
    assert tops["Des"] - tops["Der"] < tops["Prosa"] - tops["Singen."]


def test_meant_line_ends_survive_the_cache(project):
    book = project.root / "Verse.md"
    book.write_text(VERSE, encoding="utf-8")
    storage = storage_for(book)
    typeset(book, storage.pages, storage.text_cache)
    body = json.loads(storage.text_cache.read_text(encoding="utf-8"))
    assert ["durchflutet", True] in [[w[0], w[-1]] for w in body["pages"]["0"]]
