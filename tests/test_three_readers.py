from metaforic import app as app_module
from metaforic import config
from metaforic.links import Anchor
from metaforic.main_window import MainWindow
from metaforic.project import Project
from tests.test_library import wait_for
from tests.test_links import settle

TEXT = "\n\n".join(f"Absatz {n}: " + "Die Wirkung folgt der Ursache nach. " * 12 for n in range(60))


def books(tmp_path, *names):
    project = Project.create(tmp_path / "shelf" / "GA 10")
    paths = []
    for name in names:
        path = project.root / f"{name}.md"
        path.write_text(TEXT, encoding="utf-8")
        paths.append(path)
    return project, paths


def make_window(app):
    window = MainWindow()
    window.resize(1800, 900)
    window.show()
    app.processEvents()
    return window


def shown(window):
    return [pane.path.stem for pane in window.open_readers()]


def test_open_beside_fills_to_the_right_then_replaces_the_right_most(app, tmp_path):
    _, (de, en, fr, it) = books(tmp_path, "Deutsch", "English", "Français", "Italiano")
    window = make_window(app)
    window.open_book(de)
    window.open_beside(en)
    assert shown(window) == ["Deutsch", "English"]
    window.open_beside(fr)
    assert shown(window) == ["Deutsch", "English", "Français"]
    assert window.active is window.third
    assert all(p.header.isVisible() for p in window.readers)
    assert wait_for(app, lambda: min(window.splitter.sizes()[1:]) > 300)
    widths = window.splitter.sizes()[1:]
    assert max(widths) - min(widths) <= 2  # shared equally

    window.open_beside(it)
    assert shown(window) == ["Deutsch", "English", "Italiano"]
    assert config.beside_book("third") == it


def test_closing_one_beside_leaves_the_others(app, tmp_path):
    _, (de, en, fr, it) = books(tmp_path, "Deutsch", "English", "Français", "Italiano")
    window = make_window(app)
    window.open_book(de)
    window.open_beside(en)
    window.open_beside(fr)
    window.beside.close_requested.emit()  # its ✕
    assert shown(window) == ["Deutsch", "Français"]
    assert config.beside_book("beside") is None
    assert window.active is window.third  # the last opened, still
    window.open_beside(it)  # back into the free place, between the two
    assert shown(window) == ["Deutsch", "Italiano", "Français"]

    window.set_active(window.beside)
    window.close_beside()  # the menu command closes the active one
    assert shown(window) == ["Deutsch", "Français"]
    window.close_beside()  # else the right-most
    assert shown(window) == ["Deutsch"]
    assert not window.main.header.isVisible()
    assert not window.close_beside_action.isEnabled()


def test_scrolling_keeps_both_books_beside_level(app, tmp_path):
    project, (de, en, fr) = books(tmp_path, "Deutsch", "English", "Français")
    window = make_window(app)
    window.open_book(de)
    window.open_beside(en)
    window.open_beside(fr)
    settle(app)  # each reader's notes margin is sized once it's shown
    links = window.links_for(window.main)
    links.add(Anchor("deutsch", 1.0), Anchor("english", 2.0))
    links.add(Anchor("deutsch", 1.0), Anchor("français", 3.0))
    window.follow_action.setChecked(True)
    window.main.show_position_at(1.0, window.main.viewer.viewport().height() / 2)
    app.processEvents()
    assert abs(window.beside.middle_position() - 2.0) < 0.05
    assert abs(window.third.middle_position() - 3.0) < 0.05


def test_following_a_link_from_the_middle_opens_to_its_right(app, tmp_path):
    project, (de, en, fr) = books(tmp_path, "Deutsch", "English", "Français")
    project.book_id(fr)
    window = make_window(app)
    window.open_book(de)
    window.open_beside(en)
    link = window.links_for(window.main).add(Anchor("english", 1.0), Anchor("français", 2.0))
    window.follow_link(window.beside, link)
    assert shown(window) == ["Deutsch", "English", "Français"]
    assert window.active is window.beside


def test_three_books_come_back_after_a_restart(app, tmp_path, monkeypatch):
    _, (de, en, fr) = books(tmp_path, "Deutsch", "English", "Français")
    window = make_window(app)
    window.open_book(de)
    window.open_beside(en)
    window.open_beside(fr)
    window.close()

    made = []
    monkeypatch.setattr(app_module, "QApplication", lambda argv: app)
    monkeypatch.setattr(app, "exec", lambda: 0)
    monkeypatch.setattr(app_module, "MainWindow", lambda: made.append(MainWindow()) or made[0])
    assert app_module.main(["metaforic"]) == 0
    assert shown(made[0]) == ["Deutsch", "English", "Français"]
    assert made[0].active is made[0].main
