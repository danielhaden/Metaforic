"""Links between points in a project's books: a German passage and its
English translation, say.

A point is a book's id and a position in it (pages from the top, as notes
use: 20.45 is 45% of the way down page 21). An end can also be a passage: the
text that was selected, and where it lies (page points, a band per line, as
highlights keep it), its position being where it starts. A project keeps its
links in one tab-separated file, `links.tsv`, so they can be read or edited by
hand.

Links also let one book follow another: between two links, a position in one
book maps to the proportionally same place between their other ends.
"""

from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path

HEADER = ("Book\tPosition\tLinked book\tLinked position\tLabel"
          "\tText\tLinked text\tPlace\tLinked place")
OLD_HEADER = "Book\tPosition\tLinked book\tLinked position\tLabel"
COLUMNS = HEADER.count("\t") + 1

Band = tuple[float, float, float, float]  # x0, top, x1, bottom


@dataclass(frozen=True)
class Anchor:
    book: str
    position: float
    text: str = ""  # a passage's words; a point has none
    bands: tuple[tuple[int, Band], ...] = ()  # (page, band), a band per line

    @property
    def is_passage(self) -> bool:
        return bool(self.bands)

    def pages(self) -> dict[int, list[Band]]:
        by_page: dict[int, list[Band]] = {}
        for page, band in self.bands:
            by_page.setdefault(page, []).append(band)
        return by_page

    def contains(self, page: int, x: float, y: float) -> bool:
        return any(p == page and b[0] <= x <= b[2] and b[1] <= y <= b[3]
                   for p, b in self.bands)


@dataclass(eq=False)  # two links between the same points are still two links
class Link:
    a: Anchor
    b: Anchor
    label: str = field(default="")

    def end_in(self, book: str) -> Anchor | None:
        return self.a if self.a.book == book else self.b if self.b.book == book else None

    def other_end(self, anchor: Anchor) -> Anchor:
        return self.b if anchor == self.a else self.a


def _field(text: str) -> str:
    return " ".join(text.split())


def _place(bands: tuple[tuple[int, Band], ...]) -> str:
    """Where a passage lies: "20:62.04,385.52,315.24,397.33;20:…", page from 0."""
    return ";".join(f"{page}:" + ",".join(f"{v:.2f}" for v in band) for page, band in bands)


def _read_place(text: str) -> tuple[tuple[int, Band], ...]:
    bands = []
    for piece in filter(None, text.strip().split(";")):
        page, _, values = piece.partition(":")
        band = tuple(float(v) for v in values.split(","))
        if len(band) != 4:
            raise ValueError(piece)
        bands.append((int(page), band))
    return tuple(bands)


def parse_links(text: str) -> list[Link]:
    links = []
    for line in text.splitlines():
        if not line.strip() or line in (HEADER, OLD_HEADER):
            continue
        cells = (line.split("\t") + [""] * COLUMNS)[:COLUMNS]
        try:
            a = Anchor(cells[0].strip(), float(cells[1]), cells[5].strip(), _read_place(cells[7]))
            b = Anchor(cells[2].strip(), float(cells[3]), cells[6].strip(), _read_place(cells[8]))
        except ValueError:
            continue  # a damaged row; the rest still load
        links.append(Link(a, b, cells[4].strip()))
    return links


def format_links(links: list[Link]) -> str:
    lines = [HEADER]
    for link in links:
        a, b = link.a, link.b
        lines.append(f"{a.book}\t{a.position:.4f}\t{b.book}\t{b.position:.4f}\t"
                     f"{_field(link.label)}\t{_field(a.text)}\t{_field(b.text)}\t"
                     f"{_place(a.bands)}\t{_place(b.bands)}")
    return "\n".join(lines) + "\n"


class Links:
    """A project's links, saved on every change."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.links: list[Link] = []
        if path is not None and path.is_file():
            self.links = parse_links(path.read_text(encoding="utf-8"))

    def save(self) -> None:
        if self.path is None:
            return
        self.path.write_text(format_links(self.links), encoding="utf-8")

    def add(self, a: Anchor, b: Anchor, label: str = "") -> Link:
        link = Link(a, b, label)
        self.links.append(link)
        self.save()
        return link

    def remove(self, link: Link) -> None:
        self.links = [kept for kept in self.links if kept is not link]
        self.save()

    def in_book(self, book: str) -> list[tuple[Anchor, Link]]:
        """The links with an end in a book, by that end."""
        found = []
        for link in self.links:
            for end in (link.a, link.b):
                if end.book == book:
                    found.append((end, link))
        return found

    def pairs(self, source: str, target: str) -> list[tuple[float, float]]:
        """(position in source, position in target) for each link between
        the two books, in source order."""
        pairs = []
        for link in self.links:
            if link.a.book == source and link.b.book == target:
                pairs.append((link.a.position, link.b.position))
            elif link.b.book == source and link.a.book == target:
                pairs.append((link.b.position, link.a.position))
        return sorted(pairs)

    def follow(self, source: str, target: str, position: float) -> float | None:
        """Where a position in source falls in target, by the links between
        them; None if they aren't linked."""
        return follow(self.pairs(source, target), position)


def follow(pairs: list[tuple[float, float]], position: float) -> float | None:
    """Map a position through sorted (source, target) pairs: proportionally
    between the two pairs around it, and page for page beyond the ends (at
    the books' average rate when there are links far enough apart to tell)."""
    if not pairs:
        return None
    sources = [s for s, _ in pairs]
    at = bisect_right(sources, position)
    if 0 < at < len(pairs):
        (s0, t0), (s1, t1) = pairs[at - 1], pairs[at]
        if s1 - s0 > 1e-9:
            return t0 + (position - s0) * (t1 - t0) / (s1 - s0)
        return t0
    (s_first, t_first), (s_last, t_last) = pairs[0], pairs[-1]
    rate = 1.0
    if s_last - s_first >= 1 and t_last > t_first:
        rate = (t_last - t_first) / (s_last - s_first)
    s, t = pairs[0] if at == 0 else pairs[-1]
    return max(t + (position - s) * rate, 0.0)
