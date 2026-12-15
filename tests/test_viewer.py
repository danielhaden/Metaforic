import pytest

from metaforic import config
from metaforic.main_window import MainWindow

pytestmark = pytest.mark.skipif(
    not config.DEFAULT_BOOK.is_file(), reason="default book not in ~/biblio"
)


def test_opens_default_book(app):
    window = MainWindow()
    assert window.open_book(config.DEFAULT_BOOK)
    assert window.viewer.page_count > 0
    assert window.page_box.maximum() == window.viewer.page_count


def test_navigation_clamps_to_document(app):
    window = MainWindow()
    window.open_book(config.DEFAULT_BOOK)
    window.viewer.go_to(5)
    assert window.viewer.current_page == 5
    window.viewer.go_to(10_000)
    assert window.viewer.current_page == window.viewer.page_count - 1
    window.viewer.go_to(-3)
    assert window.viewer.current_page == 0


def test_remembers_page(app):
    window = MainWindow()
    window.open_book(config.DEFAULT_BOOK)
    window.viewer.go_to(12)
    window.close()

    reopened = MainWindow()
    reopened.open_book(config.DEFAULT_BOOK)
    assert reopened.viewer.current_page == 12


def test_zoom_in_starts_from_fitted_width(app):
    window = MainWindow()
    window.resize(1100, 900)
    window.open_book(config.DEFAULT_BOOK)
    window.show()
    fitted = window.viewer.effective_zoom()
    window.viewer.zoom_in()
    assert window.viewer.zoomFactor() == pytest.approx(fitted * 1.2)


@pytest.mark.parametrize("zoom", ["fit_width", "zoom_in", "fit_page"])
def test_page_tops_match_qt(app, zoom):
    window = MainWindow()
    window.resize(1500, 900)
    window.open_book(config.DEFAULT_BOOK)
    window.show()
    getattr(window.viewer, zoom)()
    app.processEvents()
    tops = window.viewer.page_tops()
    # Start away from page 0: jumping to the page already shown is a no-op.
    for page in (1, 100, window.viewer.page_count - 1, 0):
        window.viewer.go_to(page)
        assert window.viewer.verticalScrollBar().value() == tops[page]


def test_contents_start_hidden_and_are_remembered(app):
    window = MainWindow()
    window.show()
    window.open_book(config.DEFAULT_BOOK)
    assert not window.outline_dock.isVisible()  # waits to be asked for
    window.outline_dock.toggleViewAction().trigger()
    assert window.outline_dock.isVisible()
    window.close()
    reopened = MainWindow()
    reopened.show()
    assert reopened.outline_dock.isVisible()
