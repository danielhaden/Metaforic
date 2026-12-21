from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from metaforic.links import Links
from metaforic.main_window import MainWindow
from metaforic.project import Project
from tests.test_highlights import act, point, select

GERMAN = "\n\n".join(f"Absatz {n}: " + "Die Wirkung folgt der Ursache nach. " * 12 for n in range(20))
ENGLISH = "\n\n".join(f"Paragraph {n}: " + "The effect follows the cause. " * 12 for n in range(20))


def make_window(app, tmp_path):
    project = Project.create(tmp_path / "shelf" / "GA 120")
    (project.root / "Vortrag.md").write_text(GERMAN, encoding="utf-8")
    (project.root / "Lecture.md").write_text(ENGLISH, encoding="utf-8")
    window = MainWindow()
    window.resize(1600, 900)
    window.show()
    window.open_book(project.root / "Vortrag.md")
    window.open_beside(project.root / "Lecture.md")
    app.processEvents()
    return window, project


def test_selections_are_linked_with_l(app, tmp_path):
    window, project = make_window(app, tmp_path)
    german, english = window.main.viewer, window.beside.viewer
    select(german, 2, 9)
    window.set_active(window.main)
    assert german.link_action.isEnabled() and german.link_action in window.edit_menu.actions()
    window.activateWindow()
    german.setFocus()
    QTest.keyClick(german, Qt.Key.Key_L)
    assert window._link_start[1].text == "Die Wirkung folgt der Ursache nach. Die Wirkung"
    assert german.pending_passage and not german.selection()  # outlined until linked
    assert "select the matching passage" in window.statusBar().currentMessage()

    select(english, 2, 6)
    english.setFocus()
    QTest.keyClick(english, Qt.Key.Key_L)
    (link,) = Links(project.links_path).links
    assert link.a.book == "vortrag" and link.b.book == "lecture"
    assert link.b.text == "The effect follows the cause."
    assert link.a.position < 0.3 and link.a.is_passage
    assert german.pending_passage is None and not english.selection()
    assert len(german.link_passages) == 1 and len(english.link_passages) == 1
    assert len(german.link_marks) == 1  # still a badge to click


def test_a_linked_passage_is_followed_and_removed_from_its_menu(app, tmp_path):
    window, project = make_window(app, tmp_path)
    german, english = window.main.viewer, window.beside.viewer
    select(german, 2, 9)
    act(german.context_menu(point(german, 5)), "Start Link from Selection").trigger()
    select(english, 30, 34)
    act(english.context_menu(point(english, 32)), "Link to Selection").trigger()
    assert len(Links(project.links_path).links) == 1

    english.go_to(3)
    app.processEvents()
    menu = german.context_menu(point(german, 5))
    act(menu, "Follow Link").trigger()
    assert english._flashing == Links(project.links_path).links[0].b.pages()
    act(german.context_menu(point(german, 5)), "Remove Link").trigger()
    assert Links(project.links_path).links == [] and german.link_passages == []


def test_a_point_can_still_be_linked_to_a_passage(app, tmp_path):
    window, project = make_window(app, tmp_path)
    german, english = window.main.viewer, window.beside.viewer
    act(german.context_menu(point(german, 40)), "Start Link Here").trigger()
    select(english, 2, 6)
    texts = [a.text() for a in english.context_menu(point(english, 4)).actions()]
    assert "Link to Selection" in texts and "Link to Here" in texts
    act(english.context_menu(point(english, 4)), "Cancel Link").trigger()
    assert window._link_start is None


def test_l_outside_a_project_says_why(app, tmp_path):
    book = tmp_path / "Lose.md"
    book.write_text(GERMAN, encoding="utf-8")
    window = MainWindow()
    window.show()
    window.open_book(book)
    app.processEvents()
    select(window.viewer, 2, 4)
    window.link_selection(window.main)
    assert "project" in window.statusBar().currentMessage()
