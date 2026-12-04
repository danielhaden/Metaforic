"""Notes on disk: one plain text file per book, each note pinned to a point.

A note starts with a marker line giving its page and how far down the page
it sits, then its text:

    --- p. 21, 45.0% ---
    Urphänomene: the ordering comes before the measuring.

Pages are 1-based in the file and 0-based in code, where a point in the book
is a single float: 20.45 is 45% of the way down page 21. A marker without a
percentage (``--- p. 21 ---``) means the top of the page. Text before the
first marker becomes a note at the top of the book.
"""

import re
from dataclasses import dataclass

MARKER = re.compile(r"^--- p\. (\d+)(?:, (\d+(?:\.\d+)?)%)? ---\s*$")


@dataclass
class Note:
    position: float
    text: str


def marker_line(position: float) -> str:
    page = int(position)
    percent = (position - page) * 100
    return f"--- p. {page + 1}, {percent:.1f}% ---"


def parse_notes(text: str) -> list[Note]:
    notes: list[Note] = []
    position = 0.0
    lines: list[str] = []

    def finish() -> None:
        body = "\n".join(lines).strip("\n")
        if body.strip():
            notes.append(Note(position, body))

    for line in text.splitlines():
        match = MARKER.match(line)
        if match is None:
            lines.append(line)
            continue
        finish()
        page = int(match.group(1)) - 1
        fraction = float(match.group(2) or 0) / 100
        position = page + min(max(fraction, 0.0), 0.999)
        lines = []
    finish()
    return sorted(notes, key=lambda note: note.position)


def format_notes(notes: list[Note]) -> str:
    kept = sorted((n for n in notes if n.text.strip()), key=lambda n: n.position)
    parts = []
    for note in kept:
        body = note.text.strip("\n").rstrip()
        parts.append(f"{marker_line(note.position)}\n{body}\n\n")
    return "".join(parts)
