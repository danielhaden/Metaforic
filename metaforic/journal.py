"""The journal: one entry a day, about reading and meditating.

Each entry is a Markdown file named for its day, 2026-12-21.md, in the journal
folder, so it can be read, copied, or backed up without the app. A day with
nothing written has no file. The folder holds a .journal file that marks it, so
the library and Search leave its entries alone when it sits in the library.
"""

import os
import re
from datetime import date
from pathlib import Path

from metaforic import config

MARKER = ".journal"
ENTRY = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\.md$")


def is_journal(folder: Path | str) -> bool:
    return os.path.isfile(os.path.join(folder, MARKER))


class Journal:
    def __init__(self, folder: Path):
        self.folder = folder

    def open(self) -> "Journal":
        """Make the folder, if it's missing, and mark it."""
        self.folder.mkdir(parents=True, exist_ok=True)
        marker = self.folder / MARKER
        if not marker.exists():
            marker.write_text("Metaforic's journal: one Markdown file a day.\n", encoding="utf-8")
        return self

    def path(self, day: date) -> Path:
        return self.folder / f"{day.isoformat()}.md"

    def read(self, day: date) -> str:
        try:
            return self.path(day).read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""

    def write(self, day: date, text: str) -> None:
        """Keep a day's entry; an empty one is no entry at all."""
        path = self.path(day)
        if not text.strip():
            path.unlink(missing_ok=True)
            return
        self.open()
        temporary = path.with_name(f".{path.name}.saving")
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)  # never half an entry

    def days(self) -> list[date]:
        """The days with an entry, latest first."""
        found = []
        if self.folder.is_dir():
            for name in os.listdir(self.folder):
                if match := ENTRY.match(name):
                    try:
                        found.append(date(*map(int, match.groups())))
                    except ValueError:
                        pass
        return sorted(found, reverse=True)

    def preview(self, day: date, length: int = 80) -> str:
        """The start of an entry's first line of writing, past any headings,
        without Markdown's marks."""
        lines = [line for line in self.read(day).splitlines() if line.strip()]
        prose = [line for line in lines if not line.lstrip().startswith("#")] or lines
        for line in prose:
            line = re.sub(r"^\s*(#+|[-*+>]|\d+\.)\s*", "", line)
            line = re.sub(r"(\*\*|__|\*|`)", "", line).strip()
            if line:
                return line if len(line) <= length else line[:length - 1].rstrip() + "…"
        return ""


def words(text: str) -> int:
    return len(re.findall(r"\w+", text))
