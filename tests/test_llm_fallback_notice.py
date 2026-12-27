"""Der Hinweis auf einen LLM-Fallback muss nach dem Einfügen sichtbar bleiben."""
from __future__ import annotations

import threading
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from vocix import i18n
from vocix.config import Config
from vocix.main import VocixApp
from vocix.processing.business import BusinessProcessor
from vocix.processing.clean import CleanProcessor
from vocix.processing.latex import LatexProcessor
from vocix.processing.providers import ModelNotFoundError, ProviderError
from vocix.processing.rage import RageProcessor


@pytest.fixture(params=["de", "en"])
def lang(request):
    previous = i18n.get_language()
    i18n.set_language(request.param)
    yield request.param
    i18n.set_language(previous)


@pytest.fixture
def app():
    app = VocixApp.__new__(VocixApp)
    app._config = Config()
    app._overlay = MagicMock()
    app._tray = MagicMock()
    app._recorder = MagicMock()
    app._recorder.stop.return_value = np.zeros(16000, dtype=np.float32)
    app._stt = MagicMock()
    app._stt.transcribe.return_value = "das ist gut"
    app._snippets = MagicMock()
    app._snippets.expand.side_effect = lambda text: text
    app._injector = MagicMock()
    app._history = MagicMock()
    app._stats = MagicMock()
    app._state_lock = threading.Lock()
    app._processing = True
    app._processors = {
        "clean": CleanProcessor(),
        "business": BusinessProcessor(app._config),
        "rage": RageProcessor(app._config),
        "latex": LatexProcessor(app._config),
    }
    app._wire_llm_fallback()
    return app


def _dictate(app, mode, provider):
    with patch("vocix.processing.llm_backed.build_provider", return_value=provider):
        app._process_pipeline(mode)
    return app._overlay.show_temporary.call_args_list


@pytest.mark.parametrize("mode,name", [("business", "Business"), ("rage", "Rage"), ("latex", "LaTeX")])
def test_missing_model_is_last_message(app, lang, mode, name):
    provider = MagicMock()
    provider.complete.side_effect = ModelNotFoundError("claude-weg")

    text, status = _dictate(app, mode, provider)[-1].args

    phrase, hint = {
        "de": ("Modell nicht mehr verfügbar", "Einstellungen"),
        "en": ("Model no longer available", "Settings"),
    }[lang]
    assert phrase in text and hint in text
    assert "claude-weg" in text and name in text
    assert status == "error"
    app._injector.inject.assert_called_once()


def test_other_provider_error_keeps_general_notice(app, lang):
    provider = MagicMock()
    provider.complete.side_effect = ProviderError("network down")

    calls = _dictate(app, "business", provider)

    assert calls[-1].args == (i18n.t("provider.fallback.toast", mode="Business"), "error")


def test_notice_does_not_stick_to_next_dictation(app, lang):
    provider = MagicMock()
    provider.complete.side_effect = [ModelNotFoundError("claude-weg"), "Sehr gut."]
    _dictate(app, "business", provider)

    calls = _dictate(app, "business", provider)

    assert calls[-1].args == (i18n.t("overlay.inserted"), "done")
