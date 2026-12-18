import os
import time

import pytest
from PySide6.QtCore import QMarginsF, QPointF, QSizeF, Qt
from PySide6.QtGui import QFont, QPageSize, QPainter, QPdfWriter
from PySide6.QtTest import QTest

from metaforic import config, ocr, search_index
from metaforic.main_window import SEARCH, TRANSLATE, MainWindow
from metaforic.ocr import Word
from metaforic.project import Project
from metaforic.search_index import Indexer, SearchIndex, books_in
from metaforic.search_text import (
    Match,
    Query,
    from_embedded,
    from_words,
    lost_umlauts,
    snippet,
)
from metaforic.text_layer import save_words
from tests.test_library import wait_for


def write_pdf(path, pages):
    """A PDF whose pages hold these lines of text."""
    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QSizeF(400, 600), QPageSize.Unit.Point))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))
    writer.setResolution(72)
    painter = QPainter(writer)
    painter.setFont(QFont("Helvetica", 12))
    for number, lines in enumerate(pages):
        if number:
            writer.newPage()
        for row, line in enumerate(lines):
            painter.drawText(QPointF(40, 60 + 20 * row), line)
    painter.end()


@pytest.fixture
def root(app):
    root = config.library_root()
    project = Project.create(root / "GA" / "GA 9")
    book = project.root / "Theosophie.md"
    book.write_text("# Der Geist\n\nDer Geist und des Geistes Leben.\n\n"
                    "Das Geistige, der Lebensgeist.\n\n" + "Füllung.\n\n" * 60
                    + "Am Ende wieder der Geist.\n", encoding="utf-8")
    project.book_id(book)
    write_pdf(project.root / "Theosophie (GA 9).pdf",
              [["Vorwort"], ["Die höheren Welten", "und der Geist darin"]])
    other = Project.create(root / "GA" / "GA 10")
    (other.root / "Wege.md").write_text("Nur die höheren Welten.\n", encoding="utf-8")
    (other.root / "glossary.md").write_text("## Geist\nspirit\n", encoding="utf-8")
    return root


def index(root):
    indexer = Indexer(root)
    results = []
    indexer.caught_up.connect(lambda *state: results.append(state), Qt.ConnectionType.DirectConnection)
    indexer.run()
    assert indexer.error == ""
    return results[0]


def find(text, match=Match.WORD):
    searcher = SearchIndex()
    try:
        return {f.book.name: f.count for f in searcher.search(Query(text, match))}
    finally:
        searcher.close()


# Matching text

def test_three_ways_to_match():
    text = "Der Geist, des Geistes; GEIST und Lebensgeistes"
    words = lambda match: [text[a:b] for a, b in Query("geist", match).spans(text)]
    assert words(Match.WORD) == ["Geist", "GEIST"]
    assert words(Match.STARTS) == ["Geist", "Geistes", "GEIST"]
    assert words(Match.CONTAINS) == ["Geist", "Geistes", "GEIST", "Lebensgeistes"]


def test_several_words_match_in_a_row():
    assert Query("höheren  welten").spans("Die höheren Welten, die Welten höheren") == [(4, 18)]
    assert Query(" .,").spans("a . b") == []


def test_embedded_text_rejoins_split_words():
    raw = "der Gei\ufffestes und Vor-\r\nsatz, Natur-\r\nund Kunst"
    page = from_embedded(raw)
    assert page.text == "der Geistes und Vorsatz, Natur- und Kunst"
    at = page.text.index("stes")
    piece = page.origin(at)
    assert raw[page.origins[piece] + at - page.starts[piece]:].startswith("stes")


def test_word_text_rejoins_split_words():
    words = [Word("der", (0, 0, 1, 1), 0), Word("Gei-", (0, 0, 1, 1), 0),
             Word("stes", (0, 0, 1, 1), 1), Word("Natur-", (0, 0, 1, 1), 1),
             Word("und", (0, 0, 1, 1), 2)]
    page = from_words(words)
    assert page.text == "der Geistes Natur- und"
    assert (page.origin(4), page.origin(10)) == (1, 2)


