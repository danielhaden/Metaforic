import gzip

import pytest
from PySide6.QtCore import QPointF, Qt

from metaforic import config
from metaforic.dictionary import Dictionary, build
from metaforic.glossary import (
    GERMAN,
    SEARCH_ROLE,
    GlossaryModel,
    Term,
    format_glossary,
    parse_glossary,
)
from metaforic.glossary_panel import GlossaryPanel
from metaforic.main_window import MainWindow
from metaforic.ocr import Word


def test_glossary_is_markdown_with_a_heading_per_term():
    terms = [Term("Leib", "the living body\n\n- *Körper*: the physical body", 20, "pg"),
             Term("Ebene"), Term("es handelt sich um", "it is a matter of", 4)]
    text = format_glossary(terms)
    assert text == (
        "# Glossary\n\n"
        "## Leib\n<!-- from pg, p. 21 -->\n\nthe living body\n\n- *Körper*: the physical body\n\n"
        "## Ebene\n\n"
        "## es handelt sich um\n<!-- from p. 5 -->\n\nit is a matter of\n"
    )
    assert parse_glossary(text) == terms


def test_headings_in_notes_cant_break_the_file():
    text = format_glossary([Term("Leib", "## Usage\nin Steiner\n# Aside")])
    assert parse_glossary(text) == [Term("Leib", "### Usage\nin Steiner\n### Aside")]


def test_older_tab_separated_glossaries_are_converted(tmp_path):
    old = tmp_path / "glossary.tsv"
    old.write_text("German\tEnglish\tPage\tBook\njedem\t\t17\tga10\n"
                   "Erkenntnisse\tintelligence (of sth.)\t17\tga10\n", encoding="utf-8")
    model = GlossaryModel()
    model.load(tmp_path / "glossary.md")
    assert model.terms == [Term("jedem", "", 16, "ga10"),
                           Term("Erkenntnisse", "intelligence (of sth.)", 16, "ga10")]
    assert (tmp_path / "glossary.md").is_file() and old.is_file()  # the old one is kept
    assert parse_glossary((tmp_path / "glossary.md").read_text(encoding="utf-8")) == model.terms


def test_model_saves_each_edit_and_skips_duplicates(app, tmp_path):
    path = tmp_path / "book.md"
    model = GlossaryModel()
    model.load(path)
    row, new = model.add(Term("Leib", page=20))
    assert new and "## Leib" in path.read_text(encoding="utf-8")
    assert model.add(Term("leib")) == (row, False)
    assert model.columnCount() == 1

    model.set_notes(row, "body")
    model.setData(model.index(row, GERMAN), "Leib  (m)")
    assert parse_glossary(path.read_text(encoding="utf-8")) == [Term("Leib (m)", "body", 20)]
    assert model.index(row, GERMAN).data(SEARCH_ROLE) == "Leib (m)\nbody"

    model.remove_rows([row])
    assert parse_glossary(path.read_text(encoding="utf-8")) == []


def test_panel_lists_terms_and_edits_the_selected_ones_notes(app, tmp_path):
    panel = GlossaryPanel()
    panel.show()
    panel.load(tmp_path / "g.md", "Book")
    panel.add_term(Term("Leib", page=3))
    panel.add_term(Term("Ebene"))
    assert [panel.proxy.index(r, 0).data() for r in range(panel.proxy.rowCount())] == \
        ["Ebene", "Leib"]  # alphabetical
    assert panel.notes_label.text() == "Notes on Ebene" and panel.notes.isEnabled()

    panel.notes.setPlainText("plane\n\n*in geometry*")
    panel.select_row(panel.model.find("Leib"))  # moving on saves the notes
    assert parse_glossary((tmp_path / "g.md").read_text(encoding="utf-8"))[1].notes == \
        "plane\n\n*in geometry*"
    assert panel.notes.toPlainText() == ""

    panel.notes.setPlainText("body")
    panel.save_notes()
    panel.filter.setText("geometry")  # searches the notes too
    assert [panel.proxy.index(r, 0).data() for r in range(panel.proxy.rowCount())] == ["Ebene"]


DING = """\
Leib {m} [poet.] | Leiber {pl} :: body | bodies
Aufsteigen {n}; Aufstieg {m} :: ascension
aufsteigen {vi} | aufsteigend :: to rise | rising
liegen {vi} {lag; gelegen} :: to lie {lay; lain}
"""


@pytest.fixture
def ding(tmp_path):
    source = tmp_path / "de-en.txt.gz"
    with gzip.open(source, "wt", encoding="utf-8") as f:
        f.write(DING)
    build(source, tmp_path / "de-en.sqlite")
    return Dictionary(tmp_path / "de-en.sqlite")


def test_headword_gives_dictionary_form_and_first_sense(ding):
    assert ding.headword("Leibe,") == ("Leib", "body")
    assert ding.headword("liegt") == ("liegen", "to lie")
    assert ding.headword("aufzusteigen.") == ("aufsteigen", "to rise")
    assert ding.headword("Grundgebilden.") == ("Grundgebilden", "")


@pytest.fixture
def window(app, ding):
    if not config.DEFAULT_BOOK.is_file():
        pytest.skip("default book not in ~/biblio")
    w = MainWindow()
    w.resize(1500, 900)
    w.open_book(config.DEFAULT_BOOK)
    w.show()
    w.viewer.dictionary = ding
    w.viewer.text_layer._pages[20] = [
        Word("einem", (20, 70, 60, 82), 0), Word("Leibe", (64, 70, 104, 82), 0),
    ]
    w.viewer.go_to(20)
    return w


def test_right_click_offers_the_word_and_adds_it(window):
    viewer = window.viewer
    rect = viewer.word_rect_in_viewport(20, 1)
    menu = viewer.context_menu(QPointF(rect.center()))
    texts = [act.text() for act in menu.actions()]
    assert texts[0] == "Add “Leib” to Glossary"
    assert texts[-1] == "Copy"

    menu.actions()[0].trigger()
    assert window.side_pane.currentWidget() is window.glossary
    assert window.glossary.model.terms == [Term("Leib", "", 20)]  # notes are yours to write
    saved = config.glossary_path(config.DEFAULT_BOOK).read_text(encoding="utf-8")
    assert "## Leib\n<!-- from p. 21 -->" in saved
    assert window.glossary.notes_label.text() == "Notes on Leib"

    window.add_to_glossary(Term("Leib", "other", 3))  # already there
    assert len(window.glossary.model.terms) == 1


def test_selected_phrase_can_be_added(window):
    viewer = window.viewer
    viewer._anchor = (20, 30, 76)
    viewer._focus = (20, 80, 76)
    texts = [act.text() for act in viewer.context_menu(QPointF(5, 5)).actions()]
    assert "Add “einem Leibe” to Glossary" in texts


def test_glossary_is_per_book_and_remembers_where_terms_were_found(window, tmp_path):
    window.add_to_glossary(Term("Leib", page=40))
    panel = window.glossary
    menu = panel.context_menu(panel.proxy.index(0, 0))
    assert menu.actions()[0].text() == "Go to Where It Was Found (p. 41)"
    menu.actions()[0].trigger()
    assert window.viewer.current_page == 40

    other = tmp_path / "other.pdf"
    other.symlink_to(config.DEFAULT_BOOK)
    window.open_book(other)
    assert window.glossary.model.terms == []
