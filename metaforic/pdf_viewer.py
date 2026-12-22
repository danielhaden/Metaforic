"""The PDF reading pane."""

from bisect import bisect_right
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
)
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import QMenu

from metaforic import config
from metaforic.dictionary import Dictionary, clean_word
from metaforic.finder import Finder
from metaforic.glossary import Term
from metaforic.highlights import COLORS, DEFAULT_COLOR, Highlight, Highlights, line_bands
from metaforic.lookup_card import LookupCard
from metaforic.ocr import Word
from metaforic.search_text import PageText, Query, from_embedded, from_words
from metaforic.text_layer import TextLayer, join_words

ZOOM_STEP = 1.2
ZOOM_MIN = 0.1
ZOOM_MAX = 8.0
DRAG_START = 4  # pixels the pointer moves before a press becomes a selection
HOVER_DELAY_MS = 450  # resting on a word this long looks it up
GLOSSARY_PHRASE_WORDS = 8  # longer selections aren't offered as glossary terms
FOUND, FOUND_CURRENT = QColor(255, 236, 130), QColor(255, 178, 66)  # search matches
FLASH_MS = 1500  # how long a passage just followed to stays tinted
MARK_SIZE = QSize(20, 16)  # a link's badge at the page's right edge

# A point the pointer touched: (page, x, y in page points). Selections keep
# points rather than words, so a press on a page whose text isn't read yet
# still selects once it is.
Spot = tuple[int, float, float]


