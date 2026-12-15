import pytest
from PySide6.QtCore import Qt

from metaforic import config
from metaforic.main_window import MainWindow
from metaforic.notes import Note, format_notes, marker_line, parse_notes


def test_marker_line_gives_page_and_percent():
    assert marker_line(20.45) == "--- p. 21, 45.0% ---"
    assert marker_line(0.0) == "--- p. 1, 0.0% ---"


def test_parse_reads_points_and_old_page_markers():
    text = (
        "Forward\n\nWritten before any marker.\n"
        "--- p. 21, 45.0% ---\nUrphänomene.\n\nSecond paragraph.\n\n"
        "--- p. 3 ---\nPreface.\n"
    )
    notes = parse_notes(text)
    assert [n.position for n in notes] == [0.0, 2.0, pytest.approx(20.45)]
    assert notes[0].text == "Forward\n\nWritten before any marker."
    assert notes[2].text == "Urphänomene.\n\nSecond paragraph."


def test_format_round_trips_and_drops_empty_notes():
    notes = [Note(20.45, "Second."), Note(2.0, "First."), Note(5.5, "  \n")]
    text = format_notes(notes)
    assert text == "--- p. 3, 0.0% ---\nFirst.\n\n--- p. 21, 45.0% ---\nSecond.\n\n"
    assert parse_notes(text) == [Note(2.0, "First."), Note(pytest.approx(20.45), "Second.")]


@pytest.fixture
def window(app):
    if not config.DEFAULT_BOOK.is_file():
        pytest.skip("default book not in ~/biblio")
    notes = config.notes_path(config.DEFAULT_BOOK)
    notes.parent.mkdir(parents=True)
    notes.write_text(
        "--- p. 21, 50.0% ---\nMiddle of 21.\n\n"
        "--- p. 21, 51.0% ---\nCrowded right below it.\n\n"
        "--- p. 30, 0.0% ---\nTop of 30.\n",
        encoding="utf-8",
    )
    w = MainWindow()
    w.resize(1500, 900)
    w.open_book(config.DEFAULT_BOOK)
    w.show()
    yield w
    w.close()


def card_text(card):
    return card.toPlainText()


def anchor_y(window, card):
    """Where the card's point in the book is, in margin coordinates."""
    return window.notes._margin_y(window.viewer.y_for(card.note.position))


def test_cards_sit_level_with_their_point_as_pdf_scrolls(window):
    margin, viewer = window.notes, window.viewer
    first = margin.cards[0]
    for start in (19.9, 20.2, 20.4):
        viewer.set_position(start)
        assert first.y() == round(anchor_y(window, first))
        # Point and card move together, pixel for pixel, with the PDF.
        assert abs(first.y() - (viewer.y_for(20.5) - viewer.verticalScrollBar().value()
                                + margin._viewport_top())) <= 1


def test_crowded_cards_stack_instead_of_overlapping(window):
    window.viewer.set_position(20.3)
    first, second = window.notes.cards[:2]
    assert second.y() >= first.y() + first.height()
    assert second.y() > anchor_y(window, second)


def test_double_click_pins_a_note_to_that_line(window):
    margin, viewer = window.notes, window.viewer
    viewer.set_position(40.0)
    y = margin._viewport_top() + 300
    card = margin.add_note_at(y)
    assert viewer.y_for(card.note.position) == pytest.approx(
        viewer.verticalScrollBar().value() + 300, abs=1
    )
    assert card.y() == y
    card.insertPlainText("Gegenseitige Anordnung.")
    window.close()
    saved = parse_notes(config.notes_path(config.DEFAULT_BOOK).read_text(encoding="utf-8"))
    assert Note(pytest.approx(card.note.position, abs=0.001), "Gegenseitige Anordnung.") in saved


def test_wheel_over_margin_scrolls_pdf(window, app):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent

    bar = window.viewer.verticalScrollBar()
    before = bar.value()
    pos = QPointF(50, 300)
    event = QWheelEvent(pos, window.notes.mapToGlobal(pos), QPoint(0, 0), QPoint(0, -120),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)
    app.sendEvent(window.notes, event)
    assert bar.value() > before


def test_empty_note_is_dropped_when_left(window):
    margin = window.notes
    count = len(margin.cards)
    card = margin.add_note_at(margin._viewport_top() + 100)
    assert len(margin.cards) == count + 1
    card.delete_requested.emit()
    assert len(margin.cards) == count


def test_notes_margin_hides_and_comes_back(app):
    from PySide6.QtCore import QPointF
    if not config.DEFAULT_BOOK.is_file():
        pytest.skip("default book not in ~/biblio")
    w = MainWindow()
    w.resize(1400, 800)
    w.show()
    w.open_book(config.DEFAULT_BOOK)
    pane = w.main
    assert pane.notes_visible and w.notes_margin_action.isChecked()

    # From the margin's own right-click menu.
    menu = pane.notes.context_menu(100)
    assert [a.text() for a in menu.actions()] == ["Add Note Here", "Hide Notes Margin"]
    menu.actions()[1].trigger()
    assert not pane.notes_visible and not w.notes_margin_action.isChecked()
    app.processEvents()
    assert pane.splitter.sizes()[1] == 0  # the pages have the room

    # Back from the page's right-click menu, or the Notes menu.
    texts = [a.text() for a in pane.viewer.context_menu(QPointF(50, 50)).actions()]
    assert "Show Notes Margin" in texts and "Hide Notes Margin" not in texts
    next(a for a in pane.viewer.context_menu(QPointF(50, 50)).actions()
         if a.text() == "Show Notes Margin").trigger()
    assert pane.notes_visible and w.notes_margin_action.isChecked()
    w.notes_margin_action.trigger()
    assert not pane.notes_visible

    # Remembered next time, and Add Note brings it back.
    again = MainWindow()
    assert not again.main.notes_visible and again.beside.notes_visible
    w.add_note()
    assert pane.notes_visible and len(pane.notes.cards) >= 1
