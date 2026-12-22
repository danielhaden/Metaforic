"""The Site view: a Pollen website, shown as it's being written.

Metaforic runs Pollen's own project server on the site's folder, for this
machine only, and shows its pages. Pollen renders a page when it's asked for,
so a change to a source shows on reloading; the view reloads by itself when a
source changes. The server is started the first time the tab is opened and
stopped when the app closes.
"""

import os
import re
import shutil
import socket
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QProcess, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from metaforic import config

HOME_PAGE = "/index.html"
START_TIMEOUT_MS = 60_000  # the first start compiles the site's pollen.rkt
RELOAD_DELAY_MS = 300  # after a source changes; editors save in steps
STOP_TIMEOUT_MS = 3000
# What Pollen renders from, and what it's rendered with.
SOURCES = re.compile(r"\.(pm|pp|p|pmd|ptree|rkt|css|js|html|svg|png|jpe?g|webp)$")
# Where raco is when the app wasn't started from a shell that knows.
RACO_PLACES = ["/opt/homebrew/bin", "/usr/local/bin", *sorted(
    (str(p) for p in Path("/Applications").glob("Racket*/bin")), reverse=True)]


def find_raco() -> str | None:
    return shutil.which("raco") or next(
        (str(Path(place) / "raco") for place in RACO_PLACES
         if os.access(Path(place) / "raco", os.X_OK)), None)


