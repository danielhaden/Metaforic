"""Highlights: passages marked in color, one JSON file per book.

A highlight keeps where it is (page points, one band per line) as well as its
text, so it's drawn without the page's words having been read, and stays put
if they're ever recognised differently.
"""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from metaforic.ocr import Word

# Pale enough to read through; drawn like ink, darkening what's under them.
COLORS = {"Yellow": "#ffe95c", "Green": "#b9f0a4", "Blue": "#aedcff", "Pink": "#ffbfd8"}
DEFAULT_COLOR = "Yellow"

Band = tuple[float, float, float, float]  # x0, top, x1, bottom


@dataclass
class Highlight:
    color: str
    text: str
    bands: dict[int, list[Band]] = field(default_factory=dict)  # by page

    def contains(self, page: int, x: float, y: float) -> bool:
        return any(x0 <= x <= x1 and top <= y <= bottom
                   for x0, top, x1, bottom in self.bands.get(page, []))

    def covers(self, other: "Highlight") -> bool:
        """Whether everything the other marks is marked by this one too."""
        return all(
            any(a[0] - 1 <= b[0] and a[1] - 1 <= b[1] and a[2] + 1 >= b[2] and a[3] + 1 >= b[3]
                for a in self.bands.get(page, []))
            for page, bands in other.bands.items() for b in bands)


def line_bands(words: list[Word]) -> list[Band]:
    """One band per line of words, so the gaps between words fill in too."""
    lines: dict[int, list[Word]] = {}
    for word in words:
        lines.setdefault(word.line, []).append(word)
    return [(min(w.rect[0] for w in line), min(w.rect[1] for w in line),
             max(w.rect[2] for w in line), max(w.rect[3] for w in line))
            for line in lines.values()]


class Highlights:
    """A book's highlights, saved as they change."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.items: list[Highlight] = []
        self.reload()

    def reload(self) -> None:
        self.items = []
        if self.path is None or not self.path.is_file():
            return
        try:
            body = json.loads(self.path.read_text(encoding="utf-8"))
            self.items = [
                Highlight(entry["color"], entry["text"],
                          {int(page): [tuple(band) for band in bands]
                           for page, bands in entry["pages"].items()})
                for entry in body["highlights"]]
        except (ValueError, KeyError, TypeError, AttributeError):
            # Set aside rather than overwritten by the next highlight.
            os.replace(self.path, self.path.with_suffix(".damaged.json"))

    def add(self, highlight: Highlight) -> None:
        """Add a highlight, in place of any it wholly covers."""
        self.items = [h for h in self.items if not highlight.covers(h)] + [highlight]
        self.save()

    def remove(self, highlight: Highlight) -> None:
        self.items.remove(highlight)
        self.save()

    def recolor(self, highlight: Highlight, color: str) -> None:
        highlight.color = color
        self.save()

    def at(self, page: int, x: float, y: float) -> Highlight | None:
        """The highlight on a point, the newest where they overlap."""
        return next((h for h in reversed(self.items) if h.contains(page, x, y)), None)

    def save(self) -> None:
        if self.path is None:
            return
        body = {"version": 1, "highlights": [
            {"color": h.color, "text": h.text,
             "pages": {str(page): [[round(v, 2) for v in band] for band in bands]
                       for page, bands in h.bands.items()}}
            for h in self.items]}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        partial = self.path.with_suffix(".partial")
        partial.write_text(json.dumps(body, ensure_ascii=False, indent=1) + "\n",
                           encoding="utf-8")
        os.replace(partial, self.path)
