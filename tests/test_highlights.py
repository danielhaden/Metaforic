import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from metaforic import config
from metaforic.highlights import COLORS, Highlight, Highlights
from metaforic.main_window import MainWindow
from metaforic.project import Project
from tests.test_library import wait_for

TEXT = "\n\n".join(f"Absatz {n}: " + "Die Wirkung folgt der Ursache nach. " * 12 for n in range(20))


@pytest.fixture
def book(app, tmp_path):
    project = Project.create(tmp_path / "shelf" / "GA 120")
    path = project.root / "Vortrag.md"
    path.write_text(TEXT, encoding="utf-8")
    return path


@pytest.fixture
def window(app, book):
    window = MainWindow()
    window.resize(1400, 900)
    window.show()
    window.open_book(book)
    app.processEvents()
    return window


def select(viewer, first, last, page=0):
    """Select words first to last of a page."""
    words = viewer.text_layer.words(page)

    def middle(word):
        x0, top, x1, bottom = word.rect
        return (page, (x0 + x1) / 2, (top + bottom) / 2)

    viewer._anchor, viewer._focus = middle(words[first]), middle(words[last])
    viewer._selection_updated()


def point(viewer, index, page=0):
    """The viewport position of the middle of a word."""
    x0, top, x1, bottom = viewer.text_layer.words(page)[index].rect
    rect, size = viewer.page_rects()[page], viewer.document.pagePointSize(page)
    return QPointF(rect.left() + (x0 + x1) / 2 * rect.width() / size.width(),
                   rect.top() + (top + bottom) / 2 * rect.height() / size.height()
                   ) - QPointF(viewer.scroll_offset())


def act(menu, text):
    return next(a for a in menu.actions() if a.text() == text)


def test_h_highlights_the_selection_and_it_comes_back(app, window, book):
    viewer = window.viewer
    assert not viewer.highlight_action.isEnabled()
    select(viewer, 2, 20)
    text = viewer.selected_text()
    window.activateWindow()
    viewer.setFocus()
    QTest.keyClick(viewer, Qt.Key.Key_H)
    assert viewer.selected_text() == ""
    [highlight] = viewer.highlights.items
    assert highlight.text == text and highlight.color == "Yellow"
    assert len(highlight.bands[0]) > 1  # it runs over a line
    assert viewer.highlight_at(point(viewer, 10)) is highlight
    assert viewer.highlight_at(point(viewer, 40)) is None
    window.close()

    reopened = MainWindow()
    reopened.open_book(book)
    assert reopened.viewer.highlights.items == [highlight]


def test_highlight_is_drawn_under_the_print(app, window):
    viewer = window.viewer
    select(viewer, 2, 4)
    viewer.highlight_selection("Yellow")
    spot = point(viewer, 3)

    def colors():
        image = viewer.viewport().grab().toImage()
        ratio = image.devicePixelRatio()
        return [image.pixelColor(round((spot.x() + dx) * ratio), round((spot.y() + dy) * ratio))
                for dx in range(-12, 13) for dy in range(-5, 6)]

    # The page itself is rendered in the background, so wait for its letters.
    assert wait_for(app, lambda: any(c.lightness() < 80 for c in colors()))
    assert any(c.name() == COLORS["Yellow"] for c in colors())


def test_right_click_recolors_and_removes(window):
    viewer = window.viewer
    select(viewer, 2, 4)
    act(viewer.context_menu(point(viewer, 3)), "Highlight").menu().actions()[2].trigger()
    assert [h.color for h in viewer.highlights.items] == ["Blue"]
    assert config.highlight_color() == "Blue"  # and the next one will be too

    menu = viewer.context_menu(point(viewer, 3))
    assert "Highlight" not in [a.text() for a in menu.actions()]  # nothing's selected
    colors = act(menu, "Highlight Color").menu()
    assert [a.text() for a in colors.actions() if a.isChecked()] == ["Blue"]
    act(colors, "Pink").trigger()
    assert Highlights(viewer.highlights.path).items[0].color == "Pink"
    act(viewer.context_menu(point(viewer, 3)), "Remove Highlight").trigger()
    assert Highlights(viewer.highlights.path).items == []


def test_highlighting_over_one_replaces_it(window):
    viewer = window.viewer
    for first, last in ((5, 7), (2, 20), (18, 30)):
        select(viewer, first, last)
        viewer.highlight_selection()
    assert len(viewer.highlights.items) == 2  # the first was covered; the rest overlap


def test_a_highlight_can_cross_pages(window):
    viewer = window.viewer
    last = len(viewer.text_layer.words(0)) - 1
    select(viewer, last - 2, last)
    start = viewer._anchor
    select(viewer, 0, 3, page=1)
    viewer._anchor = start
    assert set(viewer.highlight_selection().bands) == {0, 1}


def test_toolbar_button_needs_a_selection_but_keeps_the_color(window):
    window.highlighter.click()
    assert "Select some text" in window.statusBar().currentMessage()
    act(window.highlighter.menu(), "Green").trigger()
    assert window.viewer.highlights.items == []
    select(window.viewer, 0, 1)
    window.highlighter.click()
    assert window.viewer.highlights.items[0].color == "Green"


def test_both_readers_show_the_same_books_highlights(window, book):
    window.open_beside(book)
    select(window.main.viewer, 0, 3)
    window.main.viewer.highlight_selection()
    assert len(window.beside.viewer.highlights.items) == 1
    select(window.beside.viewer, 10, 12)
    window.beside.viewer.highlight_selection()
    assert len(window.main.viewer.highlights.items) == 2


def test_adding_a_book_to_a_project_brings_its_highlights(app, tmp_path):
    source = tmp_path / "Vortrag.md"
    source.write_text(TEXT)
    mark = Highlight("Pink", "Absatz", {0: [(1.0, 2.0, 3.0, 4.0)]})
    Highlights(config.highlights_path(source)).add(mark)
    project = Project.create(tmp_path / "Projekt")
    copy = project.add_book(source)
    assert Highlights(project.highlights_path(project.book_id(copy))).items == [mark]


def test_a_damaged_file_is_set_aside(tmp_path):
    path = tmp_path / "highlights.json"
    path.write_text("{oops")
    assert Highlights(path).items == []
    assert (tmp_path / "highlights.damaged.json").read_text() == "{oops"
