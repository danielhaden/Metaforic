import pytest
from PySide6.QtCore import QSettings
from PySide6 import QtWebEngineWidgets  # noqa: F401  (before the application)
from PySide6.QtWidgets import QApplication


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    """Keep settings and notes out of the real user locations."""
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path))
    monkeypatch.setenv("METAFORIC_DATA_DIR", str(tmp_path / "data"))
    # The real library would be shown, and indexed.
    monkeypatch.setattr("metaforic.config.LIBRARY_DIR", tmp_path / "study")
    monkeypatch.setattr("metaforic.config.SITE_DIR", tmp_path / "site")


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def no_ocr_unless_asked(request, monkeypatch):
    """Keep background text recognition out of tests that don't test it."""
    if "ocr" not in request.keywords:
        monkeypatch.setattr("metaforic.ocr.available", lambda: False)


@pytest.fixture(autouse=True)
def close_windows(app):
    yield
    from PySide6.QtWidgets import QApplication
    for widget in QApplication.topLevelWidgets():
        widget.close()