def test_snippet_is_cut_between_words():
    text = "Wort " * 40 + "Geist" + " Wort" * 40
    before, match, after = snippet(text, 200, 205)
    assert match == "Geist"
    assert before.startswith("…Wort ") and after.endswith(" Wort…")


def test_lost_umlauts_are_noticed():
    assert lost_umlauts("der Weg und die hoheren Welten ist nicht fiir " * 40)
    assert not lost_umlauts("der Weg und die höheren Welten ist nicht für " * 40)
    assert not lost_umlauts("the way and the higher worlds are not for " * 40)


# The index

def test_finds_books_by_word(root):
    assert index(root)[0] is True
    assert find("geist") == {"Theosophie.md": 3, "Theosophie (GA 9).pdf": 1}  # no glossary
    assert find("geist", Match.STARTS)["Theosophie.md"] == 5
    assert find("geist", Match.CONTAINS)["Theosophie.md"] == 6
    assert list(find("höheren welten")) == ["Theosophie (GA 9).pdf", "Wege.md"]
    assert find("hoheren") == {} and find("") == {} and find('"') == {}


def test_only_reads_what_changed(root, monkeypatch):
    index(root)
    read = []
    original = Indexer._read
    monkeypatch.setattr(Indexer, "_read", lambda self, book: read.append(book.name)
                        or original(self, book))
    assert index(root)[0] is False and read == []

    wege = root / "GA" / "GA 10" / "Wege.md"
    wege.write_text("Jetzt auch der Geist.\n", encoding="utf-8")
    new = Project.create(root / "GA" / "GA 11")
    (new.root / "Akasha.md").write_text("Geist\n", encoding="utf-8")
    (root / "GA" / "GA 9" / "Theosophie.md").unlink()
    assert index(root)[0] is True
    assert sorted(read) == ["Akasha.md", "Wege.md"]
    assert set(find("geist")) == {"Akasha.md", "Wege.md", "Theosophie (GA 9).pdf"}
    assert find("höheren") == {"Theosophie (GA 9).pdf": 1}


def test_indexing_leaves_project_files_alone(root):
    manifest = root / "GA" / "GA 10" / "metaforic.json"
    before = manifest.read_bytes()
    index(root)
    assert manifest.read_bytes() == before  # Wege.md isn't registered by indexing
    assert (root / "GA" / "GA 9" / ".metaforic" / "pages" / "theosophie.pdf").is_file()


def test_a_missing_library_keeps_the_index(root, tmp_path):
    index(root)
    root.rename(tmp_path / "unplugged")
    assert index(root) == (False, False)
    assert find("geist")


def test_a_file_just_copied_in_is_looked_at_again(root):
    assert index(root)[1] is True
    old = time.time() - 3600
    for book in books_in(root):
        os.utime(book, (old, old))
    assert index(root)[1] is False


def test_damaged_books_and_index_are_survived(root):
    (root / "Kaputt.pdf").write_bytes(b"%PDF-1.4\nnothing")
    index(root)
    searcher = SearchIndex()
    assert {b.name: p for b, _, p in searcher.books() if p} == {"Kaputt.pdf": "could not be opened"}
    searcher.close()
    for file in config.data_dir().glob("search.sqlite*"):
        file.unlink()
    config.search_index_path().write_bytes(b"not a database, whatever its name says" * 40)
    index(root)
    assert find("geist")


def test_pdf_without_usable_text_is_recognised(root, monkeypatch):
    scan = root / "Scan.pdf"
    write_pdf(scan, [[], [], []])
    index(root)
    assert "Scan.pdf" not in find("geist")
    searcher = SearchIndex()
    assert [(b.name, done) for b, done, _ in searcher.books() if not done] == [("Scan.pdf", False)]
    searcher.close()

    # One page was already recognised in the reader; stopping after the next
    # leaves the last for another time.
    save_words(config.text_cache_path(scan), {0: [Word("Geist", (0, 0, 1, 1), 0)]})
    asked = []
    stopping = [True]

    def recognise(document, page):
        asked.append(page)
        return [Word("Geist", (0, 0, 1, 1), 0)]

    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "recognise_page", recognise)
    monkeypatch.setattr(Indexer, "isInterruptionRequested",
                        lambda self: stopping[0] and bool(asked))
    index(root)
    assert asked == [1] and find("geist")["Scan.pdf"] == 2
    stopping[0] = False
    index(root)
    assert asked == [1, 2] and find("geist")["Scan.pdf"] == 3
    assert index(root)[0] is False