class PdfViewer(QPdfView):
    """A continuous-scroll PDF view that owns its document."""

    page_changed = Signal(int)  # zero-based page index
    zoom_changed = Signal(float)
    selection_changed = Signal(bool)  # whether anything is selected
    glossary_requested = Signal(object)  # Term
    mark_clicked = Signal(object)  # the payload of a link mark
    link_requested = Signal()  # L, with text selected
    find_requested = Signal(str)  # Search in Text, on this word or none
    conjugation_requested = Signal(str)  # a word, as it's written
    moved = Signal()  # the reader scrolled or zoomed
    highlights_changed = Signal()  # one was added, removed, or recolored here
    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.document = QPdfDocument(self)
        self.setDocument(self.document)
        self.setPageMode(QPdfView.PageMode.MultiPage)
        self.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.setPageSpacing(12)
        self.path: Path | None = None
        # The point in the book at the top of the view, and how far across it
        # is scrolled (0 to 1). Kept through changes of layout, when the
        # scroll bars' pixel values come to mean somewhere else.
        self._place = 0.0
        self._across = 0.0
        self.settling = False  # scrolling only to keep the place
        self.verticalScrollBar().valueChanged.connect(self._on_moved)
        self.horizontalScrollBar().valueChanged.connect(self._on_moved)
        self._rects_key = None
        self._rects: list[QRect] = []
        # Link badges: (position in the book, payload), drawn at the page edge.
        self.link_marks: list[tuple[float, object]] = []
        # Linked passages: (bands by page, payload), underlined; the one a
        # link is being made from; and the one just followed to, tinted.
        self.link_passages: list[tuple[dict, object]] = []
        self.pending_passage: dict | None = None
        self._flashing: dict | None = None
        self._flash_timer = QTimer(self, singleShot=True, interval=FLASH_MS)
        self._flash_timer.timeout.connect(lambda: self.flash(None))
        # Callables (menu, viewport position) that add to the right-click menu.
        self.menu_extensions: list = []

        self.text_layer = TextLayer(self)
        self.text_layer.page_ready.connect(self._on_page_read)
        self.text_layer.status.connect(self.status)
        self._anchor: Spot | None = None
        self._focus: Spot | None = None
        self._press: QPointF | None = None
        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)

        # What Search or the find bar was looking for, marked on every page;
        # and the match gone to: (page, which of the page's matches).
        self._query: Query | None = None
        self._match: tuple[int, int] | None = None
        self._match_unseen = False  # it can only be placed once its page is read
        self._matches: dict[int, list[list[QRectF]]] = {}
        self._embedded: dict[int, PageText] = {}
        self.finder = Finder(self)

        # Looking up the word under a resting pointer.
        self.dictionary: Dictionary | None = None
        self.card = LookupCard(self.viewport())
        self.speaker = None  # says words aloud, when speech is set up
        self.card.speak_requested.connect(self.say)
        self._hovered: tuple[int, int] | None = None  # (page, word index)
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(HOVER_DELAY_MS)
        self._hover_timer.timeout.connect(self._look_up_hovered)
        self.viewport().setMouseTracking(True)
        self.verticalScrollBar().valueChanged.connect(self._end_hover)
        self.horizontalScrollBar().valueChanged.connect(self._end_hover)

        self.copy_action = QAction("Copy", self)
        self.copy_action.setShortcut(QKeySequence.StandardKey.Copy)
        # Only while the pages have focus; a note card copies its own text.
        self.copy_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.copy_action.setEnabled(False)
        self.copy_action.triggered.connect(self.copy)
        self.addAction(self.copy_action)

        self.highlights = Highlights()
        self.highlight_action = QAction("Highlight", self)
        self.highlight_action.setShortcut("H")
        # As with Copy, so H types as usual outside the pages.
        self.highlight_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.highlight_action.setEnabled(False)
        self.highlight_action.triggered.connect(lambda: self.highlight_selection())
        self.addAction(self.highlight_action)

        self.link_action = QAction("Link Selection", self)
        self.link_action.setShortcut("L")
        self.link_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.link_action.setEnabled(False)
        self.link_action.triggered.connect(self.link_requested)
        self.addAction(self.link_action)

        self.pageNavigator().currentPageChanged.connect(self.page_changed)
        self.zoomFactorChanged.connect(self._emit_zoom)
        self.zoomModeChanged.connect(self._emit_zoom)

    def load(self, path: Path, text_cache: Path, pages: Path | None = None) -> str | None:
        """Open `path`, returning an error message, or None on success.

        `pages` is the PDF to show for a book that isn't one itself.
        """
        pages = pages or path
        self.clear_selection()
        self.clear_matches()
        self.finder.forget_book()
        self._embedded = {}
        self._end_hover()
        with self._settle():
            self._place = self._across = 0.0
            error = self.document.load(str(pages))
        if error != QPdfDocument.Error.None_:
            self.path = None
            self.text_layer.close()
            return _ERRORS.get(error, "The file could not be opened.")
        self.path = path
        self.text_layer.open(pages, text_cache)
        return None

    @property
    def page_count(self) -> int:
        return self.document.pageCount()

    @property
    def current_page(self) -> int:
        return self.pageNavigator().currentPage()

    def title(self) -> str:
        meta = self.document.metaData(QPdfDocument.MetaDataField.Title)
        if meta:
            return str(meta)
        return self.path.stem if self.path else ""

    # Scroll position

    def page_rects(self) -> list[QRect]:
        """Each page's rectangle in document coordinates (before scrolling).

        QPdfView doesn't expose its layout, so this repeats its arithmetic with
        the same Qt types, so the rounding matches: sizes at screen resolution
        are rounded to whole pixels, then scaled for the zoom mode, and each
        page is centred in the wider of the document and the viewport.
        """
        margins = self.documentMargins()
        res = self.logicalDpiX() / 72
        mode = self.zoomMode()
        viewport = self.viewport().size()
        spacing = self.pageSpacing()
        # Notes ask for this on every scroll step; it only changes with layout.
        key = (self.path, self.page_count, res, mode, self.zoomFactor(), viewport,
               margins, spacing)
        if key == self._rects_key:
            return self._rects

        sizes = []
        for page in range(self.page_count):
            points = self.document.pagePointSize(page)
            if mode == QPdfView.ZoomMode.Custom:
                size = (points * res * self.zoomFactor()).toSize()
            else:
                size = (points * res).toSize()
                if mode == QPdfView.ZoomMode.FitToWidth:
                    width = viewport.width() - margins.left() - margins.right()
                    size = size * (width / size.width())
                else:
                    room = viewport - QSize(margins.left() + margins.right(), spacing)
                    size = size.scaled(room, Qt.AspectRatioMode.KeepAspectRatio)
            sizes.append(size)

        widest = max((size.width() for size in sizes), default=0)
        doc_width = max(widest + margins.left() + margins.right(), viewport.width())
        rects = []
        y = margins.top()
        for size in sizes:
            rects.append(QRect((doc_width - size.width()) // 2, y, size.width(), size.height()))
            y += size.height() + spacing
        self._rects_key, self._rects = key, rects
        return rects

    def page_tops(self) -> list[int]:
        """Where each page starts in scroll coordinates, plus where a page after
        the last would start."""
        rects = self.page_rects()
        if not rects:
            return []
        return [rect.top() for rect in rects] + [rects[-1].bottom() + 1 + self.pageSpacing()]

    def scroll_offset(self) -> QPoint:
        return QPoint(self.horizontalScrollBar().value(), self.verticalScrollBar().value())

    def y_for(self, position: float) -> float:
        """Scroll coordinate of a point in the book.

        A point is pages from the top: 20.45 is 45% of the way down page 21.
        """
        tops = self.page_tops()
        if len(tops) < 2:
            return 0.0
        page = min(max(int(position), 0), len(tops) - 2)
        fraction = min(max(position - page, 0.0), 1.0)
        height = tops[page + 1] - tops[page] - self.pageSpacing()
        return tops[page] + fraction * height

    def position_at(self, y: float) -> float:
        """The point in the book at scroll coordinate `y`."""
        tops = self.page_tops()
        if len(tops) < 2:
            return 0.0
        page = min(max(bisect_right(tops, y) - 1, 0), len(tops) - 2)
        height = tops[page + 1] - tops[page] - self.pageSpacing()
        # The spacing below a page counts as that page's bottom edge.
        fraction = (y - tops[page]) / height
        return page + min(max(fraction, 0.0), 0.999)

    def position(self) -> float:
        return self.position_at(self.verticalScrollBar().value())

    def set_position(self, position: float) -> None:
        self.verticalScrollBar().setValue(round(self.y_for(position)))

    @contextmanager
    def _settle(self):
        """Keep the place through a change of layout."""
        if self.settling:
            yield
            return
        self.settling = True
        try:
            yield
            if self.page_count:
                self.set_position(self._place)
                across = self.horizontalScrollBar()
                across.setValue(round(self._across * across.maximum()))
        finally:
            self.settling = False

    def _on_moved(self) -> None:
        if self.settling or not self.page_count:
            return
        self._place = self.position()
        across = self.horizontalScrollBar()
        self._across = across.value() / across.maximum() if across.maximum() else 0.0
        self.moved.emit()

    def view(self) -> dict:
        """The place in the book and the zoom, for coming back to."""
        return {"position": round(self._place, 5), "across": round(self._across, 4),
                "mode": self.zoomMode().name, "zoom": self.zoomFactor()}

    def show_view(self, view: dict) -> None:
        """Go back to a view(); anything missing from it stays as it is."""
        with self._settle():
            mode = view.get("mode")
            if mode in QPdfView.ZoomMode.__members__:
                self.setZoomMode(QPdfView.ZoomMode[mode])
                self.setZoomFactor(max(ZOOM_MIN, min(view.get("zoom", 1.0), ZOOM_MAX)))
            self._place = min(max(view.get("position", 0.0), 0.0), float(self.page_count))
            self._across = view.get("across", 0.0)

    # Text selection

    def spot_at(self, pos: QPointF) -> Spot | None:
        """The page and page-point under a viewport position.

        The gap below a page belongs to that page, so dragging between pages
        keeps selecting.
        """
        rects = self.page_rects()
        if not rects:
            return None
        doc = pos + QPointF(self.scroll_offset())
        tops = [rect.top() for rect in rects]
        page = min(max(bisect_right(tops, doc.y()) - 1, 0), len(rects) - 1)
        rect = rects[page]
        points = self.document.pagePointSize(page)
        x = (doc.x() - rect.left()) / rect.width() * points.width()
        y = (doc.y() - rect.top()) / rect.height() * points.height()
        return (page, x, y)

    def selection(self) -> list[tuple[int, list[Word], list[Word]]]:
        """(page, page's words, selected words) for each page with a selection."""
        if self._anchor is None or self._focus is None:
            return []
        ends = []
        for page, x, y in (self._anchor, self._focus):
            words = self.text_layer.words(page)
            ends.append((page, _word_index(words, x, y) if words else None))
        (first, start), (last, end) = sorted(ends, key=lambda e: (e[0], e[1] or 0))
        runs = []
        for page in range(first, last + 1):
            words = self.text_layer.words(page)
            if not words:
                continue
            lo = start if page == first and start is not None else 0
            hi = end if page == last and end is not None else len(words) - 1
            if lo <= hi:
                runs.append((page, words, words[lo:hi + 1]))
        return runs

    def selected_text(self) -> str:
        return join_words([(words, selected) for _, words, selected in self.selection()])

    def copy(self) -> None:
        text = self.selected_text()
        if text:
            QGuiApplication.clipboard().setText(text)
            self.status.emit(f"Copied {len(text.split())} words")

    def clear_selection(self) -> None:
        if self._anchor is not None:
            self._anchor = self._focus = None
            self._selection_updated()

    def _selection_updated(self) -> None:
        has = bool(self.selection())
        self.copy_action.setEnabled(has)
        self.highlight_action.setEnabled(has)
        self.link_action.setEnabled(has)
        self.selection_changed.emit(has)
        self.viewport().update()

    def _need_text(self, spot: Spot) -> None:
        page = spot[0]
        if self.text_layer.words(page) is None:
            self.text_layer.request(page)
            self.status.emit(f"Reading the text on page {page + 1}…")

    def _on_page_read(self, page: int) -> None:
        self.status.emit("")
        if self._query is not None and not self._matches.get(page):
            self._matches.pop(page, None)
            if self._match_unseen and self._match[0] == page:
                self._go_to_match()
            self.finder.page_read(page)
            self.viewport().update()
        if self._anchor is not None:
            self._selection_updated()

    # Word lookup

    def word_at(self, pos: QPointF) -> tuple[int, int] | None:
        """(page, word index) of the word right under a viewport position."""
        spot = self.spot_at(pos)
        if spot is None:
            return None
        page, x, y = spot
        for index, word in enumerate(self.text_layer.words(page) or []):
            x0, top, x1, bottom = word.rect
            if x0 - 1 <= x <= x1 + 1 and top <= y <= bottom:
                return (page, index)
        return None

    def lookup_word(self, page: int, index: int) -> str:
        """The word to look up, rejoined if hyphenated across a line break."""
        words = self.text_layer.words(page)
        word = words[index]
        text = word.text.rstrip("„“”\"'‚‘’»«).,;:!?")
        after = words[index + 1] if index + 1 < len(words) else None
        before = words[index - 1] if index > 0 else None
        if (text.endswith("-") and after is not None and after.line == word.line + 1
                and after.text[:1].islower()):
            return text[:-1] + after.text
        if (before is not None and before.line == word.line - 1
                and before.text.endswith("-") and word.text[:1].islower()):
            return before.text[:-1] + word.text
        return word.text

    def word_rect_in_viewport(self, page: int, index: int) -> QRect:
        word = self.text_layer.words(page)[index]
        rect = self.page_rects()[page]
        points = self.document.pagePointSize(page)
        sx, sy = rect.width() / points.width(), rect.height() / points.height()
        x0, top, x1, bottom = word.rect
        box = QRectF(rect.left() + x0 * sx, rect.top() + top * sy, (x1 - x0) * sx,
                     (bottom - top) * sy)
        return box.translated(-QPointF(self.scroll_offset())).toAlignedRect()

    def _hover(self, pos: QPointF) -> None:
        target = self.word_at(pos)
        if target == self._hovered:
            return
        self._hovered = target
        self.card.hide()
        if target is None or self.dictionary is None:
            self._hover_timer.stop()
        else:
            self._hover_timer.start()

    def _look_up_hovered(self) -> None:
        if self._hovered is None or self.dictionary is None:
            return
        page, index = self._hovered
        if self.text_layer.words(page) is None:
            return
        text = self.lookup_word(page, index)
        result = self.dictionary.lookup(text)
        self.card.show_for(result, text, self.word_rect_in_viewport(page, index))

    def _end_hover(self, *_) -> None:
        self._hover_timer.stop()
        self._hovered = None
        self.card.hide()

    def leaveEvent(self, event) -> None:
        if not self.card.underMouse():
            self._end_hover()
        super().leaveEvent(event)

    def say(self, text: str) -> None:
        if self.speaker is not None:
            self.speaker.say(text)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            if self.card.isVisible():
                self._end_hover()
                return
            if self._query is not None or self.finder.active:
                self.clear_matches()
                return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        self._end_hover()
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        self.setFocus()
        if (mark := self.mark_at(event.position())) is not None:
            self._press = None
            self.mark_clicked.emit(mark)
            return
        self._press = event.position()
        spot = self.spot_at(event.position())
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier and self._anchor:
            self._focus = spot  # shift-click extends
            self._selection_updated()
        elif spot is not None:
            self._need_text(spot)

    def mouseMoveEvent(self, event) -> None:
        if self._press is None or not event.buttons() & Qt.MouseButton.LeftButton:
            if not event.buttons():
                self._hover(event.position())
            return super().mouseMoveEvent(event)
        pos = event.position()
        if self._anchor is None or self._focus is None:
            if (pos - self._press).manhattanLength() < DRAG_START:
                return
            self._anchor = self.spot_at(self._press)
        # Dragging past the top or bottom edge scrolls the pages along.
        height = self.viewport().height()
        bar = self.verticalScrollBar()
        if pos.y() < 0:
            bar.setValue(bar.value() + round(pos.y()))
        elif pos.y() > height:
            bar.setValue(bar.value() + round(pos.y() - height))
        self._focus = self.spot_at(QPointF(pos.x(), min(max(pos.y(), 0), height)))
        if self._focus is not None:
            self._need_text(self._focus)
        self._selection_updated()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mouseReleaseEvent(event)
        dragged = self._press is not None and (
            (event.position() - self._press).manhattanLength() >= DRAG_START
        )
        if not dragged and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.clear_selection()  # a plain click lets go of the selection
            if not self.finder.active:  # the find bar's stay until it's closed
                self.clear_matches()
        self._press = None

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mouseDoubleClickEvent(event)
        spot = self.spot_at(event.position())
        if spot is not None:
            self._anchor = self._focus = spot  # one word
            self._need_text(spot)
            self._selection_updated()
        self._press = None

    def glossary_term(self, page: int, index: int) -> Term:
        """A glossary entry for a word on the page, in its dictionary form when
        the dictionary knows it. Its notes are the reader's to write."""
        text = self.lookup_word(page, index)
        if self.dictionary is None:
            return Term(clean_word(text), page=page)
        german, _ = self.dictionary.headword(text)
        return Term(german, page=page)

    def contextMenuEvent(self, event) -> None:
        self._end_hover()
        self.context_menu(QPointF(event.pos())).exec(event.globalPos())

    def context_menu(self, pos: QPointF) -> QMenu:
        """The right-click menu for a viewport position."""
        menu = QMenu(self)
        target = self.word_at(pos)
        if target is not None and self.text_layer.words(target[0]):
            term = self.glossary_term(*target)
            menu.addAction(f"Add “{term.german}” to Glossary",
                           lambda: self.glossary_requested.emit(term))
            word = clean_word(self.lookup_word(*target))
            if word:
                menu.addAction(f"Send “{word}” to Conjugator",
                               lambda: self.conjugation_requested.emit(word))
        runs = self.selection()
        phrase = self.selected_text()
        if runs and 1 < len(phrase.split()) <= GLOSSARY_PHRASE_WORDS:
            term = Term(" ".join(phrase.split()), page=runs[0][0])
            menu.addAction(f"Add “{term.german}” to Glossary",
                           lambda: self.glossary_requested.emit(term))
        self._highlight_menu(menu, pos, bool(runs))
        if self.path is not None:
            if menu.actions() and not menu.actions()[-1].isSeparator():
                menu.addSeparator()
            word = clean_word(self.lookup_word(*target)) if target is not None else ""
            menu.addAction("Search in Text…", lambda: self.find_requested.emit(word))
        for extend in self.menu_extensions:
            if menu.actions() and not menu.actions()[-1].isSeparator():
                menu.addSeparator()
            extend(menu, pos)
        if menu.actions() and not menu.actions()[-1].isSeparator():
            menu.addSeparator()
        menu.addAction(self.copy_action)
        return menu

    def selected_passage(self) -> tuple[str, float, tuple] | None:
        """The selection as a link's end: (text, where it starts, its bands)."""
        runs = self.selection()
        if not runs:
            return None
        bands = tuple((page, tuple(round(v, 2) for v in band))
                      for page, _, words in runs for band in line_bands(words))
        page, (_, top, _, _) = bands[0]
        start = page + top / self.document.pagePointSize(page).height()
        return " ".join(self.selected_text().split()), round(start, 4), bands

    def selected_bands(self) -> dict[int, tuple]:
        """The selection's lines on each page, in page points."""
        return {page: tuple(line_bands(words)) for page, _, words in self.selection()}

    def selected_word(self) -> str:
        """The selected word, whole if it's split at a line's end; "" unless
        one word is selected."""
        runs = self.selection()
        if len(runs) != 1 or len(runs[0][2]) != 1:
            return ""
        page, words, (word,) = runs[0]
        return clean_word(self.lookup_word(page, words.index(word)))

    # Highlights

    def set_highlights(self, highlights: Highlights) -> None:
        self.highlights = highlights
        self.viewport().update()

    def highlight_selection(self, color: str | None = None) -> Highlight | None:
        """Mark the selected text, in the color last used unless one's given."""
        runs = self.selection()
        if not runs:
            return None
        color = color or config.highlight_color()
        if color not in COLORS:
            color = DEFAULT_COLOR
        config.remember_highlight_color(color)
        highlight = Highlight(color, self.selected_text(),
                              {page: line_bands(words) for page, _, words in runs})
        self.highlights.add(highlight)
        self.clear_selection()  # its tint would hide the color
        self._highlights_updated()
        return highlight

    def highlight_at(self, pos: QPointF) -> Highlight | None:
        spot = self.spot_at(pos)
        return self.highlights.at(*spot) if spot is not None else None

    def _highlights_updated(self) -> None:
        self.viewport().update()
        self.highlights_changed.emit()

    def _highlight_menu(self, menu: QMenu, pos: QPointF, selected: bool) -> None:
        here = self.highlight_at(pos)
        if not selected and here is None:
            return
        if menu.actions():
            menu.addSeparator()
        if selected:
            add_colors(menu.addMenu("Highlight"), self.highlight_selection)
        if here is not None:
            def recolor(color: str) -> None:
                self.highlights.recolor(here, color)
                self._highlights_updated()

            def remove() -> None:
                self.highlights.remove(here)
                self._highlights_updated()

            add_colors(menu.addMenu("Highlight Color"), recolor, here.color)
            menu.addAction("Remove Highlight", remove)

    def _paint_highlights(self, painter: QPainter) -> None:
        if not self.highlights.items:
            return
        offset = QPointF(self.scroll_offset())
        visible = QRectF(self.viewport().rect())
        rects = self.page_rects()
        # One shape per color, so overlaps in a color don't darken.
        inks: dict[str, QPainterPath] = {}
        for highlight in self.highlights.items:
            for page, bands in highlight.bands.items():
                if page >= len(rects):
                    continue
                rect = QRectF(rects[page]).translated(-offset)
                if not rect.intersects(visible):
                    continue
                points = self.document.pagePointSize(page)
                sx, sy = rect.width() / points.width(), rect.height() / points.height()
                path = inks.setdefault(highlight.color, QPainterPath())
                path.setFillRule(Qt.FillRule.WindingFill)
                for x0, top, x1, bottom in bands:
                    path.addRect(QRectF(rect.left() + x0 * sx, rect.top() + top * sy,
                                        (x1 - x0) * sx, (bottom - top) * sy))
        painter.save()
        # Multiplied, like ink: the paper takes the color and the print stays black.
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        for color, path in inks.items():
            painter.fillPath(path, QColor(COLORS.get(color, COLORS[DEFAULT_COLOR])))
        painter.restore()

    # Search matches

    def show_match(self, query: Query, page: int, place: int) -> None:
        """Go to the match Search listed, and mark it and the others."""
        self.finder.end()
        self._query, self._match = query, (page, place)
        self._matches = {}
        self._go_to_match()
        self.viewport().update()

    def mark_matches(self, query: Query | None) -> None:
        """Mark a word everywhere, without going anywhere yet."""
        self._query, self._match = query, None
        self._match_unseen = False
        self._matches = {}
        self.viewport().update()

    @property
    def current_match(self) -> tuple[int, int] | None:
        return self._match

    def match_position(self, page: int, place: int) -> float:
        """Where in the book a match is."""
        top = self.matches_on(page)[place][0].top()
        return page + top / self.document.pagePointSize(page).height()

    def go_to_match(self, page: int, place: int) -> None:
        """Make a match the current one, scrolling only if it's out of sight."""
        self._match = (page, place)
        box = self.matches_on(page)[place][0]
        height = self.document.pagePointSize(page).height()
        offset = self.verticalScrollBar().value()
        top, bottom = (self.y_for(page + y / height) - offset for y in (box.top(), box.bottom()))
        if top < 0 or bottom > self.viewport().height():
            self._go_to_match()
        self.viewport().update()

    def clear_matches(self) -> None:
        self.finder.end()
        if self._query is not None:
            self._query = self._match = None
            self._match_unseen = False
            self._matches = {}
            self.viewport().update()

    def _go_to_match(self) -> None:
        page, place = self._match
        boxes = self.matches_on(page)
        self._match_unseen = not boxes
        if not boxes:
            self.set_position(page)
            self.text_layer.request(page)  # it may be found in the recognised text
            return
        box = boxes[min(place, len(boxes) - 1)][0]
        middle = page + box.center().y() / self.document.pagePointSize(page).height()
        self.verticalScrollBar().setValue(
            round(self.y_for(middle) - self.viewport().height() / 3))

    @property
    def carries_text(self) -> bool:
        """Whether the pages are the book's own PDF, whose text may be read;
        a Markdown book's words are known from laying it out."""
        return self.text_layer.path == self.path

    def embedded_text(self, page: int) -> PageText:
        if page not in self._embedded:
            self._embedded[page] = from_embedded(self.document.getAllText(page).text())
        return self._embedded[page]

    def matches_on(self, page: int) -> list[list[QRectF]]:
        """Each match's boxes on a page, in page points: one for each line."""
        if page not in self._matches:
            words = self.text_layer.words(page) or []
            # A passage was selected by its recognised words, so it's searched
            # by them too.
            scope = self.finder.scope
            by_words = words and (scope is not None or self.finder.recognised_only)
            found = self._embedded_matches(page) if self.carries_text and not by_words else []
            if not found and words:
                text = from_words(words)
                for start, end in self._query.spans(text.text):
                    rects = [QRectF(QPointF(*w.rect[:2]), QPointF(*w.rect[2:]))
                             for w in words[text.origin(start):text.origin(end - 1) + 1]]
                    found.append(_by_line(rects))
            if scope is not None:
                bands = [QRectF(QPointF(*b[:2]), QPointF(*b[2:])) for b in scope.get(page, ())]
                found = [boxes for boxes in found
                         if all(any(band.contains(box.center()) for band in bands)
                                for box in boxes)]
            self._matches[page] = found
        return self._matches[page]

    def _embedded_matches(self, page: int) -> list[list[QRectF]]:
        """Matches in the text a PDF carries, as the index read it."""
        text = self.embedded_text(page)
        found = []
        for start, end in self._query.spans(text.text):
            first, last = (text.origins[at] + offset - text.starts[at] for at, offset in
                           ((text.origin(n), n) for n in (start, end - 1)))
            bounds = self.document.getSelectionAtIndex(page, first, last - first + 1).bounds()
            if rects := [polygon.boundingRect() for polygon in bounds]:
                found.append(_by_line(rects))
        return found

    def _paint_matches(self, painter: QPainter) -> None:
        if self._query is None:
            return
        offset = QPointF(self.scroll_offset())
        visible = QRectF(self.viewport().rect())
        painter.save()
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        for page, page_rect in enumerate(self.page_rects()):
            rect = QRectF(page_rect).translated(-offset)
            if not rect.intersects(visible):
                continue
            points = self.document.pagePointSize(page)
            sx, sy = rect.width() / points.width(), rect.height() / points.height()
            boxes = self.matches_on(page)
            for place, lines in enumerate(boxes):
                current = (page, place) == self._match or (
                    self._match is not None and page == self._match[0] and place == len(boxes) - 1 < self._match[1])
                for box in lines:
                    painter.fillRect(
                        QRectF(rect.left() + box.left() * sx, rect.top() + box.top() * sy,
                               box.width() * sx, box.height() * sy).adjusted(-2, -2, 2, 2),
                        FOUND_CURRENT if current else FOUND)
        painter.restore()

    # Link marks

    def mark_rect(self, position: float) -> QRectF:
        """Where a link's badge is drawn, in viewport coordinates: at the
        right edge of its page, centred on its point."""
        rects = self.page_rects()
        if not rects:
            return QRectF()
        page = rects[min(max(int(position), 0), len(rects) - 1)]
        offset = self.scroll_offset()
        x = page.right() - offset.x() - MARK_SIZE.width() - 4
        y = self.y_for(position) - offset.y() - MARK_SIZE.height() / 2
        return QRectF(QPointF(x, y), QSize(MARK_SIZE))

    def mark_at(self, pos: QPointF):
        """The payload of the link mark under a viewport position, if any."""
        for position, payload in self.link_marks:
            if self.mark_rect(position).adjusted(-2, -2, 2, 2).contains(pos):
                return payload
        return None

    def set_link_marks(self, marks: list[tuple[float, object]],
                       passages: list[tuple[dict, object]] | None = None) -> None:
        self.link_marks = marks
        self.link_passages = passages or []
        self.viewport().update()

    def passage_at(self, pos: QPointF):
        """The payload of the linked passage under a viewport position, if any."""
        spot = self.spot_at(pos)
        if spot is None:
            return None
        page, x, y = spot
        return next((payload for pages, payload in self.link_passages
                     if any(b[0] <= x <= b[2] and b[1] <= y <= b[3]
                            for b in pages.get(page, []))), None)

    def set_pending_passage(self, pages: dict | None) -> None:
        self.pending_passage = pages
        self.viewport().update()

    def flash(self, pages: dict | None) -> None:
        """Tint a passage for a moment, to show where a link led."""
        self._flashing = pages
        if pages:
            self._flash_timer.start()
        self.viewport().update()

    def _paint_passages(self, painter: QPainter) -> None:
        if not (self.link_passages or self.pending_passage or self._flashing):
            return
        offset = QPointF(self.scroll_offset())
        visible = QRectF(self.viewport().rect())
        rects = self.page_rects()
        ink = self.palette().color(QPalette.ColorRole.Highlight)
        tint = QColor(ink)
        tint.setAlpha(70)
        dashed = QPen(ink, 1.5, Qt.PenStyle.DashLine)

        def boxes(pages: dict):
            for page, bands in pages.items():
                if page >= len(rects):
                    continue
                rect = QRectF(rects[page]).translated(-offset)
                if not rect.intersects(visible):
                    continue
                points = self.document.pagePointSize(page)
                sx, sy = rect.width() / points.width(), rect.height() / points.height()
                for x0, top, x1, bottom in bands:
                    yield QRectF(rect.left() + x0 * sx, rect.top() + top * sy,
                                 (x1 - x0) * sx, (bottom - top) * sy)

        painter.save()
        for pages, _ in self.link_passages:
            for box in boxes(pages):  # underlined, so a highlight can show too
                painter.fillRect(QRectF(box.left(), box.bottom(), box.width(), 1.5), ink)
        if self._flashing:
            for box in boxes(self._flashing):
                painter.fillRect(box, tint)
        if self.pending_passage:
            painter.setPen(dashed)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for box in boxes(self.pending_passage):
                painter.drawRect(box.adjusted(-1, -1, 1, 1))
        painter.restore()

    def _paint_marks(self, painter: QPainter) -> None:
        if not self.link_marks:
            return
        palette = self.palette()
        fill = palette.color(QPalette.ColorRole.Highlight)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        visible = QRectF(self.viewport().rect())
        for position, _ in self.link_marks:
            rect = self.mark_rect(position)
            if not rect.intersects(visible):
                continue
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, 4, 4)
            painter.setPen(palette.color(QPalette.ColorRole.HighlightedText))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "⇄")

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        self._paint_highlights(painter)
        self._paint_matches(painter)
        self._paint_selection(painter)
        self._paint_passages(painter)
        self._paint_marks(painter)
        painter.end()

    def _paint_selection(self, painter: QPainter) -> None:
        runs = self.selection()
        if not runs:
            return
        tint = self.palette().color(QPalette.ColorRole.Highlight)
        tint.setAlpha(90)
        offset = QPointF(self.scroll_offset())
        rects = self.page_rects()
        for page, _, selected in runs:
            rect = rects[page]
            points = self.document.pagePointSize(page)
            sx, sy = rect.width() / points.width(), rect.height() / points.height()
            for x0, top, x1, bottom in line_bands(selected):
                band = QRectF(rect.left() + x0 * sx, rect.top() + top * sy,
                              (x1 - x0) * sx, (bottom - top) * sy)
                painter.fillRect(band.translated(-offset), tint)

    # Navigation

    def go_to(self, page: int) -> None:
        if not self.page_count:
            return
        page = max(0, min(page, self.page_count - 1))
        nav = self.pageNavigator()
        nav.jump(page, QPointF(), nav.currentZoom())

    def next_page(self) -> None:
        self.go_to(self.current_page + 1)

    def previous_page(self) -> None:
        self.go_to(self.current_page - 1)

    # Zoom

    def effective_zoom(self) -> float:
        """The zoom actually on screen; zoomFactor() stays put in the fit modes."""
        mode = self.zoomMode()
        if mode == QPdfView.ZoomMode.Custom or not self.page_count:
            return self.zoomFactor()
        # QPdfView sizes a page at zoom 1.0 as its point size at the screen's DPI.
        page = self.document.pagePointSize(self.current_page) * (self.logicalDpiX() / 72)
        margins = self.documentMargins()
        width = self.viewport().width() - margins.left() - margins.right()
        factor = width / page.width()
        if mode == QPdfView.ZoomMode.FitInView:
            height = self.viewport().height() - margins.top() - margins.bottom()
            factor = min(factor, height / page.height())
        return factor

    def zoom_in(self) -> None:
        self._set_custom_zoom(self.effective_zoom() * ZOOM_STEP)

    def zoom_out(self) -> None:
        self._set_custom_zoom(self.effective_zoom() / ZOOM_STEP)

    def actual_size(self) -> None:
        self._set_custom_zoom(1.0)

    def fit_width(self) -> None:
        self._set_zoom(QPdfView.ZoomMode.FitToWidth)

    def fit_page(self) -> None:
        self._set_zoom(QPdfView.ZoomMode.FitInView)

    def resizeEvent(self, event) -> None:
        with self._settle():
            super().resizeEvent(event)
        if self.zoomMode() != QPdfView.ZoomMode.Custom:
            self._emit_zoom()

    def _emit_zoom(self, *_) -> None:
        self.zoom_changed.emit(self.effective_zoom())

    def _set_custom_zoom(self, factor: float) -> None:
        self._set_zoom(QPdfView.ZoomMode.Custom, max(ZOOM_MIN, min(factor, ZOOM_MAX)))

    def _set_zoom(self, mode: QPdfView.ZoomMode, factor: float | None = None) -> None:
        with self._settle():
            self.setZoomMode(mode)
            if factor is not None:
                self.setZoomFactor(factor)
        self.moved.emit()


