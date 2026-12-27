"""Aufnahme: Mikrofonwahl, Gerätewechsel, Stille-Erkennung und Höchstdauer.

PortAudio und Windows sind nachgebildet. Wie beim Original kennt PortAudio nur
die Geräte, die bei seiner letzten Initialisierung da waren.
"""
from __future__ import annotations

import threading

import numpy as np
import pytest

from vocix.audio import devices, recorder
from vocix.audio.recorder import SAMPLE_RATE, AudioRecorder
from vocix.config import Config


class FakeAudioSystem:
    PortAudioError = type("PortAudioError", (Exception,), {})

    def __init__(self):
        self.plugged = ["Mikrofon (WM8)"]   # erstes = Windows-Standard
        self.known: list[str] = []
        self.opened: list[str] = []
        self.initialized = 0
        self.streams_running = 0
        self.ready = self.broken = False
        self._initialize()

    # Windows
    def windows_state(self):
        return tuple(self.plugged), self.plugged[0] if self.plugged else None

    # PortAudio
    def _terminate(self):
        assert self.streams_running == 0, "beendet einen laufenden Stream"
        if not self.ready:
            raise self.PortAudioError("PortAudio not initialized")
        self.ready = False

    def _initialize(self):
        if self.broken:
            raise self.PortAudioError("Error initializing PortAudio")
        self.ready = True
        self.initialized += 1
        self.known = list(self.plugged)

    def query_hostapis(self, index):
        return {"devices": list(range(len(self.known) + 1))}

    def query_devices(self, index):
        names = ["Microsoft Soundmapper - Input", *self.known]
        return {"name": names[index], "max_input_channels": 1}

    def InputStream(self, *, device=None, samplerate, callback=None, **_options):
        system = self
        name = self.known[device - 1] if device is not None else (self.known or [None])[0]
        if name not in self.plugged:
            raise self.PortAudioError("Gerät nicht vorhanden")

        class Stream:
            def start(self):
                system.opened.append(name)
                system.streams_running += 1
                self.callback, self.samplerate = callback, samplerate

            def stop(self):
                system.streams_running -= 1

            def close(self):
                pass

        self.stream = Stream()
        return self.stream


@pytest.fixture
def audio(monkeypatch):
    system = FakeAudioSystem()
    monkeypatch.setattr(devices, "sd", system)
    monkeypatch.setattr(recorder, "sd", system, raising=False)
    monkeypatch.setattr(devices, "_windows_state", system.windows_state)
    monkeypatch.setattr(devices, "_known", system.windows_state())
    monkeypatch.setattr(devices, "_open_streams", 0)
    return system


