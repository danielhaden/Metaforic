import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    """Keep settings and notes out of the real user locations."""
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path))
    monkeypatch.setenv("METAFORIC_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])
