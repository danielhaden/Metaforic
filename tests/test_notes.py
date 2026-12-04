import pytest

from metaforic import config
from metaforic.main_window import MainWindow
from metaforic.notes import NotesEditor

SAMPLE = """Thoughts on the whole book.

--- p. 3 ---
Preface.

--- p. 21 ---
Urphänomene der Anordnung.

--- p. 30 ---
Later chapter.
"""


@pytest.fixture
def editor(app, tmp_path):
    path = tmp_path / "book.txt"
    path.write_text(SAMPLE, encoding="utf-8")
    ed = NotesEditor()
    ed.load(path)
    return ed


def test_marker_for_picks_last_section_at_or_before_page(editor):
    assert editor.marker_for(0) is None
    assert editor.marker_for(2).text() == "--- p. 3 ---"
    assert editor.marker_for(20).text() == "--- p. 21 ---"
    assert editor.marker_for(25).text() == "--- p. 21 ---"
    assert editor.marker_for(400).text() == "--- p. 30 ---"


def test_add_note_inserts_in_page_order(editor):
    editor.add_note(9)
    editor.insertPlainText("Page ten.")
    text = editor.toPlainText()
    assert text.index("--- p. 3 ---") < text.index("--- p. 10 ---") < text.index("--- p. 21 ---")
    assert "--- p. 10 ---\nPage ten.\n\n--- p. 21 ---" in text


def test_add_note_appends_after_last_section(editor):
    editor.add_note(39)
    editor.insertPlainText("End.")
    assert editor.toPlainText().endswith("Later chapter.\n\n--- p. 40 ---\nEnd.")


def test_add_note_reuses_existing_section(editor):
    before = editor.toPlainText()
    editor.add_note(20)
    assert editor.toPlainText() == before
    assert editor.textCursor().block().text() == "Urphänomene der Anordnung."


def test_moving_cursor_into_section_requests_its_page(editor):
    requested = []
    editor.page_requested.connect(requested.append)
    cursor = editor.textCursor()
    cursor.setPosition(editor.toPlainText().index("Later chapter."))
    editor.setTextCursor(cursor)
    cursor.setPosition(editor.toPlainText().index("Later") + 2)
    editor.setTextCursor(cursor)  # same section: no second request
    assert requested == [29]


def test_saves_edits_to_disk(editor):
    editor.add_note(4)
    editor.insertPlainText("Saved.")
    editor.save()
    assert "--- p. 5 ---\nSaved." in editor.path.read_text(encoding="utf-8")


@pytest.mark.skipif(not config.DEFAULT_BOOK.is_file(), reason="default book not in ~/biblio")
def test_window_links_notes_and_pdf(app):
    window = MainWindow()
    window.open_book(config.DEFAULT_BOOK)
    window.show()
    window.viewer.go_to(20)
    window.add_note()
    window.notes.insertPlainText("Note on 21.")
    window.viewer.go_to(5)
    window.add_note()

    # Clicking back into the page-21 note brings the PDF back to page 21.
    cursor = window.notes.textCursor()
    cursor.setPosition(window.notes.toPlainText().index("Note on 21."))
    window.notes.setTextCursor(cursor)
    assert window.viewer.current_page == 20

    window.close()
    saved = config.notes_path(config.DEFAULT_BOOK).read_text(encoding="utf-8")
    assert saved == "--- p. 6 ---\n\n\n--- p. 21 ---\nNote on 21."
