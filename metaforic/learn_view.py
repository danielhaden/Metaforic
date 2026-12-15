"""The Learn view: flashcards from the glossary, filling the window."""

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from metaforic.glossary import Term, read_glossary
from metaforic.learning import TOP_BOX, Progress, Session
from metaforic.lookup_card import ICON_SIZE, speaker_icon

CARD_WIDTH = 640


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


class LearnView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.glossary_path: Path | None = None
        self.terms: list[Term] = []
        self.progress = Progress()
        self.session: Session | None = None
        self.speaker = None  # says the term aloud, when speech is set up
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.heading = QLabel("Flashcards")
        self.heading.setStyleSheet("font-size: 20px; font-weight: bold;")
        self.heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.counts = QLabel()
        self.counts.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.only_with_notes = QCheckBox("Only terms with notes")
        self.only_with_notes.setChecked(True)
        self.only_with_notes.toggled.connect(lambda _: self._show_start())

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_start())
        self.pages.addWidget(self._build_card())
        self.pages.addWidget(self._build_done())

        column = QVBoxLayout()
        column.setSpacing(10)
        column.addWidget(self.heading)
        column.addWidget(self.counts)
        column.addWidget(self.only_with_notes, 0, Qt.AlignmentFlag.AlignCenter)
        column.addWidget(self.pages, 1)
        holder = QWidget()
        holder.setMaximumWidth(CARD_WIDTH)
        holder.setLayout(column)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.addStretch(1)
        outer.addWidget(holder, 4)
        outer.addStretch(1)

    # Pages

    def _build_start(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addStretch(1)
        self.start_message = QLabel()
        self.start_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.start_message.setWordWrap(True)
        layout.addWidget(self.start_message)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.study_due = QPushButton()
        self.study_due.setDefault(True)
        self.study_due.clicked.connect(lambda: self.start(due_only=True))
        self.study_all = QPushButton()
        self.study_all.clicked.connect(lambda: self.start(due_only=False))
        buttons.addWidget(self.study_due)
        buttons.addWidget(self.study_all)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addStretch(2)
        return page

    def _build_card(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.place = QLabel()
        self.place.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.place.setStyleSheet("color: palette(mid);")
        layout.addWidget(self.place)

        card = QFrame()
        card.setObjectName("Flashcard")
        card.setStyleSheet("#Flashcard { background: palette(base); border: 1px solid palette(mid);"
                           " border-radius: 10px; }")
        inside = QVBoxLayout(card)
        inside.setContentsMargins(24, 24, 24, 24)
        front = QHBoxLayout()
        front.addStretch(1)
        self.front = QLabel()
        self.front.setStyleSheet("font-size: 32px; font-weight: bold;")
        self.front.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        front.addWidget(self.front)
        self.say = QPushButton()
        self.say.setIcon(speaker_icon(18))
        self.say.setIconSize(QSize(18, 18))
        self.say.setFlat(True)
        self.say.setToolTip("Say it (P)")
        self.say.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.say.clicked.connect(self.say_term)
        front.addWidget(self.say)
        front.addStretch(1)
        inside.addLayout(front)
        self.back = QTextBrowser()
        self.back.setOpenExternalLinks(True)
        self.back.setFrameShape(QFrame.Shape.NoFrame)
        self.back.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        inside.addWidget(self.back, 1)
        layout.addWidget(card, 1)

        buttons = QHBoxLayout()
        self.reveal = QPushButton("Show Answer   (Space)")
        self.reveal.clicked.connect(self.show_answer)
        self.missed = QPushButton("✗  Missed It   (←)")
        self.missed.clicked.connect(lambda: self.answer(False))
        self.got = QPushButton("✓  Got It   (→)")
        self.got.clicked.connect(lambda: self.answer(True))
        for button in (self.reveal, self.missed, self.got):
            button.setMinimumHeight(36)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # keys go to the view
            buttons.addWidget(button)
        layout.addLayout(buttons)
        return page

    def _build_done(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addStretch(1)
        self.summary = QLabel()
        self.summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.summary.setStyleSheet("font-size: 16px;")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        again = QPushButton("Back to Flashcards")
        again.clicked.connect(self._show_start)
        layout.addWidget(again, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addStretch(2)
        return page

    # Loading

    def load(self, glossary: Path | None, learning: Path | None, title: str) -> None:
        """Read the glossary afresh, for its latest terms and notes."""
        self.glossary_path = glossary
        self.terms = read_glossary(glossary) if glossary is not None else []
        self.progress = Progress(learning)
        self.heading.setText(f"Flashcards — {title}" if title else "Flashcards")
        self.heading.setToolTip(str(glossary or ""))
        if self.session is None or self.pages.currentIndex() != 1:
            self._show_start()

    def cards(self) -> list[Term]:
        if self.only_with_notes.isChecked():
            return [t for t in self.terms if t.notes.strip()]
        return list(self.terms)

    def _show_start(self) -> None:
        self.session = None
        cards = self.cards()
        due = self.progress.due(cards)
        skipped = len(self.terms) - len(cards)
        counts = f"{_count(len(cards), 'card')} · {len(due)} due today"
        if skipped:
            counts += f" · {skipped} without notes left out"
        self.counts.setText(counts)
        if not self.terms:
            self.start_message.setText(
                "The glossary is empty. Right-click words on the page and add them to the "
                "glossary, with notes on what they mean; they become flashcards here.")
        elif not cards:
            self.start_message.setText(
                "None of the glossary's terms has notes yet. Write what each means in the "
                "glossary's notes, or untick “Only terms with notes”.")
        elif due:
            self.start_message.setText("Go through the cards that are due, or all of them.")
        else:
            self.start_message.setText("Nothing is due today. You can still go through them all.")
        self.study_due.setText(f"Study {len(due)} Due")
        self.study_due.setEnabled(bool(due))
        self.study_all.setText(f"Study All {len(cards)}")
        self.study_all.setEnabled(bool(cards))
        self.only_with_notes.setEnabled(True)
        self.pages.setCurrentIndex(0)

    # A session

    def start(self, due_only: bool = True) -> None:
        cards = self.cards()
        if due_only:
            cards = self.progress.due(cards)
        if not cards:
            return
        self.session = Session(cards, self.progress)
        self.only_with_notes.setEnabled(False)
        self.pages.setCurrentIndex(1)
        self._show_card()
        self.setFocus()

    def _show_card(self) -> None:
        session = self.session
        if session is None or session.done:
            self._finish()
            return
        term = session.current
        record = self.progress.record(term)
        answered = session.right + session.wrong
        self.place.setText(
            f"Card {answered + 1} · {len(session.queue)} to go · box {record.box} of {TOP_BOX}"
            + (f" · {record.right} right, {record.wrong} missed" if record.right or record.wrong
               else ""))
        self.front.setText(term.german)
        self.say.setVisible(self.speaker is not None and self.speaker.available())
        self.back.clear()
        self.back.hide()
        self.reveal.show()
        self.missed.hide()
        self.got.hide()

    def show_answer(self) -> None:
        if self.session is None or self.session.done:
            return
        term = self.session.current
        if term.notes.strip():
            self.back.setMarkdown(term.notes)
        else:
            self.back.setHtml("<i>No notes yet. Add some in the glossary.</i>")
        self.back.show()
        self.reveal.hide()
        self.missed.show()
        self.got.show()

    def answer(self, right: bool) -> None:
        if self.session is None or self.session.done or self.reveal.isVisible():
            return
        self.session.answer(right)
        self._show_card()

    def _finish(self) -> None:
        session = self.session
        if session is not None:
            self.summary.setText(
                f"Done: {session.right} right and {session.wrong} missed, from "
                f"{_count(session.total, 'card')}. Missed cards come round again next time.")
        self.session = None
        self.only_with_notes.setEnabled(True)
        self.pages.setCurrentIndex(2)

    def say_term(self) -> None:
        if self.session is not None and not self.session.done and self.speaker is not None:
            self.speaker.say(self.session.current.german)

    def keyPressEvent(self, event) -> None:
        on_card = self.pages.currentIndex() == 1
        key = event.key()
        if on_card and key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.reveal.isVisible():
                self.show_answer()
            return
        if on_card and key == Qt.Key.Key_Right:
            self.answer(True)
            return
        if on_card and key == Qt.Key.Key_Left:
            self.answer(False)
            return
        if on_card and key == Qt.Key.Key_P:
            self.say_term()
            return
        if on_card and key == Qt.Key.Key_Escape:
            self._finish()
            return
        super().keyPressEvent(event)
