import gzip

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtTest import QTest

from metaforic import config
from metaforic.dictionary import Dictionary, build, clean_word, headword_keys
from metaforic.main_window import MainWindow
from metaforic.ocr import Word

DING = """\
# Version: test
Befehlsebene {f}; Ebene {f}; Rang {m} [mil.] :: echelon
Ebene {f}; flaches Land [geogr.] | Ebenen {pl} :: plain | plains
Ebene {f} [math.] :: plane
jdn. beschäftigen {vt} | beschäftigend | beschäftigt :: to occupy sb. | occupying | occupied
gegenseitig; wechselseitig {adj} :: mutual
Gebilde {n} | Gebilde {pl} :: construct | constructs
aufsteigen {vi} | aufsteigend | aufgestiegen :: to rise | rising | risen
Leib {m} [poet.] | Leiber {pl} :: body | bodies
"""


@pytest.fixture
def ding(tmp_path):
    source = tmp_path / "de-en.txt.gz"
    with gzip.open(source, "wt", encoding="utf-8") as f:
        f.write(DING)
    index = tmp_path / "de-en.sqlite"
    assert build(source, index) == 8
    assert Dictionary.is_current(index)
    return Dictionary(index)


def test_clean_word_strips_quotes_punctuation_and_footnotes():
    assert clean_word("„selbstverständlich“") == "selbstverständlich"
    assert clean_word("lassen¹).") == "lassen"
    assert clean_word("Grundgebilden.") == "Grundgebilden"


def test_headword_keys_skip_object_placeholders_and_phrases():
    assert headword_keys("jdn. beschäftigen {vt}") == [("beschäftigen", 0)]
    assert headword_keys("Ebene {f}; flaches Land [geogr.]") == [("ebene", 0)]


def test_headword_entries_rank_before_synonyms(ding):
    result = ding.lookup("Ebene")
    assert result.how == "exact"
    assert [e.english for e in result.entries] == ["plain", "plane", "echelon"]
    assert result.entries[1].fields == ["math."]


def test_listed_forms_and_inflections_find_their_entry(ding):
    assert ding.lookup("beschäftigt").entries[0].english == "to occupy sb."
    result = ding.lookup("gegenseitigen")
    assert (result.how, result.found) == ("form", "gegenseitig")
    assert ding.lookup("Leibe").entries[0].english == "body"


def test_zu_infinitive_and_compounds(ding):
    result = ding.lookup("aufzusteigen.")
    assert (result.how, result.found) == ("form", "aufsteigen")
    result = ding.lookup("Grundgebilden.")
    assert (result.how, result.found) == ("compound", "gebilde")
    assert ding.lookup("Xylophonistin") is None


def line(index, top, x0, *texts):
    words, x = [], x0
    for text in texts:
        words.append(Word(text, (x, top, x + 40, top + 12), index))
        x += 44
    return words


PAGE = line(0, 70, 20, "Die", "gegen-") + line(1, 84, 20, "seitigen", "Ebene.")


@pytest.fixture
def window(app, ding):
    if not config.DEFAULT_BOOK.is_file():
        pytest.skip("default book not in ~/biblio")
    w = MainWindow()
    w.resize(1500, 900)
    w.open_book(config.DEFAULT_BOOK)
    w.show()
    QTest.qWaitForWindowExposed(w)
    w.viewer.dictionary = ding
    w.viewer.text_layer._pages[20] = PAGE
    w.viewer.go_to(20)
    return w


def pos_of(viewer, page, x, y):
    rect = viewer.page_rects()[page]
    size = viewer.document.pagePointSize(page)
    return QPointF(rect.left() + x / size.width() * rect.width(),
                   rect.top() + y / size.height() * rect.height()) - QPointF(viewer.scroll_offset())


def test_hovering_rejoins_words_hyphenated_across_lines(window):
    viewer = window.viewer
    assert viewer.lookup_word(20, 1) == "gegenseitigen"
    assert viewer.lookup_word(20, 2) == "gegenseitigen"
    assert viewer.lookup_word(20, 3) == "Ebene."


def test_resting_on_a_word_shows_its_card(window):
    viewer = window.viewer
    pos = pos_of(viewer, 20, 84, 90)  # on "Ebene."
    QTest.mouseMove(viewer.viewport(), pos.toPoint())
    assert viewer.word_at(pos) == (20, 3)
    assert not viewer.card.isVisible()  # not yet: the pointer has to rest
    QTest.qWait(700)
    assert viewer.card.isVisible()
    assert "plane" in viewer.card.label.text()
    assert viewer.card.geometry().top() > viewer.word_rect_in_viewport(20, 3).bottom()

    # Moving off the words hides it again.
    QTest.mouseMove(viewer.viewport(), pos_of(viewer, 20, 300, 300).toPoint())
    assert not viewer.card.isVisible()
