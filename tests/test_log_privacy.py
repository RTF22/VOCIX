"""Mit Standardeinstellungen stehen keine diktierten Inhalte im Log."""
from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from tests.test_dictation_not_lost import app  # noqa: F401  (Fixture)
from vocix.stt import whisper_stt

SPOKEN = "Mein Kontostand ist geheim."


@pytest.fixture
def dictate(app, monkeypatch, tmp_path):  # noqa: F811
    """Diktat durch die ganze App, mit echter WhisperSTT um ein Modell-Double."""
    model = MagicMock()
    model.transcribe.side_effect = lambda *_a, **_kw: (
        iter([SimpleNamespace(text=SPOKEN)]), SimpleNamespace(language="de", language_probability=0.9))
    monkeypatch.setattr(whisper_stt, "WhisperModel", lambda *_a, **_kw: model)
    app._config.whisper_model_dir = str(tmp_path)
    app._config.whisper_acceleration = "cpu"
    app._stt = whisper_stt.WhisperSTT(app._config)
    return lambda: app._process_pipeline("clean")


def test_info_log_contains_no_dictated_text(dictate, app, caplog):  # noqa: F811
    with caplog.at_level(logging.INFO):
        dictate()
    app._injector.inject.assert_called_once_with(SPOKEN)
    assert "Kontostand" not in caplog.text
    assert f"{len(SPOKEN)} chars" in caplog.text  # zur Fehlersuche genügt die Länge


def test_debug_log_shows_the_text(dictate, caplog):
    with caplog.at_level(logging.DEBUG):
        dictate()
    assert SPOKEN in caplog.text
