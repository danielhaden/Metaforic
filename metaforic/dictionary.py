"""German–English lookups from the Ding dictionary (TU Chemnitz), offline.

Ding is a text file of lines like

    Anordnung {f} | Anordnungen {pl} :: arrangement | arrangements

where `::` divides German from English and ` | ` pairs up the sub-entries on
each side: a headword first, then its forms and phrases. Synonyms within a
sub-entry are separated by `; `. Ding is GPL, so it isn't kept in this repo;
the app downloads nothing itself and builds its index from a copy in
data_dir()/dictionaries/de-en.txt.gz:

    python -m metaforic.dictionary build

That index is a SQLite file mapping every single-word German form Ding lists
(case-folded) to the entry it belongs to, so a lookup is a few indexed reads.
"""

import gzip
import re
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

INDEX_VERSION = 3

# Grammar marks in braces; subject fields in brackets; notes in parentheses.
_BRACES = re.compile(r"\{([^}]*)\}")
_BRACKETS = re.compile(r"\[[^\]]*\]")
_PARENS = re.compile(r"\([^)]*\)")
# Placeholders for objects in verb entries: "etw. anordnen", "sich beschäftigen".
_OBJECTS = {"jdn.", "jdm.", "jds.", "etw.", "sich", "jd."}
# Characters around a word on the page that aren't part of it.
_PUNCTUATION = "„“”\"'‚‘’»«()[]{}.,;:!?…*†‡¹²³⁴⁵⁶⁷⁸⁹⁰"
# German endings to try removing, longest first, then adding back the
# infinitive endings for verbs ("liegt" → "lieg" → "liegen").
_ENDINGS = ("ern", "en", "em", "er", "es", "st", "e", "n", "s", "t")
_VERB_ENDINGS = ("en", "n")
MIN_COMPOUND_PART = 4


@dataclass
class Entry:
    german: str  # the headword sub-entry, annotations kept: "Anordnung {f}"
    english: str
    fields: list[str]  # subject fields: ["math."]


@dataclass
class Result:
    query: str  # the word as it was hovered, cleaned
    found: str  # the form looked up: the word, its base form, or a compound's tail
    how: str  # "exact", "form", or "compound"
    entries: list[Entry]


def clean_word(text: str) -> str:
    """The word without surrounding quotes, punctuation, or footnote marks."""
    word = text.strip(_PUNCTUATION)
    word = re.sub(r"\d+\)?$", "", word) if not word.isdigit() else word
    return word.strip(_PUNCTUATION)


def single_words(german: str) -> list[tuple[str, int]]:
    """The synonyms in a German sub-entry that are single words, as written,
    with each one's place among the synonyms."""
    found = []
    # Annotations go first: braces can hold semicolons ("{lag; gelegen}").
    plain = _PARENS.sub(" ", _BRACKETS.sub(" ", _BRACES.sub(" ", german)))
    for place, synonym in enumerate(plain.split(";")):
        words = [w for w in synonym.split() if w not in _OBJECTS]
        if len(words) == 1 and (word := words[0].strip("/,.")):
            found.append((word, place))
    return found


def headword_keys(german: str) -> list[tuple[str, int]]:
    """The keys a German sub-entry can be looked up by, with their places."""
    return [(word.casefold(), place) for word, place in single_words(german)]


def build(source: Path, destination: Path) -> int:
    """Index Ding's de-en.txt(.gz) into SQLite. Returns the number of entries."""
    opener = gzip.open if source.suffix == ".gz" else open
    partial = destination.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    db = sqlite3.connect(partial)
    db.executescript("""
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE entries (id INTEGER PRIMARY KEY, german TEXT, english TEXT);
        CREATE TABLE forms (key TEXT, entry INTEGER, sub INTEGER, place INTEGER);
    """)
    entries, forms = [], []
    with opener(source, "rt", encoding="utf-8") as lines:
        for line in lines:
            if line.startswith("#") or "::" not in line:
                continue
            german, english = (side.strip() for side in line.split("::", 1))
            de_subs = [s.strip() for s in german.split(" | ")]
            en_subs = [s.strip() for s in english.split(" | ")]
            entry_id = len(entries) + 1
            entries.append((entry_id, de_subs[0], en_subs[0] if en_subs else ""))
            for sub, de in enumerate(de_subs):
                for key, place in headword_keys(de):
                    forms.append((key, entry_id, sub, place))
    db.executemany("INSERT INTO entries VALUES (?, ?, ?)", entries)
    db.executemany("INSERT INTO forms VALUES (?, ?, ?, ?)", forms)
    db.execute("CREATE INDEX forms_key ON forms (key)")
    db.execute("INSERT INTO meta VALUES ('version', ?)", (str(INDEX_VERSION),))
    db.execute("INSERT INTO meta VALUES ('source', ?)", (str(source),))
    db.commit()
    db.close()
    partial.replace(destination)
    return len(entries)


