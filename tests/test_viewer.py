import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from metaforic import config
from metaforic.main_window import MainWindow

pytestmark = pytest.mark.skipif(
    not config.DEFAULT_BOOK.is_file(), reason="default book not in ~/biblio"
)


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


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
