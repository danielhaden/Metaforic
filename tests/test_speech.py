import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QElapsedTimer, QRect

from metaforic import config
from metaforic.dictionary import Entry, Result
from metaforic.lookup_card import LookupCard, spoken_forms
from metaforic.speech import DEFAULT_VOICE, Speaker, cache_file, piper_installed, unavailable_reason

REAL_VOICES = Path.home() / "Library" / "Application Support" / "Metaforic" / "voices"


def test_card_offers_the_word_and_its_dictionary_form():
    found = Result("aufzusteigen", "aufsteigen", "form", [Entry("aufsteigen", "to rise", [])])
    assert spoken_forms(found, "aufzusteigen.") == ["aufzusteigen", "aufsteigen"]
    exact = Result("Ebene", "Ebene", "exact", [])
    assert spoken_forms(exact, "Ebene,") == ["Ebene"]
    compound = Result("Grundgebilden", "gebilde", "compound", [])
    assert spoken_forms(compound, "Grundgebilden") == ["Grundgebilden"]  # not a fragment
    assert spoken_forms(None, "„Tatsachenwelt“") == ["Tatsachenwelt"]


def test_card_shows_speak_buttons_only_when_speech_works(app):
    from PySide6.QtWidgets import QPushButton, QWidget
    host = QWidget()
    host.resize(600, 400)
    card = LookupCard(host)
    result = Result("aufzusteigen", "aufsteigen", "form", [Entry("aufsteigen", "to rise", [])])
    card.show_for(result, "aufzusteigen", QRect(10, 10, 60, 14))
    assert card.findChildren(QPushButton) == []
    card.can_speak = True
    said = []
    card.speak_requested.connect(said.append)
    card.show_for(result, "aufzusteigen", QRect(10, 10, 60, 14))
    app.processEvents()
    buttons = [b for b in card.findChildren(QPushButton) if not b.isHidden()]
    assert [b.text() for b in buttons] == ["aufzusteigen", "aufsteigen"]
    assert not buttons[0].icon().isNull()
    buttons[1].click()
    assert said == ["aufsteigen"]


def test_speech_says_why_it_cant_speak():
    # Tests keep their own empty data folder, so there's no voice.
    if piper_installed():
        assert str(config.voices_dir()) in unavailable_reason()
    else:
        assert "Piper" in unavailable_reason()


@pytest.mark.speech
def test_a_real_voice_speaks_and_caches_a_word(app):
    model = REAL_VOICES / f"{DEFAULT_VOICE}.onnx"
    if not piper_installed() or not model.is_file():
        pytest.skip("Piper or its voice isn't installed")
    config.voices_dir().mkdir(parents=True)
    for suffix in (".onnx", ".onnx.json"):
        (config.voices_dir() / f"{DEFAULT_VOICE}{suffix}").symlink_to(
            REAL_VOICES / f"{DEFAULT_VOICE}{suffix}")
    speaker = Speaker()
    assert speaker.available()
    speaker.say("Anordnung")
    wav = cache_file(config.speech_cache_dir(), config.voices_dir() / f"{DEFAULT_VOICE}.onnx",
                     "Anordnung")
    timer = QElapsedTimer()
    timer.start()
    while not wav.is_file() and timer.elapsed() < 15000:
        app.processEvents()
    speaker.close()
    assert wav.is_file() and wav.stat().st_size > 10000


def test_p_says_the_word_on_a_showing_card(app):
    from PySide6.QtWidgets import QApplication
    from metaforic.main_window import MainWindow
    window = MainWindow()
    window.show()
    said = []
    window.speaker.say = said.append
    card = window.viewer.card
    card.can_speak = True
    assert not window.say_action.isEnabled()  # P types as usual
    result = Result("aufzusteigen", "aufsteigen", "form", [])
    card.show_for(result, "aufzusteigen", QRect(10, 10, 60, 14))
    assert window.say_action.isEnabled()
    assert window.say_action.shortcut().toString() == "P"
    window.say_action.trigger()
    assert said == ["aufzusteigen"]
    card.hide()
    assert not window.say_action.isEnabled()
