"""Saying German words aloud with Piper, a neural voice that runs offline.

Piper (piper-tts, GPL) is an optional extra, `pip install -e ".[speech]"`,
and its voices are downloads of their own: a model `<name>.onnx` with its
`<name>.onnx.json`, from huggingface.co/rhasspy/piper-voices, kept in
data_dir()/voices. Neither is part of this repo.

The voice loads once, on a background thread, the first time a word is
spoken. Each word's audio is kept as a WAV file, so saying it again is
instant.
"""

import hashlib
import importlib.util
import threading
import wave
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QUrl, Signal
from PySide6.QtMultimedia import QSoundEffect

from metaforic import config

DEFAULT_VOICE = "de_DE-thorsten-high"


def piper_installed() -> bool:
    return importlib.util.find_spec("piper_tts") is not None


def voice_path(name: str | None = None) -> Path | None:
    """The model for the chosen voice, else the first one installed."""
    folder = config.voices_dir()
    name = name or config.settings().value("speech/voice", DEFAULT_VOICE, type=str)
    chosen = folder / f"{name}.onnx"
    if chosen.is_file():
        return chosen
    installed = sorted(folder.glob("*.onnx")) if folder.is_dir() else []
    return installed[0] if installed else None


def unavailable_reason() -> str:
    """Why words can't be spoken, or "" if they can."""
    if not piper_installed():
        return 'Speech needs Piper: pip install -e ".[speech]"'
    if voice_path() is None:
        return f"Speech needs a Piper voice in {config.voices_dir()}"
    return ""


class _Synthesizer(QThread):
    """Speaks the newest request; an older one still waiting is dropped."""

    spoken = Signal(str, str)  # text, WAV file
    failed = Signal(str)

    def __init__(self, model: Path, cache: Path, parent=None):
        super().__init__(parent)
        self.model, self.cache = model, cache
        self._wanted: str | None = None
        self._stopping = False
        self._wake = threading.Condition()

    def request(self, text: str) -> None:
        with self._wake:
            self._wanted = text
            self._wake.notify()

    def stop(self) -> None:
        with self._wake:
            self._stopping = True
            self._wake.notify()
        self.wait()

    def run(self) -> None:
        try:
            from piper_tts import PiperVoice

            voice = PiperVoice.load(str(self.model))
        except Exception as error:  # a missing or damaged voice
            self.failed.emit(f"Could not load the voice: {error}")
            return
        while True:
            with self._wake:
                while self._wanted is None and not self._stopping:
                    self._wake.wait()
                if self._stopping:
                    return
                text, self._wanted = self._wanted, None
            path = cache_file(self.cache, self.model, text)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                partial = path.with_suffix(".partial")
                with wave.open(str(partial), "wb") as wav:
                    voice.synthesize_wav(text, wav)
                partial.replace(path)
            except Exception as error:
                self.failed.emit(f"Could not say “{text}”: {error}")
                continue
            self.spoken.emit(text, str(path))


def cache_file(cache: Path, model: Path, text: str) -> Path:
    key = hashlib.sha1(f"{model.stem}\n{text}".encode()).hexdigest()
    return cache / model.stem / f"{key}.wav"


class Speaker(QObject):
    """Says words aloud, from the cache when it can."""

    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker: _Synthesizer | None = None
        self._sound = QSoundEffect(self)

    def available(self) -> bool:
        return not unavailable_reason()

    def say(self, text: str) -> None:
        text = " ".join(text.split())
        if not text:
            return
        if reason := unavailable_reason():
            self.status.emit(reason)
            return
        model = voice_path()
        path = cache_file(config.speech_cache_dir(), model, text)
        if path.is_file():
            self._play(str(path))
            return
        if self._worker is None or self._worker.model != model:
            self.close()
            self._worker = _Synthesizer(model, config.speech_cache_dir(), self)
            self._worker.spoken.connect(lambda _, wav: self._play(wav))
            self._worker.failed.connect(self.status)
            self._worker.start()
        self._worker.request(text)

    def close(self) -> None:
        if self._worker is not None:
            self._worker.stop()
            self._worker = None

    def _play(self, wav: str) -> None:
        self._sound.stop()
        self._sound.setSource(QUrl.fromLocalFile(wav))
        self._sound.play()