def is_pollen_site(folder: Path) -> bool:
    return folder.is_dir() and (
        (folder / "pollen.rkt").is_file() or any(folder.glob("*.p[mp]")))


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class SiteView(QWidget):
    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.folder = config.site_root()
        self.server: QProcess | None = None
        self.port = 0
        self.ready = False
        self.web = None  # made the first time it's needed: it's slow to start
        self._output: list[str] = []
        self._broken = False  # it failed: start again once a source changes
        self._closed = False
        self._loading = False  # on the way to a page, which a reload would call off
        self._sources: set[str] = set()
        self._page = config.settings().value("site/page", HOME_PAGE, type=str) or HOME_PAGE

        self.back = QToolButton(text="‹", toolTip="Back", autoRaise=True)
        self.forward = QToolButton(text="›", toolTip="Forward", autoRaise=True)
        self.reload = QToolButton(text="Reload", toolTip="Reload the page (it reloads "
                                  "by itself when a source changes)", autoRaise=True)
        self.home = QToolButton(text="Home", autoRaise=True)
        self.place = QLabel()
        self.place.setStyleSheet("color: palette(placeholder-text);")
        self.in_browser = QToolButton(text="Open in Browser", autoRaise=True)
        self.choose = QToolButton(text="Choose Site Folder…", autoRaise=True)
        bar = QHBoxLayout()
        bar.setContentsMargins(8, 4, 8, 4)
        for widget in (self.back, self.forward, self.reload, self.home):
            bar.addWidget(widget)
        bar.addWidget(self.place, 1)
        bar.addWidget(self.in_browser)
        bar.addWidget(self.choose)
        self.back.clicked.connect(lambda: self.web and self.web.back())
        self.forward.clicked.connect(lambda: self.web and self.web.forward())
        self.reload.clicked.connect(lambda: self.web and self.web.reload())
        self.home.clicked.connect(lambda: self.go(HOME_PAGE))
        self.in_browser.clicked.connect(self.open_in_browser)
        self.choose.clicked.connect(self.choose_folder)

        self.message = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.message_button = QPushButton("Choose Site Folder…")
        self.message_button.clicked.connect(self.choose_folder)
        notice = QWidget()
        column = QVBoxLayout(notice)
        column.addStretch(1)
        column.addWidget(self.message)
        column.addWidget(self.message_button, 0, Qt.AlignmentFlag.AlignCenter)
        column.addStretch(2)
        self.pages = QStackedWidget()
        self.pages.addWidget(notice)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(bar)
        layout.addWidget(self.pages, 1)

        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._on_source_changed)
        self._watcher.directoryChanged.connect(self._on_folder_changed)
        self._reload_timer = QTimer(self, singleShot=True, interval=RELOAD_DELAY_MS)
        self._reload_timer.timeout.connect(self._on_sources_settled)
        self._start_timer = QTimer(self, singleShot=True, interval=START_TIMEOUT_MS)
        self._start_timer.timeout.connect(lambda: self._failed("Pollen didn't start in time."))
        self._sync_buttons()

    # Showing the site

    def activate(self) -> None:
        """Make sure the site is being served and shown; for when the tab opens."""
        if self.server is None and not self._closed:
            self.start()

    def close_site(self) -> None:
        """Stop the server for good; for when the app closes."""
        self._closed = True
        self._reload_timer.stop()
        self.stop()

    def start(self) -> None:
        self.stop()
        self._broken = False
        self.place.setText(str(self.folder))
        if not is_pollen_site(self.folder):
            self._tell(f"There's no Pollen site in {self.folder}.\n\nChoose the folder that "
                       "holds its pollen.rkt and .pm files.", choose=True)
            return
        raco = find_raco()
        if raco is None:
            self._tell("Racket's raco wasn't found. Install Racket and Pollen "
                       "(raco pkg install pollen), then open this tab again.")
            return
        self.port = free_port()
        self.ready = False
        self._output = []
        self.server = QProcess(self)
        self.server.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.server.setWorkingDirectory(str(self.folder))
        self.server.readyReadStandardOutput.connect(self._on_output)
        self.server.finished.connect(self._on_finished)
        self.server.errorOccurred.connect(self._on_error)
        # Only this machine can ask it for pages.
        self.server.start(raco, ["pollen", "start", "--local", str(self.folder), str(self.port)])
        self._start_timer.start()
        self._tell(f"Starting Pollen for {self.folder.name}…")
        self._watch()

    def stop(self) -> None:
        """Stop the server, if it's running."""
        self._start_timer.stop()
        server, self.server = self.server, None
        self.ready = False
        if server is None:
            return
        for signal in (server.readyReadStandardOutput, server.finished, server.errorOccurred):
            signal.disconnect()
        if server.state() != QProcess.ProcessState.NotRunning:
            server.terminate()
            if not server.waitForFinished(STOP_TIMEOUT_MS):
                server.kill()
                server.waitForFinished(STOP_TIMEOUT_MS)
        server.deleteLater()
        self._sync_buttons()

    def url(self, page: str) -> QUrl:
        return QUrl(f"http://localhost:{self.port}{page}")

    def go(self, page: str) -> None:
        """Show a page of the site, such as "/works.html"."""
        self._page = page
        if self.ready:
            web = self._web()
            self._loading = True
            web.setUrl(self.url(page))

    def open_in_browser(self) -> None:
        if self.ready:
            QDesktopServices.openUrl(self.url(self._page))

    def choose_folder(self) -> None:
        start = self.folder if self.folder.is_dir() else Path.home()
        folder = QFileDialog.getExistingDirectory(self, "Choose Site Folder", str(start))
        if folder:
            self.set_folder(Path(folder))

    def set_folder(self, folder: Path) -> None:
        self.folder = folder
        config.remember_site_root(folder)
        self._page = HOME_PAGE
        self.start()

    # The server

    def _on_output(self) -> None:
        if self.server is None:
            return
        text = bytes(self.server.readAllStandardOutput()).decode("utf-8", "replace")
        self._output = (self._output + text.splitlines())[-40:]
        if not self.ready and "ready to rock" in text:
            self._start_timer.stop()
            self.ready = True
            self._web().setUrl(self.url(self._page))
            self.pages.setCurrentWidget(self.web)
            self._sync_buttons()

    def _on_finished(self, *_) -> None:
        self._failed("Pollen stopped.")

    def _on_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._failed("Pollen could not be started.")

    def _failed(self, why: str) -> None:
        output = "\n".join(self._output[-12:])
        self.stop()
        self._broken = True
        self._tell(f"{why}\n\n{output}".strip() + "\n\nFix the site, then reload to try again.",
                   choose=True)
        self.status.emit(why)

    # Keeping up with the sources

    def _watch(self) -> None:
        """Watch every source file, and the folders, for new ones."""
        files, folders = [], [str(self.folder)]
        for folder, subfolders, names in os.walk(self.folder):
            subfolders[:] = [s for s in subfolders if s[0] != "." and s != "compiled"]
            folders += [os.path.join(folder, s) for s in subfolders]
            files += [os.path.join(folder, n) for n in names if SOURCES.search(n)]
        self._sources = set(files)
        stale = set(self._watcher.files() + self._watcher.directories()) - set(files + folders)
        if stale:
            self._watcher.removePaths(list(stale))
        wanted = set(files + folders) - set(self._watcher.files() + self._watcher.directories())
        if wanted:
            self._watcher.addPaths(list(wanted))

    def _on_source_changed(self, *_) -> None:
        if not self._closed:
            self._reload_timer.start()

    def _on_folder_changed(self, folder: str) -> None:
        """A file came or went: a source, or only Pollen's own cache."""
        names = {os.path.join(folder, n) for n in os.listdir(folder)} if os.path.isdir(folder) \
            else set()
        here = {path for path in self._sources if os.path.dirname(path) == folder}
        if {n for n in names if SOURCES.search(n) and os.path.isfile(n)} != here:
            self._on_source_changed()

    def _on_sources_settled(self) -> None:
        if self._closed:
            return
        self._watch()  # an editor that saves by replacing the file ends its watch
        if self.ready and self.web is not None:
            if self._loading:
                self._reload_timer.start()  # once it's there
            else:
                self.web.reload()
        elif self._broken and is_pollen_site(self.folder):
            self.start()  # try the fix

    # The view

    def _web(self):
        if self.web is None:
            from PySide6.QtWebEngineCore import QWebEnginePage
            from PySide6.QtWebEngineWidgets import QWebEngineView

            class _Page(QWebEnginePage):
                def acceptNavigationRequest(self, url, kind, main_frame):
                    # Links off the site open in the usual browser.
                    if url.host() not in ("localhost", "127.0.0.1") and url.scheme() in (
                            "http", "https", "mailto"):
                        QDesktopServices.openUrl(url)
                        return False
                    return super().acceptNavigationRequest(url, kind, main_frame)

            self.web = QWebEngineView()
            self.web.setPage(_Page(self.web))
            self.web.urlChanged.connect(self._on_url_changed)
            self.web.loadStarted.connect(lambda: setattr(self, "_loading", True))
            self.web.loadFinished.connect(lambda _: setattr(self, "_loading", False))
            self.web.page().titleChanged.connect(lambda _: self._sync_buttons())
            self.pages.addWidget(self.web)
        return self.web

    def _on_url_changed(self, url: QUrl) -> None:
        if url.host() in ("localhost", "127.0.0.1") and url.port() == self.port:
            self._page = url.path() + (f"?{url.query()}" if url.hasQuery() else "")
            config.settings().setValue("site/page", self._page)
        self._sync_buttons()

    def _tell(self, text: str, choose: bool = False) -> None:
        self.message.setText(text)
        self.message_button.setVisible(choose)
        self.pages.setCurrentIndex(0)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        showing = self.ready and self.web is not None
        history = self.web.history() if showing else None
        self.back.setEnabled(bool(history and history.canGoBack()))
        self.forward.setEnabled(bool(history and history.canGoForward()))
        for button in (self.reload, self.home, self.in_browser):
            button.setEnabled(showing)
        if showing:
            self.place.setText(f"{self.folder.name}  {self._page}")