# The view

@pytest.fixture
def window(app, root):
    window = MainWindow()
    window.resize(1200, 800)
    window.show()
    window.show_search()
    assert wait_for(app, lambda: "searchable" in window.search.library_state.text(), 10000)
    return window


def rows(view):
    shelves = [view.results.topLevelItem(n) for n in range(view.results.topLevelItemCount())]
    return {shelf.toolTip(0).rsplit("/", 1)[1]: [shelf.child(n) for n in range(shelf.childCount())]
            for shelf in shelves}


def search(window, text):
    window.search.box.setText(text)
    QTest.keyClick(window.search.box, Qt.Key.Key_Return)


def test_search_lists_files_by_project(window):
    assert window.mode_tabs.currentIndex() == SEARCH
    assert window.search.library_state.text() == "3 books searchable"
    assert not window.navigation_bar.isVisible()
    search(window, "höheren")
    assert window.search.summary.text() == "2 matches in 2 files"
    assert list(rows(window.search)) == ["GA 9", "GA 10"]
    search(window, "geist")
    files = rows(window.search)["GA 9"]
    assert ["Markdown" in f.text(0) for f in files] == [False, True]
    window.search.markdown_only.setChecked(True)
    assert len(rows(window.search)["GA 9"]) == 1
    search(window, "xyz")
    assert "No matches" in window.search.summary.text()
    search(window, "")
    assert window.search.summary.text() == ""


def test_rows_can_be_drawn(window, capfd):
    search(window, "geist")
    blank = window.search.results.grab().toImage()
    window.search.results.clear()
    assert window.search.results.grab().toImage() != blank
    assert "Error" not in capfd.readouterr().err


def test_choosing_a_match_opens_the_book_there(window, root):
    search(window, "geist")
    markdown = rows(window.search)["GA 9"][1]
    markdown.setExpanded(True)
    assert markdown.childCount() == 3
    last = markdown.child(2)
    assert "<b>Geist</b>" in last.text(0)
    window.search._on_clicked(last)
    viewer = window.viewer
    assert window.mode_tabs.currentIndex() == TRANSLATE
    assert viewer.path.name == "Theosophie.md"
    page = last.data(0, Qt.ItemDataRole.UserRole).page
    assert page > 0 and page <= viewer.position() + 1 and viewer.position() > 0
    (box,), = viewer._matches_on(page)
    assert box.width() > 10
    QTest.keyClick(viewer, Qt.Key.Key_Escape)
    assert viewer._query is None
    # The results are still there to go on from.
    window.show_search()
    assert markdown.isExpanded()


def test_a_pdfs_match_is_marked_where_its_ink_is(window):
    search(window, "geist")
    pdf = rows(window.search)["GA 9"][0]
    pdf.setExpanded(True)
    window.search._on_clicked(pdf.child(0))
    (box,), = window.viewer._matches_on(1)
    assert 60 < box.center().y() < 82 and 80 < box.center().x() < 130


def test_a_match_only_recognised_text_has_is_marked_once_read(window, root):
    pdf = root / "GA" / "GA 9" / "Theosophie (GA 9).pdf"
    window.open_hit(pdf, Query("Vorsatz"), search_index.Hit(1, 0, ("", "", "")))
    viewer = window.viewer
    assert viewer._matches_on(1) == [] and viewer._match_unseen
    viewer.text_layer._on_recognised(str(pdf), 1, [Word("Vor-", (300, 500, 330, 512), 0),
                                                   Word("satz", (40, 520, 60, 532), 1)])
    assert len(viewer._matches_on(1)[0]) == 2  # a box on each line
    assert not viewer._match_unseen


def test_new_books_are_picked_up_while_open(app, window, root):
    window.search._settle.setInterval(50)
    search(window, "akasha")
    assert "No matches" in window.search.summary.text()
    (root / "GA" / "GA 10" / "Akasha.md").write_text("Die Akasha-Chronik", encoding="utf-8")
    assert wait_for(app, lambda: window.search.summary.text() == "1 match in 1 file", 8000)
