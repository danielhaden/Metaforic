import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from metaforic import config
from metaforic.main_window import MainWindow
from metaforic.ocr import Word
from metaforic.search_text import Match, Query
from tests.test_library import menu_action, wait_for
from tests.test_search import write_pdf

PAGES = [["Vorwort"], ["Der Geist und die Welt", "Geistes Leben", "und der Geist"],
         ["Seele"], ["Am Ende der Geist"]]


def recognised(lines):
    """The words of write_pdf's page, as recognising it would give them."""
    return [Word(text, (40 + 50 * i, 48 + 20 * row, 85 + 50 * i, 62 + 20 * row), row)
            for row, line in enumerate(lines) for i, text in enumerate(line.split())]


@pytest.fixture
def window(app, tmp_path):
    book = tmp_path / "Buch.pdf"
    write_pdf(book, PAGES)
    window = MainWindow()
    window.resize(1200, 800)
    window.show()
    assert window.open_book(book)
    window.viewer.text_layer._pages = {n: recognised(lines) for n, lines in enumerate(PAGES)}
    return window


def found(app, window):
    assert wait_for(app, lambda: not window.viewer.finder.looking)
    return window.find_bar.count.text()


def type_word(window, word):
    window.find_bar.box.setText(word)
    window.find_bar.look()


def select(viewer, first, last):
    """Select from one (page, x, y) in page points to another."""
    viewer._anchor, viewer._focus = first, last
    viewer._selection_updated()


def test_right_click_opens_the_bar_and_finds_every_match(app, window):
    viewer, bar = window.viewer, window.find_bar
    assert not window.find_toolbar.isVisible()
    menu_action(viewer.context_menu(QPointF(5, 5)), "Search in Text…").trigger()
    assert window.find_toolbar.isVisible() and bar.in_selection.isHidden()
    assert bar.count.text() == ""
    QTest.keyClicks(bar.box, "geist")
    QTest.keyClick(bar.box, Qt.Key.Key_Return)  # doesn't wait for the pause
    assert found(app, window) == "1 of 3"
    assert viewer.current_match == (1, 0)
    QTest.keyClick(bar.box, Qt.Key.Key_Return)
    assert bar.count.text() == "2 of 3"
    bar.next.click()
    assert bar.count.text() == "3 of 3" and viewer.current_match == (3, 0)
    bar.next.click()
    assert bar.count.text() == "1 of 3"  # round to the start
    QTest.keyClick(bar.box, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert bar.count.text() == "3 of 3"
    type_word(window, "Karma")
    assert found(app, window) == "Not found" and not bar.next.isEnabled()


def test_right_clicking_a_word_starts_with_it(app, window):
    viewer = window.viewer
    viewer.go_to(1)
    menu = viewer.context_menu(QPointF(viewer.word_rect_in_viewport(1, 4).center()))
    menu_action(menu, "Search in Text…").trigger()
    assert window.find_bar.box.text() == "Welt"
    assert window.find_bar.box.selectedText() == "Welt"  # typing replaces it
    assert found(app, window) == "1 of 1"


def test_starts_at_the_place_being_read(app, window):
    window.viewer.set_position(2)
    window.find_in(window.main)
    type_word(window, "Geist")
    assert found(app, window) == "3 of 3"


def test_a_selected_passage_is_searched_alone_until_widened(app, window):
    viewer, bar = window.viewer, window.find_bar
    select(viewer, (1, 45, 75), (1, 145, 95))  # the page's second and third lines
    assert viewer.selected_text().split() == ["Geistes", "Leben", "und", "der", "Geist"]
    window.find_in(window.main)
    assert bar.in_selection.isVisible() and bar.in_selection.isChecked()
    type_word(window, "Geist")
    assert found(app, window) == "1 of 1"
    (box,), = viewer.matches_on(1)
    assert box.top() == pytest.approx(88)
    viewer.clear_selection()  # the passage is remembered
    bar.match_box.setCurrentIndex(bar.match_box.findData(Match.STARTS.value))
    bar.look()
    assert found(app, window) == "1 of 2"
    bar.in_selection.click()
    assert "of 4" in found(app, window)


def test_one_selected_word_is_searched_for_in_the_whole_book(app, window):
    select(window.viewer, (1, 95, 55), (1, 95, 55))
    window.find_in(window.main)
    assert window.find_bar.box.text() == "Geist" and window.find_bar.in_selection.isHidden()
    assert "of 3" in found(app, window)


def test_clicking_the_page_keeps_the_marks_and_esc_clears_them(app, window):
    viewer = window.viewer
    window.find_in(window.main)
    type_word(window, "Geist")
    found(app, window)
    QTest.mouseClick(viewer.viewport(), Qt.MouseButton.LeftButton)
    assert viewer._query is not None
    QTest.keyClick(viewer, Qt.Key.Key_Escape)
    assert viewer._query is None and not window.find_toolbar.isVisible()
    window.find_in(window.main)
    assert window.find_toolbar.isVisible()
    QTest.keyClick(window.find_bar.box, Qt.Key.Key_Escape)
    assert not window.find_toolbar.isVisible() and not viewer.finder.active


def test_the_bar_goes_with_its_book_and_its_tab(app, window, tmp_path):
    other = tmp_path / "Anderes.pdf"
    write_pdf(other, [["Geist und Geist"]])
    window.find_in(window.main)
    window.show_learn()
    assert not window.find_toolbar.isVisible() and not window.find_action.isEnabled()
    window.show_translate()
    assert window.find_toolbar.isVisible()
    window.open_beside(other)
    beside = window.besides[0]
    window.find_in(beside)
    assert not window.main.viewer.finder.active
    type_word(window, "Geist")
    assert found(app, window) == "1 of 2"
    window.close_beside(beside)
    assert not window.find_toolbar.isVisible()
    window.find_in(window.main)
    window.open_book(other)
    assert not window.find_toolbar.isVisible()


def test_a_search_result_takes_over_from_the_bar(app, window):
    window.find_in(window.main)
    type_word(window, "Seele")
    found(app, window)
    window.viewer.show_match(Query("Geist"), 1, 1)
    assert not window.find_toolbar.isVisible()
    assert window.viewer.current_match == (1, 1) and window.viewer._query.text == "Geist"


def test_markdown_books_are_searched_too(app):
    book = config.library_root() / "Wege.md"
    book.write_text("Der Geist.\n\n" + "Füllung.\n\n" * 200 + "Wieder der Geist.\n",
                    encoding="utf-8")
    window = MainWindow()
    window.show()
    assert window.open_book(book)
    window.find_in(window.main)
    type_word(window, "geist")
    assert found(app, window) == "1 of 2"
    window.find_bar.step(1)
    assert window.viewer.current_match[0] == window.viewer.page_count - 1


def test_a_scan_is_searched_as_its_pages_are_recognised(app, tmp_path, monkeypatch):
    book = tmp_path / "Scan.pdf"
    write_pdf(book, [[], [], []])
    monkeypatch.setattr("metaforic.ocr.available", lambda: True)
    monkeypatch.setattr("metaforic.ocr.recognise_page",
                        lambda document, page: recognised(["Der Geist"]))
    window = MainWindow()
    window.show()
    assert window.open_book(book)
    window.find_in(window.main)
    type_word(window, "Geist")
    assert wait_for(app, lambda: window.find_bar.count.text() == "1 of 3")
    window.close()
