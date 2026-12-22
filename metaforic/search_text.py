"""Finding words in a page's text: what the index and the reader both use, so
a match listed in Search is the one marked on the page."""

import re
import unicodedata
from bisect import bisect_right
from dataclasses import dataclass
from enum import StrEnum

from metaforic.ocr import Word

LETTER = r"[^\W_]"  # or a digit
SNIPPET_BEFORE, SNIPPET_AFTER = 60, 110  # characters of context

# A word split at a line's end: PDFs give the hyphen as itself, as a soft
# hyphen, or as U+FFFE. "Natur- und Geisteswissenschaft" keeps its hyphen.
_SPLIT = r"(?:(?:\ufffe|\xad)\s*|(?<=[^\W\d_])-[ \t]*\r?\n\s*)(?=(?!(?:und|oder|bzw)\b)[a-zäöüß])"
_JOINTS = re.compile(rf"(?P<split>{_SPLIT})|\s+|\ufffe|\xad")


class Match(StrEnum):
    WORD = "word"
    STARTS = "starts"
    CONTAINS = "contains"


@dataclass(frozen=True)
class Query:
    """A word, or several in a row, to look for; capitals don't matter."""

    text: str
    match: Match = Match.WORD

    @property
    def words(self) -> list[str]:
        return re.findall(LETTER + "+", unicodedata.normalize("NFC", self.text).lower())

    def spans(self, text: str) -> list[tuple[int, int]]:
        """Where it's found in a page's text."""
        words = self.words
        if not words:
            return []
        core = r"[\W_]+".join(map(re.escape, words))
        if self.match != Match.CONTAINS:
            core = rf"(?<!{LETTER}){core}" + (
                f"{LETTER}*" if self.match == Match.STARTS else f"(?!{LETTER})")
        found: list[tuple[int, int]] = []
        for hit in re.finditer(core, text, re.IGNORECASE):
            start, end = hit.span()
            if self.match == Match.CONTAINS:  # the whole of the words it's in
                while start and text[start - 1].isalnum():
                    start -= 1
                while end < len(text) and text[end].isalnum():
                    end += 1
                if found and start < found[-1][1]:
                    continue
            found.append((start, end))
        return found


@dataclass
class PageText:
    """A page as running text, and where each stretch of it came from."""

    text: str
    starts: list[int]  # where each stretch starts in text…
    origins: list[int]  # …and where it came from: a character, or a word

    def origin(self, at: int) -> int:
        """The stretch holding a character of the text."""
        return bisect_right(self.starts, at) - 1


def from_embedded(raw: str) -> PageText:
    """The text a PDF carries, with line breaks undone. Origins are characters."""
    parts, starts, origins = [], [], []
    length = at = 0

    def keep(piece: str, origin: int) -> None:
        nonlocal length
        if piece:
            parts.append(piece)
            starts.append(length)
            origins.append(origin)
            length += len(piece)

    for joint in _JOINTS.finditer(raw):
        keep(raw[at:joint.start()], at)
        if not joint["split"]:
            keep("-" if joint[0] in "\ufffe\xad" else " ", joint.start())
        at = joint.end()
    keep(raw[at:], at)
    return PageText("".join(parts), starts, origins)


def from_words(words: list[Word]) -> PageText:
    """Recognised or laid-out words as running text. Origins are words."""
    text, starts = "", []
    for index, word in enumerate(words):
        before = words[index - 1] if index else None
        if before is not None:
            split = (word.line != before.line and len(before.text) > 1
                     and before.text[-1] == "-" and before.text[-2].isalpha()
                     and word.text[:1].islower() and word.text not in ("und", "oder", "bzw."))
            text = text[:-1] if split else text + " "
        starts.append(len(text))
        text += word.text
    return PageText(text, starts, list(range(len(words))))


def snippet(text: str, start: int, end: int) -> tuple[str, str, str]:
    """A match with the text around it, cut between words."""
    before, after = text[max(0, start - SNIPPET_BEFORE):start], text[end:end + SNIPPET_AFTER]
    if start > SNIPPET_BEFORE:
        before = "…" + before.partition(" ")[2]
    if end + SNIPPET_AFTER < len(text):
        after = after.rpartition(" ")[0] + "…"
    return before, text[start:end], after


def lost_umlauts(text: str) -> bool:
    """Whether this is German whose umlauts an old scan's text layer dropped
    ("hoheren", "fiir"), so that its words can't be found."""
    words = re.findall(r"[^\W\d_]+", text.lower())
    if len(words) < 200:
        return False
    common = sum(w in {"der", "die", "und", "das", "nicht", "ist", "den", "von"} for w in words)
    umlauts = sum(text.count(c) for c in "äöüÄÖÜ")
    return common / len(words) > 0.05 and umlauts / len(text) < 0.003


def needs_recognising(pages: list[str]) -> bool:
    """Whether a PDF's own text is missing or too poor to search."""
    empty = sum(len(page.strip()) < 20 for page in pages)
    return empty > len(pages) / 2 or lost_umlauts(" ".join(pages))
