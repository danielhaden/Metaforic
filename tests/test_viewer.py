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


def settle(app, window, size=(1400, 900)):
    window.resize(*size)
    window.show()
    app.processEvents()


def test_place_holds_through_resizing_and_zooming(app):
    window = MainWindow()
    window.open_book(config.DEFAULT_BOOK)
    settle(app, window)
    viewer = window.viewer
    viewer.set_position(100.4)
    for change in (lambda: settle(app, window, (1000, 700)), viewer.zoom_in, viewer.zoom_in,
                   viewer.fit_page, viewer.fit_width):
        change()
        assert viewer.position() == pytest.approx(100.4, abs=0.005)


def test_reopening_the_app_returns_to_the_same_view(app):
    window = MainWindow()
    window.open_book(config.DEFAULT_BOOK)
    settle(app, window)
    window.viewer.zoom_in()
    window.viewer.zoom_in()
    window.viewer.set_position(100.4)
    bar = window.viewer.horizontalScrollBar()
    bar.setValue(bar.maximum() // 3)
    across, zoom = bar.value(), window.viewer.zoomFactor()
    window.close()

    reopened = MainWindow()
    reopened.open_book(config.DEFAULT_BOOK)  # before it's shown, as the app does
    settle(app, reopened)
    assert reopened.viewer.position() == pytest.approx(100.4, abs=0.005)
    assert reopened.viewer.zoomFactor() == pytest.approx(zoom)
    assert reopened.viewer.horizontalScrollBar().value() == pytest.approx(across, abs=2)


def test_each_book_keeps_its_place_and_zoom(app, tmp_path):
    other = tmp_path / "Vortrag.md"
    other.write_text("\n\n".join("Die Ursache liegt früher. " * 20 for _ in range(60)))
    window = MainWindow()
    window.open_book(config.DEFAULT_BOOK)
    settle(app, window)
    window.viewer.set_position(100.4)
    window.open_book(other)
    assert window.viewer.position() < 0.1
    window.viewer.set_position(3.25)
    window.viewer.zoom_in()
    window.open_book(config.DEFAULT_BOOK)
    assert window.viewer.position() == pytest.approx(100.4, abs=0.005)
    assert window.viewer.zoomMode().name == "FitToWidth"
    window.open_book(other)
    assert window.viewer.position() == pytest.approx(3.25, abs=0.005)
    assert window.viewer.zoomMode().name == "Custom"


def test_place_is_saved_while_reading(app):
    from PySide6.QtTest import QTest
    window = MainWindow()
    window.open_book(config.DEFAULT_BOOK)
    settle(app, window)
    window.viewer.set_position(100.4)
    QTest.qWait(1000)  # no close: the app may simply be stopped
    assert config.last_view(config.DEFAULT_BOOK)["position"] == pytest.approx(100.4, abs=0.005)


def test_a_page_remembered_by_an_older_version_still_counts(app):
    book = config.DEFAULT_BOOK
    config.settings().setValue(f"pages/{config._key(book)}", 12)
    window = MainWindow()
    window.open_book(book)
    settle(app, window)
    assert window.viewer.current_page == 12
