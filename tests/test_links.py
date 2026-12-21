import pytest
from PySide6.QtCore import QElapsedTimer, QPointF

from metaforic import config
from metaforic.links import HEADER, Anchor, Links, follow, format_links, parse_links
from metaforic.main_window import MainWindow
from metaforic.project import Project


def settle(app, ms=200):
    timer = QElapsedTimer()
    timer.start()
    while timer.elapsed() < ms:
        app.processEvents()


def test_links_round_trip_through_their_file(tmp_path):
    links = Links(tmp_path / "links.tsv")
    first = links.add(Anchor("de", 20.45), Anchor("en", 18.1), "Kapitel II")
    links.add(Anchor("de", 30.0), Anchor("en", 27.5))
    text = (tmp_path / "links.tsv").read_text(encoding="utf-8")
    assert text.splitlines()[1] == "de\t20.4500\ten\t18.1000\tKapitel II\t\t\t\t"
    again = Links(tmp_path / "links.tsv")
    assert [(l.a, l.b, l.label) for l in again.links] == [
        (Anchor("de", 20.45), Anchor("en", 18.1), "Kapitel II"),
        (Anchor("de", 30.0), Anchor("en", 27.5), ""),
    ]
    assert parse_links(format_links(again.links))[0].label == "Kapitel II"
    links.remove(first)
    assert len(Links(tmp_path / "links.tsv").links) == 1


def test_pairs_read_links_from_either_side(tmp_path):
    links = Links()
    links.add(Anchor("de", 10), Anchor("en", 8))
    links.add(Anchor("en", 20), Anchor("de", 25))  # made from the English side
    links.add(Anchor("de", 5), Anchor("other", 1))
    assert links.pairs("de", "en") == [(10, 8), (25, 20)]
    assert links.pairs("en", "de") == [(8, 10), (20, 25)]
    assert [end.position for end, _ in links.in_book("de")] == [10, 25, 5]


def test_follow_maps_between_links_and_beyond_them():
    pairs = [(10.0, 8.0), (20.0, 16.0)]
    assert follow([], 3.0) is None
    assert follow(pairs, 10.0) == 8.0
    assert follow(pairs, 15.0) == pytest.approx(12.0)  # halfway between
    assert follow(pairs, 25.0) == pytest.approx(20.0)  # past the end, at the 0.8 rate
    assert follow(pairs, 5.0) == pytest.approx(4.0)
    assert follow([(10.0, 8.0)], 12.0) == pytest.approx(10.0)  # one link: page for page
    assert follow([(10.0, 1.0)], 0.0) == 0.0  # never before the start


@pytest.fixture
def two_books(app, tmp_path):
    if not config.DEFAULT_BOOK.is_file():
        pytest.skip("default book not in ~/biblio")
    project = Project.create(tmp_path / "study" / "Locher-Ernst")
    german = project.root / "Deutsch.pdf"
    english = project.root / "English.pdf"
    german.symlink_to(config.DEFAULT_BOOK)
    english.symlink_to(config.DEFAULT_BOOK)
    window = MainWindow()
    window.resize(1600, 900)
    window.show()
    window.open_book(german)
    assert window.open_beside(english)
    settle(app)
    return window, project


def test_opening_beside_shows_two_readers_and_switches_the_active_one(app, two_books):
    window, project = two_books
    assert window.beside.isVisible() and window.beside.path == project.root / "English.pdf"
    assert window.active is window.beside and window.viewer is window.beside.viewer
    assert window.main.header.isVisible()
    assert window.main.splitter.sizes()[1] > 0 and window.beside.splitter.sizes()[1] > 0
    assert window.main.notes.path != window.beside.notes.path  # a margin each

    window.main.activated.emit()
    assert window.active is window.main
    assert window.edit_menu.actions() == [window.main.viewer.copy_action,
                                          window.main.viewer.highlight_action,
                                          window.main.viewer.link_action]
    window.main.viewer.go_to(40)
    assert window.page_box.value() == 41

    window.close_beside()
    assert not window.beside.isVisible() and window.active is window.main
    assert config.beside_book() is None


