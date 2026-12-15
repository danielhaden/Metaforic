"""Flashcards from the glossary, and how each one is going.

Each glossary term is a card: the German on the front, the reader's notes on
the back. Cards move through Leitner boxes: a card answered right goes up a
box and waits longer before it's due again; one answered wrong goes back to
the first box, due every session. A project keeps its record in
`learning.json` beside its glossary, keyed by term.
"""

import json
import random
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path

from metaforic.glossary import Term

# Days a card waits in each box before it's due again.
BOX_DAYS = {1: 0, 2: 1, 3: 3, 4: 7, 5: 14}
TOP_BOX = max(BOX_DAYS)


@dataclass
class Record:
    box: int = 1
    right: int = 0
    wrong: int = 0
    last: str = ""  # ISO date of the last answer

    def due(self, today: date) -> bool:
        if not self.last:
            return True
        return date.fromisoformat(self.last) + timedelta(days=BOX_DAYS[self.box]) <= today


class Progress:
    """How each card has gone, saved after every answer."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.records: dict[str, Record] = {}
        if path is not None and path.is_file():
            try:
                body = json.loads(path.read_text(encoding="utf-8"))
                self.records = {key: Record(**value) for key, value in body.get("cards", {}).items()}
            except (ValueError, TypeError):
                self.records = {}  # unreadable: start again rather than fail

    @staticmethod
    def key(term: Term) -> str:
        return term.german.casefold()

    def record(self, term: Term) -> Record:
        return self.records.get(self.key(term), Record())

    def answer(self, term: Term, right: bool, today: date | None = None) -> Record:
        record = self.records.setdefault(self.key(term), Record())
        if right:
            record.right += 1
            record.box = min(record.box + 1, TOP_BOX)
        else:
            record.wrong += 1
            record.box = 1
        record.last = (today or date.today()).isoformat()
        self.save()
        return record

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        body = {"version": 1, "cards": {k: asdict(r) for k, r in sorted(self.records.items())}}
        self.path.write_text(json.dumps(body, ensure_ascii=False, indent=1) + "\n",
                             encoding="utf-8")

    def due(self, terms: list[Term], today: date | None = None) -> list[Term]:
        today = today or date.today()
        return [t for t in terms if self.record(t).due(today)]


class Session:
    """One sitting: the cards to go through, a missed card coming round again
    once more at the end."""

    def __init__(self, cards: list[Term], progress: Progress, shuffle: bool = True):
        self.progress = progress
        self.queue = list(cards)
        if shuffle:
            random.shuffle(self.queue)
        self.total = len(self.queue)
        self.right = 0
        self.wrong = 0
        self._repeated: set[str] = set()

    @property
    def current(self) -> Term | None:
        return self.queue[0] if self.queue else None

    @property
    def done(self) -> bool:
        return not self.queue

    def answer(self, right: bool) -> None:
        term = self.queue.pop(0)
        self.progress.answer(term, right)
        if right:
            self.right += 1
            return
        self.wrong += 1
        key = Progress.key(term)
        if key not in self._repeated:  # one more try this session
            self._repeated.add(key)
            self.queue.append(term)
