from datetime import date, timedelta

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from metaforic import config
from metaforic.glossary import Term, format_glossary
from metaforic.learn_view import LearnView
from metaforic.learning import BOX_DAYS, Progress, Record, Session
from metaforic.main_window import MainWindow

TODAY = date(2026, 12, 15)


def test_right_answers_climb_the_boxes_and_wrong_ones_start_again(tmp_path):
    progress = Progress(tmp_path / "learning.json")
    leib = Term("Leib", "body")
    assert progress.due([leib], TODAY) == [leib]  # never seen: due
    progress.answer(leib, True, TODAY)
    assert progress.record(leib) == Record(box=2, right=1, wrong=0, last="2026-12-15")
    assert progress.due([leib], TODAY) == []  # box 2 waits a day
    assert progress.due([leib], TODAY + timedelta(days=BOX_DAYS[2])) == [leib]
    progress.answer(leib, False, TODAY)
    assert progress.record(leib).box == 1 and progress.due([leib], TODAY) == [leib]

    again = Progress(tmp_path / "learning.json")  # saved after every answer
    assert again.record(Term("leib")) == Record(box=1, right=1, wrong=1, last="2026-12-15")


def test_a_missed_card_comes_round_once_more_in_the_session():
    cards = [Term("Leib", "body"), Term("Ebene", "plane")]
    session = Session(cards, Progress(), shuffle=False)
    session.answer(False)  # Leib missed
    assert [t.german for t in session.queue] == ["Ebene", "Leib"]
    session.answer(True)
    session.answer(False)  # Leib missed again: not repeated a third time
    assert session.done and (session.right, session.wrong, session.total) == (1, 2, 2)


@pytest.fixture
def view(app, tmp_path):
    glossary = tmp_path / "glossary.md"
    glossary.write_text(format_glossary([
        Term("Leib", "the living **body**"), Term("Ebene", "plane"), Term("jedem"),
    ]), encoding="utf-8")
    view = LearnView()
    view.resize(800, 600)
    view.show()
    view.load(glossary, tmp_path / "learning.json", "GA 10")
    return view


def test_view_counts_cards_and_leaves_out_terms_without_notes(view):
    assert view.counts.text() == "2 cards · 2 due today · 1 without notes left out"
    view.only_with_notes.setChecked(False)
    assert view.counts.text() == "3 cards · 3 due today"


def test_flipping_and_marking_cards_with_keys(view):
    view.start(due_only=True)
    assert view.pages.currentIndex() == 1
    first = view.session.current
    assert view.front.text() == first.german and view.back.isHidden()
    QTest.keyClick(view, Qt.Key.Key_Right)  # can't mark before seeing the answer
    assert view.session.current is first
    QTest.keyClick(view, Qt.Key.Key_Space)
    assert not view.back.isHidden() and first.notes.split()[0] in view.back.toPlainText()
    QTest.keyClick(view, Qt.Key.Key_Right)  # got it
    second = view.session.current
    assert second is not first
    QTest.keyClick(view, Qt.Key.Key_Space)
    QTest.keyClick(view, Qt.Key.Key_Left)  # missed: it comes round again
    assert view.session.current is second
    view.show_answer()
    view.got.click()
    assert view.pages.currentIndex() == 2
    assert view.summary.text().startswith("Done: 2 right and 1 missed, from 2 cards")
    assert view.progress.record(first).box == 2 and view.progress.record(second).box == 2


def test_learn_tab_shows_the_open_books_glossary(app):
    if not config.DEFAULT_BOOK.is_file():
        pytest.skip("default book not in ~/biblio")
    window = MainWindow()
    window.show()
    window.open_book(config.DEFAULT_BOOK)
    window.add_to_glossary(Term("Leib", page=3))
    window.glossary.notes.setPlainText("body")  # not saved yet: Learn saves it
    assert [window.mode_tabs.tabText(i) for i in range(5)] == [
        "Translate", "Learn", "Search", "Journal", "Site"]

    window.show_learn()
    assert window.views.currentWidget() is window.learn
    assert window.navigation_bar.isHidden()
    assert window.learn.counts.text().startswith("1 card ·")
    window.show_translate()
    assert window.views.currentIndex() == 0 and not window.navigation_bar.isHidden()


def test_the_app_has_its_icon_at_every_size():
    from metaforic.app import ICON_SIZES, app_icon

    icon = app_icon()
    assert not icon.isNull()
    assert sorted(s.width() for s in icon.availableSizes()) == list(ICON_SIZES)
