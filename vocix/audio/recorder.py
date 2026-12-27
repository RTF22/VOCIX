import logging
import threading
from typing import Callable

import numpy as np
import sounddevice as sd

from vocix.audio import devices
from vocix.config import Config
from vocix.i18n import t

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000  # Whisper kennt nur diese Abtastrate
# Notbremse, falls das Loslassen der Taste nie ankommt (Sperrbildschirm)
MAX_SECONDS = 600


def _rms(audio: np.ndarray) -> float:
    return float(np.sqrt(np.mean(audio**2)))


def _loudest_rms(audio: np.ndarray) -> float:
    """RMS der lautesten 300 ms. Über alles gemittelt gälte ein Diktat mit
    langen Pausen als Stille."""
    block = SAMPLE_RATE // 10
    count = len(audio) // block
    if count < 3:
        return _rms(audio)
    power = np.mean(audio[:count * block].reshape(count, block)**2, axis=1)
    return float(np.sqrt(np.convolve(power, np.full(3, 1 / 3), "valid").max()))


class AudioRecorder:
    """Nimmt Audio vom Mikrofon auf. Thread-safe start/stop.

    `on_limit` läuft in einem eigenen Thread, sobald MAX_SECONDS erreicht sind.
    Bis stop() bleibt die Aufnahme dann stehen.
    """

    def __init__(self, config: Config, on_limit: Callable[[], None] | None = None):
        self._config = config
        self._on_limit = on_limit
        self._frames = 0
        # Gewähltes Mikrofon fehlt, es läuft das Standardmikrofon von Windows
        self.uses_replacement = False
        self._buffer: list[np.ndarray] = []
        self._stream: sd.InputStream | None = None
        self._lock = threading.Lock()
        self._recording = False
        self._current_level = 0.0

    @property
    def is_recording(self) -> bool:
        return self._recording

    @property
    def current_level(self) -> float:
        """RMS-Pegel des letzten Audio-Chunks (0.0..~1.0). Atomare Float-Read,
        kein Lock nötig — Konsumenten dürfen einen leicht veralteten Wert sehen."""
        return self._current_level

    def start(self) -> None:
        with self._lock:
            if self._recording:
                return
            self._buffer.clear()
            self._frames = 0
            self._current_level = 0.0
            name = self._config.input_device
            try:
                self._stream = devices.open_input(
                    name,
                    samplerate=SAMPLE_RATE,
                    channels=self._config.channels,
                    dtype="float32",
                    callback=self._audio_callback,
                )
                self._recording = True
                self.uses_replacement = bool(name) and not devices.is_connected(name)
                logger.info("Recording started")
            except sd.PortAudioError as e:
                logger.error("Microphone unavailable: %s", e)
                raise RuntimeError(t("error.mic_unavailable")) from e

    def stop(self) -> np.ndarray | None:
        """Stoppt die Aufnahme und gibt das Audio als float32 numpy array zurück.
        Gibt None zurück wenn die Aufnahme zu kurz oder zu leise war."""
        with self._lock:
            if not self._recording:
                return None
            # Flag zuerst zurücksetzen, damit der Callback keine neuen Frames
            # mehr in den Buffer schreibt, auch wenn PortAudio noch nachfeuert.
            self._recording = False
            if self._stream is not None:
                try:
                    devices.close_input(self._stream)
                except Exception as e:
                    logger.warning("Stream shutdown error: %s", e)
                finally:
                    self._stream = None

        if not self._buffer:
            logger.warning("Empty audio buffer")
            return None

        audio = np.concatenate(self._buffer, axis=0).flatten()
        duration = len(audio) / SAMPLE_RATE

        if duration < self._config.min_duration:
            logger.warning("Recording too short: %.2fs", duration)
            return None

        level = _loudest_rms(audio)
        if level < self._config.silence_threshold:
            logger.warning("Recording too quiet (loudest RMS=%.4f)", level)
            return None

        logger.info("Recording stopped: %.2fs, loudest RMS=%.4f", duration, level)
        return audio

    def _audio_callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        # PortAudio-Callback läuft in einem fremden Thread und kann nach stop()
        # noch nachfeuern, bevor PortAudio den Callback drainiert. Ohne Guard
        # würden Daten in den Buffer einer bereits beendeten Session fließen.
        limit = MAX_SECONDS * SAMPLE_RATE
        if not self._recording or self._frames >= limit:
            return
        if status:
            logger.warning("Audio status: %s", status)
        self._buffer.append(indata.copy())
        self._current_level = _rms(indata)
        self._frames += len(indata)
        if self._frames >= limit and self._on_limit is not None:
            logger.warning("Recording reached the limit of %d s", MAX_SECONDS)
            threading.Thread(target=self._on_limit, name="RecordLimit", daemon=True).start()
