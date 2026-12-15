import gzip

import pytest
from PySide6.QtCore import QPointF, Qt

from metaforic import config
from metaforic.dictionary import Dictionary, build
from metaforic.glossary import ENGLISH, GERMAN, GlossaryModel, Term, format_glossary, parse_glossary
from metaforic.main_window import MainWindow
from metaforic.ocr import Word


def test_file_round_trips_and_flattens_tabs():
    terms = [Term("Leib", "body", 20, "pg"), Term("gegenseitig", "mutual\tor\nreciprocal"),
             Term("Ebene")]
    text = format_glossary(terms)
    assert text.splitlines()[0] == "German\tEnglish\tPage\tBook"
    assert text.splitlines()[1] == "Leib\tbody\t21\tpg"
    assert parse_glossary(text) == [
        Term("Leib", "body", 20, "pg"), Term("gegenseitig", "mutual or reciprocal"),
        Term("Ebene", "", None),
    ]


def test_older_glossaries_without_a_book_column_still_read():
    assert parse_glossary("German\tEnglish\tPage\nLeib\tbody\t21\n") == [Term("Leib", "body", 20)]


def test_model_saves_each_edit_and_skips_duplicates(app, tmp_path):
    path = tmp_path / "book.tsv"
    model = GlossaryModel()
    model.load(path)
    row, new = model.add(Term("Leib", "body", 20))
    assert new and path.read_text(encoding="utf-8").endswith("Leib\tbody\t21\t\n")
    assert model.add(Term("leib", "corpse")) == (row, False)

    model.setData(model.index(row, ENGLISH), "living body")
    model.setData(model.index(row, GERMAN), "Leib  (m)")
    assert parse_glossary(path.read_text(encoding="utf-8")) == [Term("Leib (m)", "living body", 20)]
    assert model.flags(model.index(row, 2)) & Qt.ItemFlag.ItemIsEditable == Qt.ItemFlag.NoItemFlags

    model.remove_rows([row])
    assert parse_glossary(path.read_text(encoding="utf-8")) == []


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
    assert window.glossary.model.terms == [Term("Leib", "body", 20)]
    saved = config.glossary_path(config.DEFAULT_BOOK).read_text(encoding="utf-8")
    assert "Leib\tbody\t21" in saved

    window.add_to_glossary(Term("Leib", "other", 3))  # already there
    assert len(window.glossary.model.terms) == 1


def test_selected_phrase_can_be_added(window):
    viewer = window.viewer
    viewer._anchor = (20, 30, 76)
    viewer._focus = (20, 80, 76)
    texts = [act.text() for act in viewer.context_menu(QPointF(5, 5)).actions()]
    assert "Add “einem Leibe” to Glossary" in texts


def test_glossary_is_per_book_and_page_cells_jump(window, tmp_path):
    window.add_to_glossary(Term("Leib", "body", 40))
    panel = window.glossary
    index = panel.proxy.mapFromSource(panel.model.index(0, 2))
    panel.table.doubleClicked.emit(index)
    assert window.viewer.current_page == 40

    other = tmp_path / "other.pdf"
    other.symlink_to(config.DEFAULT_BOOK)
    window.open_book(other)
    assert window.glossary.model.terms == []