def _speak(audio, seconds: float, level: float) -> None:
    """Liefert Ton in 100-ms-Blöcken, wie PortAudio es über den Callback tut."""
    block = np.full((SAMPLE_RATE // 10, 1), level, dtype=np.float32)
    for _ in range(round(seconds * 10)):
        audio.stream.callback(block, len(block), None, None)


def _record(rec: AudioRecorder, audio, *parts: tuple[float, float]):
    rec.start()
    for seconds, level in parts:
        _speak(audio, seconds, level)
    return rec.stop()


def test_records_at_the_rate_whisper_expects(audio):
    rec = AudioRecorder(Config())
    rec.start()
    assert audio.stream.samplerate == 16000
    rec.stop()


def test_dictation_with_long_pause_is_kept(audio):
    """5 s Sprache in 30 s Aufnahme liegen im Mittel unter der Schwelle."""
    recorded = _record(AudioRecorder(Config()), audio, (5, 0.02), (25, 0.0005))
    assert recorded is not None and len(recorded) == 30 * SAMPLE_RATE


@pytest.mark.parametrize("parts", [
    [(3, 0.004)],
    [(1, 0.0005), (0.1, 0.012), (1, 0.0005)],  # Tastenklick
    [(0.2, 0.5)],                              # kürzer als die Mindestdauer
], ids=["leise", "klick", "kurz"])
def test_recording_without_speech_is_dropped(audio, parts):
    assert _record(AudioRecorder(Config()), audio, *parts) is None


def test_recording_ends_at_the_limit(audio, monkeypatch):
    monkeypatch.setattr(recorder, "MAX_SECONDS", 2)
    reached = []
    done = threading.Event()

    def on_limit():
        reached.append(threading.current_thread())
        done.set()

    rec = AudioRecorder(Config(), on_limit=on_limit)
    rec.start()
    _speak(audio, 3, 0.1)
    assert done.wait(2)
    # Der Callback gehört PortAudio, dort ließe sich der Stream nicht schließen
    assert reached != [threading.current_thread()] and len(reached) == 1
    assert len(rec.stop()) == 2 * SAMPLE_RATE

    done.clear()
    assert len(_record(rec, audio, (1, 0.1))) == SAMPLE_RATE  # nächste beginnt bei null
    assert not done.is_set()


def test_headset_plugged_in_later_is_used(audio):
    rec = AudioRecorder(Config())
    _record(rec, audio, (1, 0.1))
    audio.plugged.insert(0, "Kopfhörer (Headset)")
    _record(rec, audio, (1, 0.1))
    assert audio.opened == ["Mikrofon (WM8)", "Kopfhörer (Headset)"]


def test_device_list_is_only_read_again_after_a_change(audio):
    rec = AudioRecorder(Config())
    for _ in range(3):
        _record(rec, audio, (1, 0.1))
    assert audio.initialized == 1


def test_unplugged_microphone_falls_back_to_the_next(audio):
    audio.plugged.append("Mikrofon (Kamera)")
    rec = AudioRecorder(Config())
    _record(rec, audio, (1, 0.1))
    audio.plugged.remove("Mikrofon (WM8)")
    _record(rec, audio, (1, 0.1))
    assert audio.opened == ["Mikrofon (WM8)", "Mikrofon (Kamera)"]


def test_device_list_is_read_again_after_an_error(audio, monkeypatch):
    """Windows meldet denselben Stand, PortAudio kann das Gerät aber nicht öffnen."""
    audio.known = ["Mikrofon (alt)"]
    _record(AudioRecorder(Config()), audio, (1, 0.1))
    assert audio.opened == ["Mikrofon (WM8)"]


def test_no_microphone_is_reported(audio):
    audio.plugged.clear()
    rec = AudioRecorder(Config())
    with pytest.raises(RuntimeError):
        rec.start()
    assert not rec.is_recording
    audio.plugged.append("Mikrofon (WM8)")
    assert _record(rec, audio, (1, 0.1)) is not None


def test_running_stream_survives_a_device_change(audio):
    """Das Wake-Word hört dauerhaft mit, ein Neustart von PortAudio risse es ab."""
    listening, _found = devices.open_input("", samplerate=SAMPLE_RATE)
    assert not devices.needs_reload()
    audio.plugged.append("Mikrofon (Kamera)")
    rec = AudioRecorder(Config(input_device="Mikrofon (Kamera)"))
    rec.start()
    assert not devices.needs_reload()  # erst nach der Aufnahme
    assert rec.uses_replacement        # PortAudio kennt die Kamera noch nicht
    _speak(audio, 1, 0.1)
    rec.stop()
    assert audio.initialized == 1

    assert devices.needs_reload()  # jetzt soll das Wake-Word Platz machen
    devices.close_input(listening)
    _record(rec, audio, (1, 0.1))
    assert audio.initialized == 2
    assert audio.opened[-1] == "Mikrofon (Kamera)" and not rec.uses_replacement


def test_recovers_when_the_audio_service_was_down(audio):
    audio.broken = True
    audio.plugged.append("Mikrofon (Kamera)")
    rec = AudioRecorder(Config())
    for _ in range(2):
        with pytest.raises(RuntimeError):
            rec.start()
    audio.broken = False
    assert _record(rec, audio, (1, 0.1)) is not None


def test_selected_microphone_is_used(audio):
    audio.plugged.append("Mikrofon (Kamera)")
    config = Config()
    rec = AudioRecorder(config)
    config.input_device = "Mikrofon (Kamera)"  # Änderung im Dialog wirkt sofort
    _record(rec, audio, (1, 0.1))
    assert audio.opened == ["Mikrofon (Kamera)"]
    assert not rec.uses_replacement


def test_missing_selected_microphone_uses_windows_default(audio):
    rec = AudioRecorder(Config(input_device="Mikrofon (Kamera)"))
    rec.start()
    assert audio.opened == ["Mikrofon (WM8)"]
    assert rec.uses_replacement
    rec.stop()


@pytest.mark.skipif(devices.sys.platform != "win32", reason="Windows")
def test_names_match_portaudio():
    """Echte Geräte: Jeder Name aus der Auswahl lässt sich PortAudio zuordnen."""
    for name in devices.names():
        assert devices._find(name) is not None, name
