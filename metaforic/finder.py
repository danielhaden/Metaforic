"""Finding every match of a word in the open book, or in a passage of it.

The book is read a few pages at a time between other events, from the page on
screen onwards, so the nearest match shows at once and a long book never
freezes the window. Books whose text has to be recognised are searched as far
as they've been read, and the rest as each page is.
"""

import time

from PySide6.QtCore import QObject, QTimer, Signal

from metaforic.search_text import Query, needs_recognising

SLICE_S = 0.015  # how long to look before letting the window catch up

# Lines of a passage by page: (x0, top, x1, bottom) in page points.
Scope = dict[int, tuple]


class Finder(QObject):
    updated = Signal()  # the count or the current match changed
    ended = Signal()

    def __init__(self, viewer):
        super().__init__(viewer)
        self.viewer = viewer
        self.active = False
        self.query: Query | None = None
        self.scope: Scope | None = None
        self.recognised_only = False  # the text the PDF carries can't be trusted
        self._judged = False  # whether that's been decided for this book
        self._counts: dict[int, int] = {}  # matches on each page looked at
        self._to_do: list[int] = []
        self._from = 0.0  # the place in the book to look onwards from
        self._timer = QTimer(self, interval=0)
        self._timer.timeout.connect(self._look)

    def forget_book(self) -> None:
        self.end()
        self.recognised_only = self._judged = False

    def begin(self) -> None:
        """Start a search from the place on screen."""
        self.active = True
        self._from = self.viewer.position()

    def end(self) -> None:
        if self.active:
            self.active = False
            self._timer.stop()
            self._to_do, self._counts = [], {}
            self.query = self.scope = None
            self.ended.emit()

    def find(self, query: Query, scope: Scope | None = None) -> None:
        """Mark every match, and go to the first from where the search began."""
        if not self.active:
            self.begin()
        self.query, self.scope = query, scope
        self.viewer.mark_matches(query if query.words else None)
        self._start()

    def _start(self) -> None:
        self._counts = {}
        self._to_do = []
        if self.query.words:
            pages = sorted(self.scope) if self.scope else range(self.viewer.page_count)
            here = int(self._from)
            self._to_do = [p for p in pages if p >= here] + [p for p in pages if p < here]
            self._timer.start()
        self.updated.emit()

    def _look(self) -> None:
        until = time.monotonic() + SLICE_S
        while self._to_do and time.monotonic() < until:
            page = self._to_do.pop(0)
            self._counts[page] = len(self.viewer.matches_on(page))
            if self.viewer.current_match is None:
                self._choose_on(page)
        if not self._to_do:
            self._timer.stop()
            self._finished()
        self.updated.emit()

    def _choose_on(self, page: int) -> None:
        """Take a page's first match from where the search began, if any."""
        for place in range(self._counts[page]):
            if self.viewer.match_position(page, place) >= self._from or page < int(self._from):
                self.viewer.go_to_match(page, place)
                return

    def _finished(self) -> None:
        if self.scope is None and not self._judged:
            self._judged = True
            self.recognised_only = needs_recognising(
                [self.viewer.embedded_text(p).text for p in range(self.viewer.page_count)]) \
                if self.viewer.carries_text else False
            if self.recognised_only:
                # Look again, now trusting only what's been recognised.
                self.viewer.mark_matches(self.query)
                self._start()
                return
        if self.viewer.current_match is None and (places := self.places()):
            self.viewer.go_to_match(*places[0])  # all of them are further back
        if self.recognised_only:
            # The last asked for is read first, so ask for the nearest last.
            here, pages = int(self._from), sorted(self._counts)
            order = [p for p in pages if p >= here] + [p for p in pages if p < here]
            for page in reversed(order):
                self.viewer.text_layer.request(page)

    def page_read(self, page: int) -> None:
        """A page's text has just been recognised."""
        if self.active and page in self._counts:
            self._counts[page] = len(self.viewer.matches_on(page))
            if self.viewer.current_match is None and self._counts[page]:
                self.viewer.go_to_match(page, 0)
            self.updated.emit()

    # What was found

    def places(self) -> list[tuple[int, int]]:
        """Every match found, in the book's order: (page, which on the page)."""
        return [(page, place) for page in sorted(self._counts)
                for place in range(self._counts[page])]

    @property
    def total(self) -> int:
        return sum(self._counts.values())

    @property
    def number(self) -> int:
        """Which match is the current one, from 1; 0 for none."""
        if (current := self.viewer.current_match) is None:
            return 0
        page, place = current
        return sum(n for p, n in self._counts.items() if p < page) + place + 1

    @property
    def looking(self) -> bool:
        return bool(self._to_do)

    @property
    def unread(self) -> int:
        """Pages still waiting to have their text recognised."""
        return self.viewer.text_layer.waiting(self._counts) if self.recognised_only else 0

    def step(self, by: int) -> None:
        """Go to the next match, or with -1 the one before, round the ends."""
        places = self.places()
        if not places:
            return
        current = self.viewer.current_match
        at = places.index(current) + by if current in places else 0
        page, place = places[at % len(places)]
        self.viewer.go_to_match(page, place)
        self._from = self.viewer.match_position(page, place)
        self.updated.emit()
