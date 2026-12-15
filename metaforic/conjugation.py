"""Conjugation tables the reader fills in by hand.

Every verb sent to the conjugator gets an empty table covering each voice,
mood, and tense, which the reader completes as they learn it. A project keeps
its verbs in one Markdown file, `conjugations.md`, which reads well anywhere
and can be copied between projects:

    # Conjugations

    ## aufsteigen

    ### Infinitiv und Partizipien
    - Hilfsverb: sein
    - Partizip II: aufgestiegen

    ### Aktiv · Indikativ · Präsens
    - ich: steige auf
    - du: steigst auf

Only filled-in forms are written. Sections and labels the app doesn't know
(added by hand in the file) are kept as they are.
"""

from dataclasses import dataclass, field
from pathlib import Path

TITLE = "# Conjugations"

VOICES = ("Aktiv", "Vorgangspassiv", "Zustandspassiv")
MOODS = (
    ("Indikativ", ("Präsens", "Präteritum", "Perfekt", "Plusquamperfekt", "Futur I", "Futur II")),
    ("Konjunktiv I", ("Präsens", "Perfekt", "Futur I", "Futur II")),
    ("Konjunktiv II", ("Präteritum", "Plusquamperfekt", "Futur I", "Futur II")),
)
PERSONS = ("ich", "du", "er/sie/es", "wir", "ihr", "sie/Sie")
IMPERATIVE_PERSONS = ("du", "ihr", "wir", "Sie")
NONFINITE = "Infinitiv und Partizipien"
NONFINITE_LABELS = ("Hilfsverb", "Infinitiv Präsens", "Infinitiv Perfekt", "Partizip I",
                    "Partizip II")


def imperative(voice: str) -> str:
    return f"{voice} · Imperativ"


def tense_section(voice: str, mood: str, tense: str) -> str:
    return f"{voice} · {mood} · {tense}"


def sections(voice: str) -> list[tuple[str, tuple[str, ...]]]:
    """The sections of one voice's table, each with its labels, in order."""
    found = [(tense_section(voice, mood, tense), PERSONS)
             for mood, tenses in MOODS for tense in tenses]
    if voice == "Aktiv":  # passive imperatives are too rare to give room to
        found.append((imperative(voice), IMPERATIVE_PERSONS))
    return found


def all_sections() -> list[tuple[str, tuple[str, ...]]]:
    found = [(NONFINITE, NONFINITE_LABELS)]
    for voice in VOICES:
        found += sections(voice)
    return found


@dataclass
class Verb:
    name: str  # as it was sent: the word on the page, or as the reader typed it
    forms: dict[str, dict[str, str]] = field(default_factory=dict)  # section → label → form

    def get(self, section: str, label: str) -> str:
        return self.forms.get(section, {}).get(label, "")

    def set(self, section: str, label: str, form: str) -> None:
        form = " ".join(form.split())
        if form:
            self.forms.setdefault(section, {})[label] = form
        elif section in self.forms:
            self.forms[section].pop(label, None)
            if not self.forms[section]:
                del self.forms[section]

    def filled(self, section: str) -> int:
        return len(self.forms.get(section, {}))


def parse_conjugations(text: str) -> list[Verb]:
    verbs: list[Verb] = []
    verb: Verb | None = None
    section: str | None = None
    for line in text.splitlines():
        if line.startswith("## "):
            name = " ".join(line[3:].split())
            verb = Verb(name) if name else None
            if verb is not None:
                verbs.append(verb)
            section = None
        elif line.startswith("### ") and verb is not None:
            section = " ".join(line[4:].split())
        elif line.startswith("- ") and verb is not None and section and ":" in line:
            label, _, form = line[2:].partition(":")
            verb.set(section, label.strip(), form)
    return verbs


def format_conjugations(verbs: list[Verb]) -> str:
    known = all_sections()
    parts = [TITLE]
    for verb in verbs:
        lines = [f"## {verb.name}"]
        order = [name for name, _ in known] + [s for s in verb.forms if s not in dict(known)]
        for name in order:
            entries = verb.forms.get(name)
            if not entries:
                continue
            labels = dict(known).get(name, ())
            ordered = [l for l in labels if l in entries] + [l for l in entries if l not in labels]
            lines += ["", f"### {name}"] + [f"- {label}: {entries[label]}" for label in ordered]
        parts.append("\n".join(lines))
    return "\n\n".join(parts) + "\n"


class Conjugations:
    """A project's (or a lone book's) verbs, saved as they change."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.verbs: list[Verb] = []
        if path is not None and path.is_file():
            self.verbs = parse_conjugations(path.read_text(encoding="utf-8"))

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(format_conjugations(self.verbs), encoding="utf-8")

    def find(self, name: str) -> Verb | None:
        key = name.casefold()
        return next((v for v in self.verbs if v.name.casefold() == key), None)

    def add(self, name: str) -> tuple[Verb, bool]:
        """The verb, added if it's new; (it, whether it's new)."""
        if name and (verb := self.find(name)) is not None:
            return verb, False
        verb = Verb(name)
        self.verbs.append(verb)
        self.save()
        return verb, True

    def remove(self, verb: Verb) -> None:
        self.verbs = [v for v in self.verbs if v is not verb]
        self.save()
