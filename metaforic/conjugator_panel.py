"""The conjugator pane: the verbs sent to it, and a form for each one's table."""

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from metaforic.conjugation import NONFINITE, NONFINITE_LABELS, VOICES, Conjugations, Verb, sections

FONT_SCALE = 0.85  # matches the library and glossary
SAVE_DELAY_MS = 800
VERB_ROLE = Qt.ItemDataRole.UserRole


class ConjugatorPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.conjugations = Conjugations()
        self.verb: Verb | None = None  # the one in the form
        self.fields: dict[tuple[str, str], QLineEdit] = {}
        # Each section's heading and how many forms it has, to keep its
        # "3/6" count current.
        self._pages: dict[str, tuple[QLabel, int]] = {}

        self.title = QLabel("Conjugator")
        self.title.setStyleSheet("font-weight: bold;")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        add = QToolButton()
        add.setText("+")
        add.setToolTip("Add a verb")
        add.setAutoRaise(True)
        add.clicked.connect(self.add_blank)
        remove = QToolButton()
        remove.setText("−")
        remove.setToolTip("Remove the selected verb")
        remove.setAutoRaise(True)
        remove.clicked.connect(self.remove_selected)

        self.verbs = QListWidget()
        self.verbs.setAlternatingRowColors(True)
        self.verbs.setSortingEnabled(True)
        self.verbs.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed)
        font = self.verbs.font()
        font.setPointSizeF(font.pointSizeF() * FONT_SCALE)
        self.verbs.setFont(font)
        self.verbs.currentItemChanged.connect(lambda item, _: self._show(item))
        self.verbs.itemChanged.connect(self._renamed)

        self.verb_label = QLabel()
        self.verb_label.setStyleSheet("font-weight: bold; font-size: 15px;")
        self.verb_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        # One voice at a time; a drop-down fits a narrow sidebar where tabs don't.
        self.voices = QComboBox()
        self.tables = QStackedWidget()
        for voice in VOICES:
            self.voices.addItem(voice)
            self.tables.addWidget(self._build_voice(voice, font))
        self.voices.currentIndexChanged.connect(self.tables.setCurrentIndex)

        form = QWidget()
        form_layout = QVBoxLayout(form)
        form_layout.setContentsMargins(4, 4, 4, 0)
        form_layout.setSpacing(4)
        form_layout.addWidget(self.verb_label)
        form_layout.addWidget(self.voices)
        form_layout.addWidget(self.tables, 1)
        self.form = form

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.verbs)
        self.splitter.addWidget(form)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 4)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.save)

        top = QHBoxLayout()
        top.setContentsMargins(8, 6, 4, 2)
        top.addWidget(self.title, 1)
        top.addWidget(add)
        top.addWidget(remove)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addLayout(top)
        layout.addWidget(self.splitter)
        self._show(None)
        self.setEnabled(False)

    # Building the form

    def _build_voice(self, voice: str, font) -> QScrollArea:
        """One voice's table: every tense, one under another, to scroll through."""
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(2, 2, 2, 8)
        column.setSpacing(2)
        pages = [(NONFINITE, NONFINITE_LABELS)] if voice == VOICES[0] else []
        pages += sections(voice)
        for section, labels in pages:
            heading = QLabel()
            heading.setStyleSheet("font-weight: bold; margin-top: 8px;")
            column.addWidget(heading)
            grid = QFormLayout()
            grid.setContentsMargins(4, 0, 2, 0)
            grid.setVerticalSpacing(2)
            grid.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            for label in labels:
                field = QLineEdit()
                field.setFont(font)
                field.textEdited.connect(
                    lambda text, s=section, l=label: self._edited(s, l, text))
                self.fields[(section, label)] = field
                name = QLabel(label)
                name.setFont(font)
                grid.addRow(name, field)
            column.addLayout(grid)
            self._pages[section] = (heading, len(labels))
        column.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(body)
        return scroll

    def _page_title(self, section: str) -> str:
        _, total = self._pages[section]
        # Within a voice's tab, the voice needn't be repeated.
        title = section.split(" · ", 1)[1] if section != NONFINITE else section
        filled = self.verb.filled(section) if self.verb is not None else 0
        return f"{title}   {filled}/{total}" if filled else title

    def _update_page_title(self, section: str) -> None:
        heading, _ = self._pages[section]
        heading.setText(self._page_title(section))

    # Verbs

    def load(self, path: Path, title: str) -> None:
        """Show the verbs of a project, or of a book outside one."""
        self.save()
        self.title.setText(f"Conjugator — {title}")
        self.title.setToolTip(f"Verbs for {title}\n{path}")
        self.setEnabled(True)
        if path == self.conjugations.path:
            return
        self.conjugations = Conjugations(path)
        self.verbs.blockSignals(True)
        self.verbs.clear()
        for verb in self.conjugations.verbs:
            self._add_item(verb)
        self.verbs.blockSignals(False)
        self.verbs.setCurrentRow(0 if self.verbs.count() else -1)
        self._show(self.verbs.currentItem())

    def add_verb(self, name: str) -> bool:
        """Show a verb's table, adding it if it's new; False if it was there."""
        self.save()
        verb, new = self.conjugations.add(name)
        item = self._add_item(verb) if new else self._item_for(verb)
        self.verbs.setCurrentItem(item)
        self.verbs.scrollToItem(item)
        return new

    def add_blank(self) -> None:
        self.add_verb("")
        self.verbs.editItem(self.verbs.currentItem())

    def remove_selected(self) -> None:
        item = self.verbs.currentItem()
        if item is None:
            return
        self._save_timer.stop()
        self.conjugations.remove(item.data(VERB_ROLE))
        self.verb = None
        self.verbs.takeItem(self.verbs.row(item))
        self._show(self.verbs.currentItem())

    def _add_item(self, verb: Verb) -> QListWidgetItem:
        item = QListWidgetItem(verb.name)
        item.setData(VERB_ROLE, verb)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        self.verbs.addItem(item)
        return item

    def _item_for(self, verb: Verb) -> QListWidgetItem | None:
        for row in range(self.verbs.count()):
            if self.verbs.item(row).data(VERB_ROLE) is verb:
                return self.verbs.item(row)
        return None

    def _renamed(self, item: QListWidgetItem) -> None:
        verb = item.data(VERB_ROLE)
        name = " ".join(item.text().split())
        if verb is None or name == verb.name:
            return
        verb.name = name
        self.conjugations.save()
        if verb is self.verb:
            self.verb_label.setText(name)

    # The form

    def _show(self, item: QListWidgetItem | None) -> None:
        self.save()
        self.verb = item.data(VERB_ROLE) if item is not None else None
        self.form.setEnabled(self.verb is not None)
        self.verb_label.setText(self.verb.name if self.verb else "Send a verb here from the page")
        for (section, label), field in self.fields.items():
            field.setText(self.verb.get(section, label) if self.verb else "")
        for section in self._pages:
            self._update_page_title(section)

    def _edited(self, section: str, label: str, text: str) -> None:
        if self.verb is None:
            return
        self.verb.set(section, label, text)
        self._update_page_title(section)
        self._save_timer.start()

    def save(self) -> None:
        if self._save_timer.isActive():
            self._save_timer.stop()
            self.conjugations.save()

    def keyPressEvent(self, event) -> None:
        if self.verbs.hasFocus() and self.verbs.state() != QAbstractItemView.State.EditingState \
                and (event.matches(QKeySequence.StandardKey.Delete)
                     or event.key() == Qt.Key.Key_Backspace):
            self.remove_selected()
            return
        super().keyPressEvent(event)
