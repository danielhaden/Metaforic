from datetime import date, timedelta

from metaforic import config, journal_view
from metaforic.journal import Journal, is_journal
from metaforic.journal_view import JournalView
from metaforic.main_window import JOURNAL, MainWindow
from metaforic.search_index import books_in

TODAY = date.today()
YESTERDAY = TODAY - timedelta(days=1)


def test_one_markdown_file_a_day_and_none_for_an_empty_day(tmp_path):
    journal = Journal(tmp_path / "Journal")
    journal.write(TODAY, "## Reading\n\nGA 10, the first chapter.\n")
    assert (tmp_path / "Journal" / f"{TODAY.isoformat()}.md").read_text().startswith("## Reading")
    assert is_journal(tmp_path / "Journal")
    assert journal.days() == [TODAY] and journal.preview(TODAY) == "GA 10, the first chapter."
    journal.write(TODAY, "  \n")
    assert journal.days() == [] and journal.read(TODAY) == ""


def test_writing_saves_after_a_pause_and_on_leaving_the_day(app):
    view = JournalView()
    assert view.day == TODAY and view.page.toPlainText() == ""
    view.page.setPlainText("Read Kühlewind, The Gentle Will.")
    assert "Editing" in view.footer.text()
    view._save_timer.timeout.emit()
    path = config.journal_root() / f"{TODAY.isoformat()}.md"
    assert path.read_text(encoding="utf-8") == "Read Kühlewind, The Gentle Will."
    assert view.entries.count() == 1 and "Kühlewind" in view.entries.item(0).text()
    assert "5 words" in view.footer.text() and "Saved" in view.footer.text()

    view.show_day(YESTERDAY)
    view.page.setPlainText("Meditated twenty minutes.")
    view.show_day(TODAY)  # saved on the way, without waiting
    assert view.journal.days() == [TODAY, YESTERDAY]
    assert view.page.toPlainText() == "Read Kühlewind, The Gentle Will."
    assert not view.today_button.isEnabled()

    view.entries.setCurrentRow(1)
    assert view.day == YESTERDAY and view.page.toPlainText() == "Meditated twenty minutes."
    assert view.today_button.isEnabled()
    fmt = view.calendar.dateTextFormat(journal_view.to_qdate(YESTERDAY))
    assert fmt.fontUnderline()


def test_no_writing_ahead_of_today(app):
    view = JournalView()
    view.show_day(TODAY + timedelta(days=3))
    assert view.day == TODAY


def test_it_moves_on_to_the_new_day_unless_another_was_chosen(app, monkeypatch):
    view = JournalView()
    view.page.setPlainText("Late at night.")

    class Tomorrow(date):
        @classmethod
        def today(cls):
            return TODAY + timedelta(days=1)

    monkeypatch.setattr(journal_view, "date", Tomorrow)
    view.activate()
    assert view.day == TODAY + timedelta(days=1) and view.page.toPlainText() == ""
    assert view.journal.read(TODAY) == "Late at night."
    view.show_day(TODAY)
    view.activate()
    assert view.day == TODAY  # chosen, so it stays


def test_the_library_and_search_leave_the_journal_alone(app):
    Journal(config.journal_root()).write(TODAY, "# A day\n")
    assert books_in(config.library_root()) == []


def test_journal_tab_saves_when_leaving_and_closing(app):
    window = MainWindow()
    window.show()
    window.show_journal()
    assert window.mode_tabs.currentIndex() == JOURNAL and window.journal.page.hasFocus() \
        or window.views.currentIndex() == JOURNAL
    window.journal.page.setPlainText("Before switching tabs.")
    window.show_translate()
    assert window.journal.journal.read(TODAY) == "Before switching tabs."
    window.show_journal()
    window.journal.page.setPlainText("Before closing.")
    window.close()
    assert window.journal.journal.read(TODAY) == "Before closing."


def test_previews_skip_headings_and_markdown(tmp_path):
    journal = Journal(tmp_path)
    journal.write(TODAY, "## Reading\n\nStarted **The Gentle Will**, *slowly*.\n")
    assert journal.preview(TODAY) == "Started The Gentle Will, slowly."
    journal.write(TODAY, "# Only a heading\n")
    assert journal.preview(TODAY) == "Only a heading"
