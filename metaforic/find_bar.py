"""The bar for finding a word in the open book, above the pages.

Right-click a page and choose Search in Text, or press Ctrl+F. Matches are
marked as you type; Enter goes to the next and Shift+Enter to the one before.
"""

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QToolButton,
    QWidget,
)

from metaforic import config
from metaforic.search_text import Match, Query
from metaforic.search_view import MATCHES

TYPING_MS = 150  # a pause in typing before looking


class FindBar(QWidget):
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.viewer = None  # the pages being searched
        self._scope = None  # the passage the search can be kept to

        self.box = QLineEdit()
        self.box.setPlaceholderText("Find a word in this text")
        self.box.setClearButtonEnabled(True)
        self.box.setMinimumWidth(180)
        self.box.setMaximumWidth(340)
        self.box.installEventFilter(self)
        self.match_box = QComboBox()
        for match, label in MATCHES.items():
            self.match_box.addItem(label, match.value)
        self.match_box.setCurrentIndex(max(0, self.match_box.findData(
            config.settings().value("find/match", Match.WORD.value, type=str))))
        self.in_selection = QCheckBox("Selection only")
        self.in_selection.setToolTip("Look only in the passage that was selected")
        self.previous = QToolButton(text="‹", toolTip="Previous match (Shift+Enter)",
                                    autoRaise=True)
        self.next = QToolButton(text="›", toolTip="Next match (Enter)", autoRaise=True)
        self.count = QLabel()
        self.close_button = QToolButton(text="✕", toolTip="Close (Esc)", autoRaise=True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 4, 2)
        layout.addWidget(QLabel("Find:"))
        layout.addWidget(self.box, 2)
        for widget in (self.previous, self.next, self.count, self.match_box, self.in_selection):
            layout.addWidget(widget)
        layout.addStretch(1)
        layout.addWidget(self.close_button)

        self._typing = QTimer(self, singleShot=True, interval=TYPING_MS)
        self._typing.timeout.connect(self.look)
        self.box.textEdited.connect(lambda _: self._typing.start())
        self.box.textChanged.connect(lambda text: text or self.look())  # the clear button
        self.match_box.activated.connect(self._on_match_chosen)
        self.in_selection.clicked.connect(self.look)
        self.previous.clicked.connect(lambda: self.step(-1))
        self.next.clicked.connect(lambda: self.step(1))
        self.close_button.clicked.connect(self.close_find)

    def open_for(self, viewer, word: str = "") -> None:
        """Search a reader's book: for the word given, or the one selected; or,
        when a longer passage is selected, in that passage."""
        if self.viewer is not None and self.viewer is not viewer:
            self._let_go()
        if self.viewer is None:
            self.viewer = viewer
            viewer.finder.updated.connect(self._show_count)
            viewer.finder.ended.connect(self._on_ended)
        selected = viewer.selected_text().split()
        self._scope = None
        if len(selected) > 1:
            self._scope = viewer.selected_bands()
            word = ""
        elif selected and not word:
            word = viewer.selected_word()
        self.in_selection.setVisible(self._scope is not None)
        self.in_selection.setChecked(self._scope is not None)
        viewer.finder.begin()
        if word:
            self.box.setText(word)
        self.box.setFocus()
        self.box.selectAll()
        self.look()

    def look(self) -> None:
        self._typing.stop()
        if self.viewer is not None:
            self.viewer.finder.find(
                Query(self.box.text(), Match(self.match_box.currentData())),
                self._scope if self.in_selection.isChecked() else None)

    def step(self, by: int) -> None:
        if self.viewer is None:
            return
        if self._typing.isActive():
            self.look()  # Enter straight after typing shows the first match
        else:
            self.viewer.finder.step(by)

    def close_find(self) -> None:
        if self.viewer is not None:
            viewer = self.viewer
            viewer.clear_matches()  # which ends the search
            viewer.setFocus()

    def _on_match_chosen(self) -> None:
        config.settings().setValue("find/match", self.match_box.currentData())
        self.look()

    def _let_go(self) -> None:
        viewer, self.viewer = self.viewer, None
        viewer.finder.updated.disconnect(self._show_count)
        viewer.finder.ended.disconnect(self._on_ended)
        viewer.clear_matches()

    def _on_ended(self) -> None:
        self._typing.stop()
        self._let_go()
        self.closed.emit()

    def _show_count(self) -> None:
        finder = self.viewer.finder
        total, unread = finder.total, finder.unread
        self.previous.setEnabled(total > 0)
        self.next.setEnabled(total > 0)
        if finder.query is None or not finder.query.words:
            text = ""
        elif total:
            text = f"{finder.number} of {total}" + ("…" if finder.looking else "")
        else:
            text = "Looking…" if finder.looking else "Not found"
        if unread:
            text += f"  ·  reading {unread} more page{'' if unread == 1 else 's'}"
        self.count.setText(text)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.box and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                back = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                self.step(-1 if back else 1)
                return True
            if event.key() == Qt.Key.Key_Escape:
                self.close_find()
                return True
        return super().eventFilter(watched, event)
