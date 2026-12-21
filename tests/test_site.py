import socket

import pytest
from PySide6.QtCore import QEventLoop, QTimer

from metaforic import config, site_view
from metaforic.main_window import SITE, MainWindow
from metaforic.site_view import SiteView, find_raco
from tests.test_library import wait_for

needs_pollen = pytest.mark.skipif(find_raco() is None, reason="Racket isn't installed")


@pytest.fixture
def site(tmp_path):
    folder = config.SITE_DIR
    folder.mkdir(parents=True)
    (folder / "pollen.rkt").write_text("#lang racket/base\n(provide (all-defined-out))\n",
                                       encoding="utf-8")
    (folder / "index.html.pm").write_text("#lang pollen\n\n◊h1{Erste Fassung}\n",
                                          encoding="utf-8")
    (folder / "zweite.html.pm").write_text("#lang pollen\n\n◊h1{Zweite Seite}\n",
                                           encoding="utf-8")
    return folder


def page_text(app, view):
    found = []
    loop = QEventLoop()
    view.web.page().toPlainText(lambda text: (found.append(text), loop.quit()))
    QTimer.singleShot(5000, loop.quit)
    loop.exec()
    return found[0] if found else ""


def listening(port):
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) == 0


def test_without_a_site_it_says_how_to_choose_one(app):
    view = SiteView()
    view.activate()
    assert "no Pollen site" in view.message.text()
    assert view.message_button.isVisibleTo(view) and view.server is None


def test_without_racket_it_says_so(app, site, monkeypatch):
    monkeypatch.setattr(site_view, "find_raco", lambda: None)
    view = SiteView()
    view.activate()
    assert "raco wasn't found" in view.message.text()


@needs_pollen
def test_shows_the_site_and_keeps_up_with_its_sources(app, site):
    window = MainWindow()
    window.resize(1200, 800)
    window.show()
    window.show_site()
    view = window.site
    assert window.mode_tabs.currentIndex() == SITE and not window.navigation_bar.isVisible()
    assert wait_for(app, lambda: view.ready, 60000), view._output
    assert wait_for(app, lambda: "Erste Fassung" in page_text(app, view), 30000)
    assert view.home.isEnabled() and "index.html" in view.place.text()

    view._reload_timer.setInterval(50)
    (site / "index.html.pm").write_text("#lang pollen\n\n◊h1{Neue Fassung}\n", encoding="utf-8")
    assert wait_for(app, lambda: "Neue Fassung" in page_text(app, view), 30000)

    view.go("/zweite.html")
    assert wait_for(app, lambda: "Zweite Seite" in page_text(app, view), 30000)
    assert config.settings().value("site/page") == "/zweite.html"

    port = view.port
    assert listening(port)
    window.close()  # the server goes with the app
    assert view.server is None and not listening(port)


@needs_pollen
def test_it_serves_this_machine_only(app, site):
    view = SiteView()
    view.activate()
    assert wait_for(app, lambda: view.ready, 60000)
    assert any("only to localhost" in line for line in view._output)
    view.stop()


@needs_pollen
def test_a_broken_site_says_why_and_a_fix_brings_it_back(app, site):
    (site / "pollen.rkt").write_text("#lang racket/base\n(this is not racket\n", encoding="utf-8")
    view = SiteView()
    view._reload_timer.setInterval(50)
    view.activate()
    assert wait_for(app, lambda: view.ready or view.server is None, 60000)
    if view.ready:  # Pollen only reads pollen.rkt when a page is asked for
        assert wait_for(app, lambda: "read-syntax" in page_text(app, view)
                        or "expected a `)`" in page_text(app, view), 30000)
    (site / "pollen.rkt").write_text("#lang racket/base\n(provide (all-defined-out))\n",
                                     encoding="utf-8")
    assert wait_for(app, lambda: view.ready and "Erste Fassung" in page_text(app, view), 60000)
    view.stop()
