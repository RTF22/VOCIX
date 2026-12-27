from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from vocix import i18n
from vocix.config import Config
from vocix.main import VocixApp
from vocix.ui.tray import TrayApp


def test_tray_calls_open_settings_callback():
    on_open = MagicMock()
    tray = TrayApp.__new__(TrayApp)
    tray._on_open_settings = on_open
    tray._invoke_open_settings()
    on_open.assert_called_once()


def test_tray_invoke_settings_handles_missing_callback():
    tray = TrayApp.__new__(TrayApp)
    tray._on_open_settings = None
    # Sollte nicht crashen
    tray._invoke_open_settings()


@pytest.fixture
def tray_and_app(tmp_path, monkeypatch):
    """Echtes Tray an der App-Config, wie nach dem Start."""
    monkeypatch.setattr("vocix.config.STATE_FILE", tmp_path / "state.json")
    previous = i18n.get_language()
    i18n.set_language("de")
    app = VocixApp.__new__(VocixApp)
    app._config = Config(language="de", whisper_model="small", whisper_acceleration="auto")
    app._overlay = MagicMock()
    app._reload_stt = MagicMock()
    app._tray = TrayApp(
        current_mode="clean", on_mode_change=MagicMock(), on_quit=MagicMock(), config=app._config,
        on_language_change=app._set_language, on_translate_toggle=app._set_translate,
        on_whisper_model_change=app._set_whisper_model,
    )
    yield app._tray, app
    i18n.set_language(previous)


def _checked(tray, submenu_key) -> list[str]:
    [entry] = [item for item in tray._build_menu().items if item.text == i18n.t(submenu_key)]
    return [item.text for item in entry.submenu.items if item.checked]


def test_language_can_be_switched_back_after_change_in_dialog(tray_and_app):
    tray, app = tray_and_app
    app.apply_settings(replace(app._config, language="en"))

    tray._switch_language("de")

    assert app._config.language == "de"


def test_translate_toggle_follows_change_in_dialog(tray_and_app):
    tray, app = tray_and_app
    app.apply_settings(replace(app._config, translate_to_english=True))

    tray._toggle_translate()

    assert app._config.translate_to_english is False


def test_menu_marks_the_loaded_model(tray_and_app):
    tray, app = tray_and_app
    assert _checked(tray, "tray.whisper_model") == ["small"]
    app._config.whisper_model = "medium"  # so schreibt _reload_stt nach dem Laden
    assert _checked(tray, "tray.whisper_model") == ["medium"]
    app._config.whisper_acceleration = "cpu"
    assert _checked(tray, "tray.whisper_acceleration") == ["CPU"]