def color_icon(color: str) -> QIcon:
    """A swatch of a highlighter color."""
    pixmap = QPixmap(28, 28)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QColor(0, 0, 0, 70))
    painter.setBrush(QColor(COLORS.get(color, COLORS[DEFAULT_COLOR])))
    painter.drawRoundedRect(QRectF(1, 1, 12, 12), 3, 3)
    painter.end()
    return QIcon(pixmap)


def add_colors(menu: QMenu, choose, current: str | None = None) -> None:
    """Fill a menu with the highlighter colors; choose is called with one."""
    for color in COLORS:
        act = menu.addAction(color_icon(color), color, lambda color=color: choose(color))
        act.setIconVisibleInMenu(True)
        if current is not None:
            act.setCheckable(True)
            act.setChecked(color == current)


_ERRORS = {
    QPdfDocument.Error.FileNotFound: "The file was not found.",
    QPdfDocument.Error.InvalidFileFormat: "The file is not a valid PDF.",
    QPdfDocument.Error.IncorrectPassword: "The PDF is password-protected.",
    QPdfDocument.Error.UnsupportedSecurityScheme: "The PDF uses unsupported encryption.",
}


def _by_line(rects: list[QRectF]) -> list[QRectF]:
    """Pieces of text, such as letters, joined into a box for each line."""
    lines: list[QRectF] = []
    for rect in rects:
        if lines and lines[-1].top() < rect.bottom() and rect.top() < lines[-1].bottom():
            lines[-1] = lines[-1].united(rect)
        else:
            lines.append(rect)
    return lines


def _word_index(words: list[Word], x: float, y: float) -> int:
    """The word nearest a page point, for the ends of a selection.

    Above the first line is the first word; below the last, the last word.
    Within a line's height, it's the word under x, or the nearer line end.
    """
    lines: dict[int, list[int]] = {}
    for index, word in enumerate(words):
        lines.setdefault(word.line, []).append(index)
    for indices in lines.values():
        bottom = max(words[i].rect[3] for i in indices)
        if y <= bottom:
            for i in indices:
                if x <= words[i].rect[2]:
                    return i
            return indices[-1]
    return len(words) - 1
