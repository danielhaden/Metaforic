import pytest
from PySide6.QtCore import QPointF

from metaforic import config
from metaforic.conjugation import (
    NONFINITE,
    PERSONS,
    VOICES,
    Conjugations,
    Verb,
    all_sections,
    format_conjugations,
    parse_conjugations,
    sections,
)
from metaforic.conjugator_panel import ConjugatorPanel
from metaforic.main_window import MainWindow
from metaforic.ocr import Word
from metaforic.project import Project, storage_for


def test_every_voice_mood_and_tense_has_a_section():
    names = [name for name, _ in sections("Aktiv")]
    assert names[0] == "Aktiv · Indikativ · Präsens"
    assert "Aktiv · Konjunktiv II · Futur II" in names
    assert names[-1] == "Aktiv · Imperativ"
    assert len(sections("Aktiv")) == 6 + 4 + 4 + 1
    assert len(sections("Vorgangspassiv")) == 14  # no imperative
    assert len(all_sections()) == 1 + 15 + 14 + 14
    assert dict(all_sections())["Zustandspassiv · Indikativ · Perfekt"] == PERSONS


def test_tables_round_trip_through_markdown():
    verb = Verb("aufzusteigen")
    verb.set("Aktiv · Indikativ · Präsens", "du", "steigst  auf")
    verb.set("Aktiv · Indikativ · Präsens", "ich", "steige auf")
    verb.set(NONFINITE, "Hilfsverb", "sein")
    verb.set("Mein Abschnitt", "Beispiel", "er ist aufgestiegen")  # kept as written
    text = format_conjugations([verb, Verb("liegen")])
    assert text == (
        "# Conjugations\n\n"
        "## aufzusteigen\n\n"
        "### Infinitiv und Partizipien\n- Hilfsverb: sein\n\n"
        "### Aktiv · Indikativ · Präsens\n- ich: steige auf\n- du: steigst auf\n\n"
        "### Mein Abschnitt\n- Beispiel: er ist aufgestiegen\n\n"
        "## liegen\n"
    )
    again = parse_conjugations(text)
    assert [v.name for v in again] == ["aufzusteigen", "liegen"]
    assert again[0].forms == verb.forms
    verb.set("Aktiv · Indikativ · Präsens", "du", "")  # clearing a field drops it
    assert verb.get("Aktiv · Indikativ · Präsens", "du") == ""


def test_panel_fills_and_saves_a_table(app, tmp_path):
    path = tmp_path / "conjugations.md"
    panel = ConjugatorPanel()
    panel.show()
    panel.load(path, "GA 10")
    assert panel.add_verb("aufzusteigen")
    assert not panel.add_verb("Aufzusteigen")  # already there: just shown
    assert panel.verb_label.text() == "aufzusteigen"
    assert panel.voices.count() == len(VOICES)

    field = panel.fields[("Aktiv · Indikativ · Präsens", "ich")]
    field.setFocus()
    field.textEdited.emit("steige auf")
    heading, _ = panel._pages["Aktiv · Indikativ · Präsens"]
    assert heading.text() == "Indikativ · Präsens   1/6"
    panel.save()
    saved = parse_conjugations(path.read_text(encoding="utf-8"))
    assert saved[0].get("Aktiv · Indikativ · Präsens", "ich") == "steige auf"

    panel.add_verb("liegen")
    assert field.text() == ""  # the form shows liegen's empty table
    panel.verbs.setCurrentRow(0)  # aufzusteigen
    assert field.text() == "steige auf"
    panel.remove_selected()
    assert [v.name for v in Conjugations(path).verbs] == ["liegen"]


def test_conjugations_belong_to_the_project(tmp_path):
    project = Project.create(tmp_path / "P")
    book = project.root / "Buch.pdf"
    book.write_bytes(b"%PDF-1.4\n")
    assert storage_for(book).conjugations == project.root / "conjugations.md"
    lone = tmp_path / "Lone.pdf"
    lone.write_bytes(b"%PDF-1.4\n")
    assert storage_for(lone).conjugations == config.conjugations_path(lone)


def test_right_click_sends_the_word_as_written(app):
    if not config.DEFAULT_BOOK.is_file():
        pytest.skip("default book not in ~/biblio")
    window = MainWindow()
    window.resize(1500, 900)
    window.show()
    window.open_book(config.DEFAULT_BOOK)
    viewer = window.viewer
    viewer.text_layer._pages[20] = [Word("aufzusteigen.", (20, 70, 110, 82), 0)]
    viewer.go_to(20)
    rect = viewer.word_rect_in_viewport(20, 0)
    menu = viewer.context_menu(QPointF(rect.center()))
    send = next(a for a in menu.actions() if a.text() == "Send “aufzusteigen” to Conjugator")
    send.trigger()
    assert window.side_pane.currentWidget() is window.conjugator
    assert window.conjugator.verb_label.text() == "aufzusteigen"
    assert config.conjugations_path(config.DEFAULT_BOOK).is_file()
