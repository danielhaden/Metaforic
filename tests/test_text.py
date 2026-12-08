import pytest
from PySide6.QtCore import QElapsedTimer, QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from metaforic import config, ocr
from metaforic.main_window import MainWindow
from metaforic.ocr import Word
from metaforic.text_layer import join_words


def line(index, top, x0, *texts, height=12.0, width=40.0, gap=4.0):
    words, x = [], x0
    for text in texts:
        words.append(Word(text, (x, top, x + width, top + height), index))
        x += width + gap
    return words


# A small page: heading, a paragraph broken with hyphens, then an indented one.
PAGE = (
    line(0, 40, 80, "1.", "Die", "Urphänomene")
    + line(1, 70, 30, "In", "diesem", "Kapitel", "gegen-")
    + line(2, 84, 20, "seitigen", "Anordnung", "der")
    + line(3, 98, 20, "Elemente.", "Selbst-")
    + line(4, 112, 20, "Verständlich", "erscheinen.")
    + line(5, 126, 34, "Neuer", "Absatz.")
)


def test_join_rejoins_hyphenated_words_and_reflows_lines():
    selected = PAGE[3:11]  # "In" ... "Elemente."
    assert join_words([(PAGE, selected)]) == (
        "In diesem Kapitel gegenseitigen Anordnung der Elemente."
    )


def test_join_keeps_hyphen_before_a_capital():
    selected = PAGE[10:14]  # "Elemente. Selbst-" / "Verständlich erscheinen."
    assert join_words([(PAGE, selected)]) == "Elemente. Selbst- Verständlich erscheinen."


def test_join_breaks_paragraphs_at_gaps_and_indents():
    assert join_words([(PAGE, PAGE)]) == (
        "1. Die Urphänomene\n\n"
        "In diesem Kapitel gegenseitigen Anordnung der Elemente. Selbst- Verständlich erscheinen."
        "\n\nNeuer Absatz."
    )


@pytest.fixture
def window(app):
    if not config.DEFAULT_BOOK.is_file():
        pytest.skip("default book not in ~/biblio")
    w = MainWindow()
    w.resize(1500, 900)
    w.open_book(config.DEFAULT_BOOK)
    w.show()
    QTest.qWaitForWindowExposed(w)
    return w


def page_pos(viewer, page, x, y):
    """Viewport position of a point on a page, in page points."""
    rect = viewer.page_rects()[page]
    size = viewer.document.pagePointSize(page)
    doc = QPointF(rect.left() + x / size.width() * rect.width(),
                  rect.top() + y / size.height() * rect.height())
    return (doc - QPointF(viewer.scroll_offset())).toPoint()


def test_drag_selects_and_copies_words(window):
    viewer = window.viewer
    viewer.text_layer._pages[20] = PAGE
    viewer.go_to(20)
    vp = viewer.viewport()
    start = page_pos(viewer, 20, 31, 76)   # on "In"
    end = page_pos(viewer, 20, 70, 90)     # on "Anordnung"
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(vp, start + QPoint(10, 0))
    QTest.mouseMove(vp, end)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=end)
    assert viewer.selected_text() == "In diesem Kapitel gegenseitigen Anordnung"
    assert viewer.copy_action.isEnabled()
    viewer.copy_action.trigger()
    assert QGuiApplication.clipboard().text() == "In diesem Kapitel gegenseitigen Anordnung"

    # A plain click lets the selection go.
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, pos=start)
    assert viewer.selected_text() == ""
    assert not viewer.copy_action.isEnabled()


def test_double_click_selects_one_word(window):
    viewer = window.viewer
    viewer.text_layer._pages[20] = PAGE
    viewer.go_to(20)
    QTest.mouseDClick(viewer.viewport(), Qt.MouseButton.LeftButton,
                      pos=page_pos(viewer, 20, 190, 44))
    assert viewer.selected_text() == "Urphänomene"


def test_selection_spans_pages(window):
    viewer = window.viewer
    viewer.text_layer._pages[20] = PAGE
    viewer.text_layer._pages[21] = line(0, 40, 20, "Weiter", "geht's.")
    viewer._anchor = (20, 30, 128)   # on "Neuer"
    viewer._focus = (21, 70, 44)     # on "geht's."
    # A page turn isn't a paragraph break: the next page isn't indented.
    assert viewer.selected_text() == "Neuer Absatz. Weiter geht's."


@pytest.mark.ocr
@pytest.mark.skipif(not ocr.available(), reason="needs macOS Vision")
def test_recognises_german_and_copies_it(window, app):
    viewer = window.viewer
    viewer.go_to(20)
    viewer.text_layer.request(20)
    timer = QElapsedTimer()
    timer.start()
    while viewer.text_layer.words(20) is None and timer.elapsed() < 30_000:
        app.processEvents()
    words = viewer.text_layer.words(20)
    assert words, "page 21 was not read"
    texts = [w.text for w in words]
    first = texts.index("In")
    last = texts.index("Grundgebilden.")
    viewer._anchor = (20, *_centre(words[first]))
    viewer._focus = (20, *_centre(words[last]))
    assert viewer.selected_text() == (
        "In diesem Kapitel beschäftigen wir uns mit der gegenseitigen "
        "Anordnung der Elemente in den Grundgebilden."
    )
    # Cached, so the page is never read twice.
    assert config.text_cache_path(config.DEFAULT_BOOK).is_file()


def _centre(word):
    x0, top, x1, bottom = word.rect
    return ((x0 + x1) / 2, (top + bottom) / 2)
