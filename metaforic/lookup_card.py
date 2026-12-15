"""The card that shows a hovered word's dictionary entries over the page."""

import html
import re

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from metaforic.dictionary import Result, clean_word

CARD_WIDTH = 380
MARGIN = 8  # from the viewport's edges, and between the word and the card
ICON_SIZE = 14
ICON_COLOR = QColor(80, 80, 80)  # dark grey

_GRAMMAR = re.compile(r"\{([^}]*)\}")
_FIELD = re.compile(r"\s*\[[^\]]*\]")


def _german(text: str) -> str:
    """A Ding headword for display: fields dropped, grammar marks in italics."""
    text = html.escape(_FIELD.sub("", text))
    return _GRAMMAR.sub(r"<i style='color:gray'>\1</i>", text)


def speaker_icon(size: int = ICON_SIZE, color: QColor = ICON_COLOR) -> QIcon:
    """A plain speaker with one sound wave, drawn rather than an emoji."""
    icon = QIcon()
    for scale in (1, 2):  # sharp on Retina screens too
        pixmap = QPixmap(size * scale, size * scale)
        pixmap.setDevicePixelRatio(scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        u = size / 14  # drawn on a 14-unit grid
        body = QPainterPath()
        body.moveTo(1 * u, 5 * u)
        body.lineTo(4 * u, 5 * u)
        body.lineTo(8 * u, 1.5 * u)
        body.lineTo(8 * u, 12.5 * u)
        body.lineTo(4 * u, 9 * u)
        body.lineTo(1 * u, 9 * u)
        body.closeSubpath()
        painter.fillPath(body, color)
        pen = QPen(color, 1.4 * u)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(QRectF(QPointF(6 * u, 3.5 * u), QPointF(12 * u, 10.5 * u)),
                        -50 * 16, 100 * 16)
        painter.end()
        icon.addPixmap(pixmap)
    return icon


def spoken_forms(result: Result | None, word: str) -> list[str]:
    """What the card can say aloud: the word as written, and its dictionary
    form when that's a different word ("aufzusteigen", "aufsteigen")."""
    written = result.query if result is not None else clean_word(word)
    forms = [written] if written else []
    if result is not None and result.how == "form" and result.found != written.casefold():
        forms.append(result.found)
    return forms


def card_html(result: Result | None, word: str) -> str:
    if result is None:
        return f"<b>{html.escape(word)}</b><br><i>Not in the dictionary.</i>"
    title = f"<b>{html.escape(result.query)}</b>"
    if result.how == "form":
        title += f" &rarr; {html.escape(result.found)}"
    elif result.how == "compound":
        title += f" &rarr; …{html.escape(result.found)} <i>(part of a compound)</i>"
    parts = [f"<p style='margin:0 0 6px 0'>{title}</p>"]
    for entry in result.entries:
        fields = ""
        if entry.fields:
            fields = (" <span style='font-size:small;color:gray'>"
                      + html.escape(", ".join(entry.fields)) + "</span>")
        english = html.escape(_FIELD.sub("", entry.english))
        parts.append(f"<p style='margin:0 0 4px 0'>{_german(entry.german)}{fields}"
                     f"<br>&nbsp;&nbsp;{english}</p>")
    return "".join(parts)


class LookupCard(QFrame):
    speak_requested = Signal(str)
    shown = Signal(bool)  # appeared or went away

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("LookupCard")
        self.setStyleSheet(
            "#LookupCard { background: palette(base); border: 1px solid palette(mid);"
            " border-radius: 6px; }"
        )
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.speech = QHBoxLayout()
        self.speech.setContentsMargins(0, 2, 0, 0)
        self.speech.setSpacing(4)
        self.forms: list[str] = []
        self.can_speak = False
        self.speak_tooltip = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.addWidget(self.label)
        layout.addLayout(self.speech)
        self.hide()

    def show_for(self, result: Result | None, word: str, word_rect: QRect) -> None:
        """Show beneath the word, or above it when there's no room below."""
        area = self.parentWidget().rect()
        self.label.setText(card_html(result, word))
        self._set_speech(spoken_forms(result, word) if self.can_speak else [])
        self.setFixedWidth(min(CARD_WIDTH, area.width() - 2 * MARGIN))
        self.adjustSize()
        x = min(max(word_rect.left(), MARGIN), area.width() - self.width() - MARGIN)
        y = word_rect.bottom() + MARGIN
        if y + self.height() > area.height() - MARGIN:
            y = max(word_rect.top() - MARGIN - self.height(), MARGIN)
        self.move(x, y)
        self.show()
        self.raise_()

    def _set_speech(self, forms: list[str]) -> None:
        self.forms = forms
        while (item := self.speech.takeAt(0)) is not None:
            if item.widget() is not None:
                item.widget().deleteLater()
        for form in forms:
            button = QPushButton(speaker_icon(), form)
            button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
            button.setFlat(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(self.speak_tooltip)
            button.clicked.connect(lambda _=False, text=form: self.speak_requested.emit(text))
            self.speech.addWidget(button)
        self.speech.addStretch(1)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.shown.emit(True)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.shown.emit(False)

    def leaveEvent(self, event) -> None:
        self.hide()
