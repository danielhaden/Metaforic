"""The book's words, recognised a page at a time in the background and cached.

Pages are read on demand (the page on screen and the one after) by a worker
thread, so the reader never waits on Vision, and saved to a JSON file per book
so each page is only ever read once.
"""

import json
import threading
from collections import deque
from pathlib import Path
from statistics import median

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtPdf import QPdfDocument

from metaforic import ocr
from metaforic.ocr import Word

CACHE_VERSION = 1


class _Recognizer(QThread):
    """Reads pages off a queue, newest request first."""

    recognised = Signal(str, int, list)  # book path, page, [Word]
    failed = Signal(str, int, str)

    def __init__(self, path: Path, parent=None):
        super().__init__(parent)
        self.path = path
        self._queue: deque[int] = deque()
        self._wake = threading.Condition()
        self._stopping = False

    def request(self, page: int) -> None:
        with self._wake:
            if page in self._queue:
                self._queue.remove(page)
            self._queue.appendleft(page)
            self._wake.notify()

    def stop(self) -> None:
        with self._wake:
            self._stopping = True
            self._wake.notify()
        self.wait()

    def run(self) -> None:
        # The viewer's document belongs to the GUI thread; read from our own.
        document = QPdfDocument()
        document.load(str(self.path))
        while True:
            with self._wake:
                while not self._queue and not self._stopping:
                    self._wake.wait()
                if self._stopping:
                    break
                page = self._queue.popleft()
            try:
                words = ocr.recognise_page(document, page)
            except Exception as error:  # Vision missing, or a page it can't read
                self.failed.emit(str(self.path), page, str(error))
            else:
                self.recognised.emit(str(self.path), page, words)
        document.close()


class TextLayer(QObject):
    page_ready = Signal(int)
    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path: Path | None = None
        self.cache_path: Path | None = None
        self._pages: dict[int, list[Word]] = {}
        self._pending: set[int] = set()
        self._worker: _Recognizer | None = None
        self._warned = False

    def open(self, path: Path, cache_path: Path) -> None:
        self.close()
        self.path, self.cache_path = path, cache_path
        self._pages = load_words(cache_path)

    def close(self) -> None:
        if self._worker is not None:
            self._worker.stop()
            self._worker = None
        self._pending.clear()

    def words(self, page: int) -> list[Word] | None:
        """The page's words, or None while it hasn't been read yet."""
        return self._pages.get(page)

    def request(self, page: int) -> None:
        if self.path is None or page in self._pages:
            return
        if not ocr.available():
            if not self._warned:
                self.status.emit(ocr.describe())
                self._warned = True
            return
        if self._worker is None:
            self._worker = _Recognizer(self.path, self)
            self._worker.recognised.connect(self._on_recognised)
            self._worker.failed.connect(self._on_failed)
            self._worker.start()
        self._pending.add(page)
        self._worker.request(page)

    def waiting(self, pages) -> int:
        """How many of these pages are still to be read."""
        return len(self._pending.intersection(pages))

    def _on_recognised(self, path: str, page: int, words: list) -> None:
        if Path(path) != self.path:
            return  # a page from the book open before this one
        self._pending.discard(page)
        self._pages[page] = words
        save_words(self.cache_path, self._pages)
        self.page_ready.emit(page)

    def _on_failed(self, path: str, page: int, message: str) -> None:
        if Path(path) == self.path:
            self._pending.discard(page)
            self.status.emit(f"Could not read the text on page {page + 1}: {message}")


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def cached_source(path: Path) -> str:
    """What the words saved at path were laid out from; "" for recognised ones."""
    body = _read_json(path)
    return body.get("source", "") if body.get("version") == CACHE_VERSION else ""


def load_words(path: Path) -> dict[int, list[Word]]:
    body = _read_json(path)
    if body.get("version") != CACHE_VERSION:
        return {}
    # Recognised words depend on the language looked for; laid-out ones don't.
    if not body.get("source") and body.get("languages") != ocr.LANGUAGES:
        return {}
    return {int(page): [Word.from_json(w) for w in words]
            for page, words in body.get("pages", {}).items()}


def save_words(path: Path, pages: dict[int, list[Word]], engine: str = "apple-vision",
               source: str = "") -> None:
    body = {
        "version": CACHE_VERSION,
        "engine": engine,
        "source": source,
        "languages": ocr.LANGUAGES,
        "pages": {str(page): [w.to_json() for w in words] for page, words in sorted(pages.items())},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")


# Turning selected words back into running text

def join_words(runs: list[tuple[list[Word], list[Word]]]) -> str:
    """Running text from selected words: (page's words, selected run) per page.

    Lines are joined into running text rather than kept as the book broke
    them; a word hyphenated across a line break is rejoined ("gegen-" +
    "seitigen"); and a line that starts indented, or after a wide gap, starts
    a new paragraph. Indents and gaps are judged against the whole page. Line
    breaks known to be meant, as in verse, are kept.
    """
    paragraphs: list[str] = []
    current = ""
    ended = False
    for page_words, selected in runs:
        page_lines = _lines(page_words)
        if not page_lines or not selected:
            continue
        em = median(line[0].rect[3] - line[0].rect[1] for line in page_lines)
        left = median(line[0].rect[0] for line in page_lines)
        bottoms = {line[0].line: line[0].rect[3] for line in page_lines}
        for line in _lines(selected):
            text = " ".join(word.text for word in line)
            x0, top = line[0].rect[0], line[0].rect[1]
            above = bottoms.get(line[0].line - 1)
            new_paragraph = x0 - left > 0.5 * em or (above is not None and top - above > 0.9 * em)
            if not current:
                current = text
            elif ended:
                current += "\n" + text
            elif new_paragraph:
                paragraphs.append(current)
                current = text
            elif _hyphenated(current, text):
                current = current[:-1] + text
            else:
                current += " " + text
            ended = line[-1].ends
    if current:
        paragraphs.append(current)
    return "\n\n".join(paragraphs)


def _lines(words: list[Word]) -> list[list[Word]]:
    lines: list[list[Word]] = []
    for word in words:
        if lines and lines[-1][0].line == word.line:
            lines[-1].append(word)
        else:
            lines.append([word])
    return lines


def _hyphenated(before: str, after: str) -> bool:
    """A word split at the line end: "gegen-" then a lowercase continuation."""
    return (
        len(before) >= 2 and before.endswith("-") and before[-2].isalpha()
        and after[:1].islower()
    )