class Dictionary:
    def __init__(self, index: Path):
        self.db = sqlite3.connect(index)

    @staticmethod
    def is_current(index: Path) -> bool:
        try:
            db = sqlite3.connect(f"file:{index}?mode=ro", uri=True)
            row = db.execute("SELECT value FROM meta WHERE key = 'version'").fetchone()
            db.close()
        except sqlite3.Error:
            return False
        return row is not None and row[0] == str(INDEX_VERSION)

    def close(self) -> None:
        self.db.close()

    def lookup(self, text: str, limit: int = 5) -> Result | None:
        word = clean_word(text)
        if len(word) < 2:
            return None
        key = word.casefold()
        if entries := self._entries(key, limit):
            return Result(word, word, "exact", entries)
        for candidate in _base_forms(key):
            if entries := self._entries(candidate, limit):
                return Result(word, candidate, "form", entries)
        # A compound Ding doesn't list: try its longest known tail,
        # "Grundgebilden" → "gebilden" → "gebilde".
        for start in range(1, len(key) - MIN_COMPOUND_PART + 1):
            tail = key[start:]
            for candidate in (tail, *_base_forms(tail)):
                if entries := self._entries(candidate, limit):
                    return Result(word, candidate, "compound", entries)
        return None

    def headword(self, text: str) -> tuple[str, str]:
        """A word's dictionary form, as Ding writes it, and its first English
        sense: what a glossary entry starts from. The word itself and no
        English when Ding has no headword for it."""
        word = clean_word(text)
        key = word.casefold()
        for candidate in (key, *_base_forms(key)):
            rows = self.db.execute(
                """
                SELECT e.german, e.english FROM forms f JOIN entries e ON e.id = f.entry
                WHERE f.key = ? AND f.sub = 0 ORDER BY f.place > 0, e.id LIMIT 20
                """,
                (candidate,),
            ).fetchall()
            found = [
                (next(w for w, _ in single_words(german) if w.casefold() == candidate), english)
                for german, english in rows
            ]
            if not found:
                continue
            # Keep a lowercase word a verb or adjective, not the noun made from
            # it ("aufsteigen", not "Aufsteigen"), and a noun a noun.
            written, english = next(
                ((w, e) for w, e in found if w[:1].isupper() == word[:1].isupper()), found[0]
            )
            # Braces can hold semicolons ("to lie {lay; lain}"): drop them first.
            plain = _BRACKETS.sub(" ", _BRACES.sub(" ", english))
            return written, " ".join(plain.split(";")[0].split())
        return word, ""

    def _entries(self, key: str, limit: int) -> list[Entry]:
        # Entries headed by the word itself first ("Ebene {f}" before
        # "Befehlsebene {f}; Ebene {f}"), then where it's a synonym, then
        # where it's only a form or phrase further along; Ding's order after.
        rows = self.db.execute(
            """
            SELECT e.german, e.english FROM forms f JOIN entries e ON e.id = f.entry
            WHERE f.key = ? GROUP BY e.id
            ORDER BY MIN(f.sub) > 0, MIN(f.place) > 0, e.id LIMIT ?
            """,
            (key, limit),
        ).fetchall()
        return [_entry(german, english) for german, english in rows]


def _base_forms(key: str) -> list[str]:
    candidates = []
    # A separable verb's zu-infinitive: "aufzusteigen" → "aufsteigen".
    for at in range(2, min(len(key) - 4, 7)):
        if key.startswith("zu", at):
            candidates.append(key[:at] + key[at + 2:])
    for ending in _ENDINGS:
        if key.endswith(ending) and len(key) - len(ending) >= 2:
            stem = key[: -len(ending)]
            candidates.append(stem)
            candidates.extend(stem + v for v in _VERB_ENDINGS)
    return [c for c in dict.fromkeys(candidates) if c != key]


def _entry(german: str, english: str) -> Entry:
    fields = sorted({m.strip("[]") for m in _BRACKETS.findall(german + " " + english)})
    return Entry(german, english, fields)


def main(argv: list[str]) -> int:
    from metaforic import config

    if argv[1:2] != ["build"]:
        print("usage: python -m metaforic.dictionary build [de-en.txt.gz]")
        return 2
    source = Path(argv[2]) if len(argv) > 2 else config.ding_source_path()
    entries = build(source, config.dictionary_index_path())
    print(f"Indexed {entries} entries into {config.dictionary_index_path()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
