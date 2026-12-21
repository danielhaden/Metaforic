"""Application entry point."""

import sys
from pathlib import Path

# The Site tab's web view needs this loaded before the application is made.
from PySide6 import QtWebEngineWidgets  # noqa: F401
from PySide6.QtWidgets import QApplication

from metaforic import config
from metaforic.main_window import MainWindow


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication(argv)
    app.setOrganizationName(config.ORGANIZATION)
    app.setApplicationName(config.APPLICATION)

    window = MainWindow()
    # A path on the command line wins over the remembered book.
    book = Path(argv[1]).expanduser() if len(argv) > 1 else config.last_book()
    if book is not None:
        window.open_book(book)
        if len(argv) <= 1:
            for pane in window.besides:
                if (beside := config.beside_book(pane.name)) is not None:
                    window.open_book(beside, pane)
            window.set_active(window.main)
    window.show()
    return app.exec()
