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
    ed.resize(400, 200)
    ed.load(path, page_count=50)
    ed.show()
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


def test_anchors_pair_marker_lines_with_pages(editor):
    # Lines: 0 preamble, 2 "p. 3", 5 "p. 21", 8 "p. 30", 11 is past the end.
    pages, lines = editor.anchors()
    assert pages == [0.0, 2, 20, 29, 50]
    assert lines == [0, 2, 5, 8, 11]


def test_anchors_skip_markers_out_of_page_order(app, tmp_path):
    path = tmp_path / "book.txt"
    path.write_text("--- p. 10 ---\na\n--- p. 4 ---\nb\n--- p. 12 ---\nc", encoding="utf-8")
    ed = NotesEditor()
    ed.load(path, page_count=50)
    pages, lines = ed.anchors()
    assert pages == [9, 11, 50]
    assert lines == [0, 4, 6]


def test_set_position_puts_marker_on_top(editor):
    editor.set_position(20.0)
    assert editor.firstVisibleBlock().text() == "--- p. 21 ---"
    assert editor.position() == pytest.approx(20.0)


def test_position_interpolates_between_markers(editor):
    # Page 21's section runs from line 5 to line 8, which is page 30's marker.
    editor.set_position(26.0)
    assert editor.verticalScrollBar().value() == 7
    assert editor.position() == pytest.approx(26.0)


def test_user_scrolling_reports_position(editor):
    reported = []
    editor.scrolled.connect(reported.append)
    editor.set_position(20.0)  # programmatic: not reported
    editor.verticalScrollBar().setValue(8)
    assert reported == [pytest.approx(29.0)]


def test_saves_edits_to_disk(editor):
    editor.add_note(4)
    editor.insertPlainText("Saved.")
    editor.save()
    assert "--- p. 5 ---\nSaved." in editor.path.read_text(encoding="utf-8")


@pytest.fixture
def window(app):
    if not config.DEFAULT_BOOK.is_file():
        pytest.skip("default book not in ~/biblio")
    notes = config.notes_path(config.DEFAULT_BOOK)
    notes.parent.mkdir(parents=True)
    notes.write_text(
        "\n".join(f"--- p. {p} ---\nNote on {p}.\n" for p in (5, 21, 22, 30, 45)) * 1,
        encoding="utf-8",
    )
    w = MainWindow()
    w.resize(1500, 600)
    w.open_book(config.DEFAULT_BOOK)
    w.show()
    yield w
    w.close()


def test_scrolling_pdf_scrolls_notes(window):
    window.viewer.go_to(20)
    assert window.notes.firstVisibleBlock().text() == "--- p. 21 ---"
    window.viewer.go_to(29)
    assert window.notes.firstVisibleBlock().text() == "--- p. 30 ---"


def test_scrolling_notes_scrolls_pdf(window):
    marker = window.notes.marker_for(21)
    window.notes.verticalScrollBar().setValue(marker.firstLineNumber())
    assert window.viewer.current_page == 21
    assert window.viewer.position() == pytest.approx(21.0, abs=0.01)


def test_pdf_page_tops_match_qt(window):
    tops = window.viewer.page_tops()
    for page in (0, 1, 100, window.viewer.page_count - 1):
        window.viewer.go_to(page)
        assert window.viewer.verticalScrollBar().value() == tops[page]


def test_add_note_saves_in_page_order(window):
    window.viewer.go_to(9)
    window.add_note()
    window.notes.insertPlainText("Added on 10.")
    window.close()
    saved = config.notes_path(config.DEFAULT_BOOK).read_text(encoding="utf-8")
    assert "Note on 5.\n\n--- p. 10 ---\nAdded on 10.\n\n--- p. 21 ---" in saved