def test_linking_from_one_book_to_the_other(app, two_books):
    window, project = two_books
    main, beside = window.main, window.beside
    main.viewer.go_to(20)
    beside.viewer.go_to(18)
    settle(app)

    menu = main.viewer.context_menu(QPointF(100, 100))
    start = next(a for a in menu.actions() if a.text() == "Start Link Here")
    start.trigger()
    texts = [a.text() for a in beside.viewer.context_menu(QPointF(100, 150)).actions()]
    assert "Link to Here" in texts and "Cancel Link" in texts
    next(a for a in beside.viewer.context_menu(QPointF(100, 150)).actions()
         if a.text() == "Link to Here").trigger()

    saved = Links(project.links_path).links
    assert len(saved) == 1
    link = saved[0]
    assert link.a.book == "deutsch" and int(link.a.position) == 20
    assert link.b.book == "english" and int(link.b.position) == 18
    assert len(main.viewer.link_marks) == 1 and len(beside.viewer.link_marks) == 1

    # Clicking the badge brings the other end level with it.
    beside.viewer.go_to(100)
    settle(app)
    mark = main.viewer.mark_rect(main.viewer.link_marks[0][0])
    assert main.viewer.mark_at(mark.center()) is main.viewer.link_marks[0][1]
    window.follow_link(main, main.viewer.link_marks[0][1])
    settle(app)
    there = beside.viewer.mark_rect(beside.viewer.link_marks[0][0])
    assert abs(there.center().y() - mark.center().y()) <= 2

    texts = [a.text() for a in main.viewer.context_menu(mark.center()).actions()]
    assert "Follow Link" in texts and "Remove Link" in texts


def test_scrolling_one_book_follows_the_other_by_links(app, two_books):
    window, project = two_books
    links = window.links_for(window.main)
    links.add(Anchor("deutsch", 10.0), Anchor("english", 20.0))
    links.add(Anchor("deutsch", 30.0), Anchor("english", 60.0))
    window.follow_action.setChecked(True)

    window.main.viewer.go_to(20)  # halfway between the links
    settle(app)
    assert window.beside.middle_position() == pytest.approx(
        links.follow("deutsch", "english", window.main.middle_position()), abs=0.02)
    assert 39 < window.beside.middle_position() < 42

    window.follow_action.setChecked(False)
    window.main.viewer.go_to(25)
    settle(app)
    assert window.beside.middle_position() < 42  # stays put


def test_links_need_a_project(app, tmp_path):
    if not config.DEFAULT_BOOK.is_file():
        pytest.skip("default book not in ~/biblio")
    window = MainWindow()
    window.show()
    window.open_book(config.DEFAULT_BOOK)
    texts = [a.text() for a in window.viewer.context_menu(QPointF(100, 100)).actions()]
    assert "Start Link Here" not in texts


def test_two_books_come_back_where_each_was_left(app, two_books):
    """Opening and laying out one of a linked pair doesn't pull the other along."""
    window, _ = two_books
    first, second = window.main.path, window.beside.path
    window.links_for(window.main).add(Anchor(window.main.book_id, 10.0),
                                      Anchor(window.beside.book_id, 12.0))
    window.follow_action.setChecked(False)
    window.main.viewer.set_position(40.3)
    window.beside.viewer.set_position(7.6)
    window.follow_action.blockSignals(True)
    window.follow_action.setChecked(True)  # for the next launch
    window.follow_action.blockSignals(False)
    config.settings().setValue("reader/follow", True)
    window.close()

    reopened = MainWindow()
    reopened.open_book(first)
    reopened.open_beside(second)
    reopened.resize(1500, 800)
    reopened.show()
    for _ in range(5):
        app.processEvents()
    assert reopened.follow_action.isChecked()
    assert reopened.main.viewer.position() == pytest.approx(40.3, abs=0.005)
    assert reopened.beside.viewer.position() == pytest.approx(7.6, abs=0.005)


def test_passages_round_trip_and_old_files_still_load(tmp_path):
    german = Anchor("de", 3.1, "Der Geist\tlebt.", ((3, (50.0, 60.0, 300.0, 72.0)),
                                                    (4, (50.0, 20.0, 120.0, 32.0))))
    links = Links(tmp_path / "links.tsv")
    links.add(german, Anchor("en", 2.9, "The spirit lives.", ((2, (40.0, 500.0, 200.0, 512.0)),)))
    again = Links(tmp_path / "links.tsv").links[0]
    assert again.a.text == "Der Geist lebt." and again.a.bands == german.bands
    assert again.a.pages() == {3: [(50.0, 60.0, 300.0, 72.0)], 4: [(50.0, 20.0, 120.0, 32.0)]}
    assert again.b.is_passage and not Anchor("de", 1.0).is_passage

    old = "Book\tPosition\tLinked book\tLinked position\tLabel\nde\t1.0000\ten\t2.0000\tKap\n"
    (tmp_path / "old.tsv").write_text(old, encoding="utf-8")
    (link,) = Links(tmp_path / "old.tsv").links
    assert (link.a, link.b, link.label) == (Anchor("de", 1.0), Anchor("en", 2.0), "Kap")
    assert parse_links(HEADER + "\nde\t1\ten\t2\t\t\t\t3:bad\t\n") == []
