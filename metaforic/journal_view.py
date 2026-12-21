"""The Journal tab: a page a day for what was read and how meditation went.

The calendar and the list of entries choose the day; the page on the right is
that day's entry, kept as you write. The tab opens on today, and on the new
day once midnight has passed, unless another day was chosen.
"""

from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QTextCharFormat
from PySide6.QtWidgets import (
    QCalendarWidget,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from metaforic import config
from metaforic.glossary_panel import MarkdownHighlighter
from metaforic.journal import Journal, words

SAVE_DELAY_MS = 600
MEASURE = 680  # the page's widest line, in pixels
PLACEHOLDER = ("What did you read today, and what stayed with you?\n"
               "How was your meditation?")
DAY = Qt.ItemDataRole.UserRole


def long_date(day: date) -> str:
    return f"{day:%A}, {day.day} {day:%B %Y}"


def short_date(day: date) -> str:
    return f"{day:%a} {day.day} {day:%b %Y}"


def to_qdate(day: date) -> QDate:
    return QDate(day.year, day.month, day.day)


class Page(QPlainTextEdit):
    """The entry's text, kept to a readable width in the middle."""

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        side = max(24, (self.width() - MEASURE) // 2)
        self.setViewportMargins(side, 12, side, 12)


class JournalView(QWidget):
    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.journal = Journal(config.journal_root())
        self.day = date.today()
        self._following_today = True  # move on with the clock, until a day is chosen
        self._loading = False

        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(False)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.calendar.clicked.connect(lambda d: self.show_day(d.toPython()))
        self.calendar.activated.connect(lambda d: self.show_day(d.toPython()))
        self.today_button = QPushButton("Today")
        self.today_button.clicked.connect(self.show_today)
        self.entries = QListWidget()
        self.entries.setSpacing(3)
        self.entries.setWordWrap(False)
        self.entries.currentItemChanged.connect(self._on_entry_chosen)
        self.count = QLabel()
        self.count.setStyleSheet("color: palette(placeholder-text);")
        side = QWidget()
        column = QVBoxLayout(side)
        column.setContentsMargins(8, 8, 4, 8)
        column.addWidget(self.calendar)
        column.addWidget(self.today_button, 0, Qt.AlignmentFlag.AlignLeft)
        column.addWidget(QLabel("<b>Entries</b>"))
        column.addWidget(self.entries, 1)
        column.addWidget(self.count)

        self.heading = QLabel()
        heading_font = self.heading.font()
        heading_font.setPointSizeF(heading_font.pointSizeF() * 1.5)
        heading_font.setWeight(QFont.Weight.DemiBold)
        self.heading.setFont(heading_font)
        self.heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page = Page()
        self.page.setPlaceholderText(PLACEHOLDER)
        self.page.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        font = QFont()
        font.setFamilies(["Iowan Old Style", "Palatino", "Georgia", "serif"])
        font.setPointSizeF(self.font().pointSizeF() * 1.35)
        self.page.setFont(font)
        self.page.document().setDocumentMargin(8)
        self.highlighter = MarkdownHighlighter(self.page)
        self.page.textChanged.connect(self._on_edited)
        self.footer = QLabel()
        self.footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.footer.setStyleSheet("color: palette(placeholder-text);")
        writing = QWidget()
        page_column = QVBoxLayout(writing)
        page_column.setContentsMargins(0, 12, 0, 8)
        page_column.setSpacing(4)
        page_column.addWidget(self.heading)
        page_column.addWidget(self.page, 1)
        page_column.addWidget(self.footer)

        self.splitter = QSplitter()
        self.splitter.addWidget(side)
        self.splitter.addWidget(writing)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([300, 900])
        self.splitter.setChildrenCollapsible(False)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.splitter)

        self._save_timer = QTimer(self, singleShot=True, interval=SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.save)
        self._refresh_entries()
        self._load(self.day)

    # Choosing a day

    def activate(self) -> None:
        """For when the tab opens: today's page, if today is being followed,
        and the entry as it is on disk, if it was changed elsewhere."""
        self.save()
        today = date.today()
        self.calendar.setMaximumDate(to_qdate(today))
        if self._following_today and self.day != today:
            self.show_day(today)
        else:
            self._load(self.day)
        self._refresh_entries()
        self.page.setFocus()

    def show_today(self) -> None:
        self.show_day(date.today())
        self.page.setFocus()

    def show_day(self, day: date) -> None:
        day = min(day, date.today())  # no writing ahead
        self._following_today = day == date.today()
        if day != self.day:
            self.save()
            self._load(day)

    def _on_entry_chosen(self, item: QListWidgetItem | None, _=None) -> None:
        if item is not None and not self._loading:
            self.show_day(item.data(DAY))

    def _load(self, day: date) -> None:
        self._loading = True
        self.day = day
        text = self.journal.read(day)
        if text != self.page.toPlainText():
            self.page.setPlainText(text)
            cursor = self.page.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            self.page.setTextCursor(cursor)
        self.calendar.setSelectedDate(to_qdate(day))
        self._select_entry(day)
        today = date.today()
        self.heading.setText(long_date(day) + ("  ·  Today" if day == today else ""))
        self.today_button.setEnabled(day != today)
        self._loading = False
        self._update_footer(saved=True)

    # Keeping the entry

    def _on_edited(self) -> None:
        if not self._loading:
            self._update_footer(saved=False)
            self._save_timer.start()

    def save(self) -> None:
        """Write the page out, now, if it has changed."""
        self._save_timer.stop()
        text = self.page.toPlainText()
        if text == self.journal.read(self.day):
            return
        had = self.journal.path(self.day).exists()
        try:
            self.journal.write(self.day, text)
        except OSError as error:
            self.status.emit(f"Could not save the journal entry: {error}")
            return
        if had != self.journal.path(self.day).exists():
            self._refresh_entries()
        else:
            self._update_entry(self.day)
        self._update_footer(saved=True)

    def choose_folder(self) -> None:
        start = self.journal.folder if self.journal.folder.is_dir() else config.library_root()
        folder = QFileDialog.getExistingDirectory(self, "Choose Journal Folder", str(start))
        if folder:
            self.set_folder(Path(folder))

    def set_folder(self, folder: Path) -> None:
        self.save()
        config.remember_journal_root(folder)
        self.journal = Journal(folder)
        self._refresh_entries()
        self._load(self.day)

    # The list, the calendar's marks, and the footer

    def _refresh_entries(self) -> None:
        self._loading, was_loading = True, self._loading
        days = self.journal.days()
        self.entries.clear()
        for day in days:
            item = QListWidgetItem()
            item.setData(DAY, day)
            self._describe(item, day)
            self.entries.addItem(item)
        plain, marked = QTextCharFormat(), QTextCharFormat()
        marked.setFontWeight(QFont.Weight.Bold)
        marked.setFontUnderline(True)
        self.calendar.setDateTextFormat(QDate(), plain)  # clears the old marks
        for day in days:
            self.calendar.setDateTextFormat(to_qdate(day), marked)
        self._select_entry(self.day)
        self.count.setText(f"{len(days)} entr{'y' if len(days) == 1 else 'ies'}")
        self._loading = was_loading

    def _describe(self, item: QListWidgetItem, day: date) -> None:
        preview = self.journal.preview(day)
        item.setText(short_date(day) + (f"\n{preview}" if preview else ""))
        item.setToolTip(long_date(day))

    def _update_entry(self, day: date) -> None:
        for row in range(self.entries.count()):
            if self.entries.item(row).data(DAY) == day:
                self._describe(self.entries.item(row), day)

    def _select_entry(self, day: date) -> None:
        self._loading, was_loading = True, self._loading
        self.entries.setCurrentItem(next(
            (self.entries.item(r) for r in range(self.entries.count())
             if self.entries.item(r).data(DAY) == day), None))
        self._loading = was_loading

    def _update_footer(self, saved: bool) -> None:
        count = words(self.page.toPlainText())
        state = "" if not count else ("  ·  Saved" if saved else "  ·  Editing")
        self.footer.setText(f"{count} word{'' if count == 1 else 's'}{state}")
