"""Tests für Config — Persistenz des translate_to_english-Flags."""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from vocix import config as config_module
from vocix.config import windows_ui_language  # vor dem Ersetzen in conftest.py


@pytest.fixture
def isolated_state(monkeypatch, tmp_path):
    state_file = tmp_path / "state.json"
    monkeypatch.setattr(config_module, "STATE_FILE", state_file)
    return state_file


def test_translate_default_is_false():
    cfg = config_module.Config()
    assert cfg.translate_to_english is False


def test_update_from_copies_all_fields_in_place():
    target = config_module.Config(language="de", whisper_model="small")
    source = config_module.Config(
        language="en",
        whisper_model="medium",
        hotkey_record="f9",
        clipboard_delay=0.5,
        log_level="DEBUG",
    )
    source.llm = {"default": "openai", "providers": {"openai": {"validated": True}}}

    before_id = id(target)
    target.update_from(source)

    assert id(target) == before_id  # gleiche Instanz — Referenzen bleiben gültig
    assert target.language == "en"
    assert target.whisper_model == "medium"
    assert target.hotkey_record == "f9"
    assert target.clipboard_delay == pytest.approx(0.5)
    assert target.log_level == "DEBUG"
    assert target.llm == {"default": "openai", "providers": {"openai": {"validated": True}}}


def test_rdp_delays_end_with_rdp_mode():
    cfg = config_module.Config(rdp_mode=True)
    assert (cfg.effective_clipboard_delay, cfg.effective_paste_delay) == (0.2, 0.4)

    cfg.update_from(replace(cfg, rdp_mode=False))

    assert (cfg.effective_clipboard_delay, cfg.effective_paste_delay) == (0.05, 0.1)


def test_longer_own_delays_are_kept_in_rdp_mode():
    cfg = config_module.Config(rdp_mode=True, clipboard_delay=0.5, paste_delay=0.8)
    assert (cfg.effective_clipboard_delay, cfg.effective_paste_delay) == (0.5, 0.8)


def test_rdp_delays_saved_by_older_versions_are_dropped(isolated_state, tmp_path):
    """Bis 1.5.2 standen die RDP-Mindestwerte in den Feldern des Nutzers."""
    isolated_state.write_text(json.dumps({"rdp_mode": True, "clipboard_delay": 0.2, "paste_delay": 0.4}))
    cfg = config_module.Config.load(env_file=tmp_path / "keine.env")
    assert (cfg.clipboard_delay, cfg.paste_delay) == (0.05, 0.1)


def test_input_language_survives_restart(isolated_state, tmp_path, monkeypatch):
    """Bis 1.5.2 schrieb der Dialog „fr“ in `language`, beim Start fiel es weg."""
    monkeypatch.delenv("VOCIX_LANGUAGE", raising=False)
    monkeypatch.delenv("VOCIX_WHISPER_LANGUAGE", raising=False)
    isolated_state.write_text(json.dumps({"language": "fr", "whisper_language_override": ""}))
    cfg = config_module.Config.load(env_file=tmp_path / "keine.env")
    assert (cfg.language, cfg.whisper_language) == ("de", "fr")
    # Dauerhaft übernommen: Ein Sprachwechsel im Tray darf sie nicht löschen
    saved = json.loads(isolated_state.read_text())
    isolated_state.write_text(json.dumps({**saved, "language": "en"}))
    cfg = config_module.Config.load(env_file=tmp_path / "keine.env")
    assert (cfg.language, cfg.whisper_language) == ("en", "fr")


def test_save_and_load_translate_flag(isolated_state):
    config_module.save_state({"translate_to_english": True})

    state = config_module.load_state()
    assert state["translate_to_english"] is True


def test_config_load_reads_translate_flag_from_state(isolated_state, tmp_path, monkeypatch):
    isolated_state.parent.mkdir(parents=True, exist_ok=True)
    isolated_state.write_text(
        json.dumps({"translate_to_english": True}), encoding="utf-8"
    )

    cfg = config_module.Config.load(env_file=tmp_path / "does-not-exist.env")
    assert cfg.translate_to_english is True


def test_config_load_defaults_when_flag_missing(isolated_state, tmp_path):
    isolated_state.parent.mkdir(parents=True, exist_ok=True)
    isolated_state.write_text(json.dumps({"language": "de"}), encoding="utf-8")

    cfg = config_module.Config.load(env_file=tmp_path / "does-not-exist.env")
    assert cfg.translate_to_english is False


# ---- Startsprache -------------------------------------------------------

@pytest.fixture
def load(monkeypatch, tmp_path):
    """Startet mit leerer .env auf einem Windows in der angegebenen Sprache."""
    folder = tmp_path / "VOCIX"
    monkeypatch.setattr(config_module, "STATE_FILE", folder / "state.json")
    monkeypatch.delenv("VOCIX_LANGUAGE", raising=False)

    def run(windows):
        monkeypatch.setattr(config_module, "windows_ui_language", lambda: windows)
        return config_module.Config.load(tmp_path / "keine.env")

    def write(name, text):
        folder.mkdir(exist_ok=True)
        (folder / name).write_text(text)

    run.write = write
    run.saved_state = config_module.load_state
    return run


@pytest.mark.parametrize("windows", ["de", "en"])
def test_new_user_gets_the_windows_language(load, windows):
    assert load(windows=windows).language == windows
    assert load.saved_state()["language"] == windows


@pytest.mark.parametrize("trace", ["history.json", "stats.json", "snippets.json", "state.json"])
def test_existing_user_keeps_german(load, trace):
    """Bis 1.5.3 war Deutsch voreingestellt, und wer es nie umgestellt hat, hat
    keine gespeicherte Sprache."""
    load.write(trace, "{}")
    assert load(windows="en").language == "de"
    assert load.saved_state()["language"] == "de"


def test_language_stays_when_windows_changes(load):
    load(windows="en")
    assert load(windows="de").language == "en"


def test_language_from_env_wins_and_is_not_saved(load, monkeypatch):
    monkeypatch.setenv("VOCIX_LANGUAGE", "de")
    assert load(windows="en").language == "de"
    assert "language" not in load.saved_state()


def test_empty_language_in_env_counts_as_unset(load, monkeypatch):
    monkeypatch.setenv("VOCIX_LANGUAGE", "")
    assert load(windows="en").language == "en"


@pytest.mark.parametrize("language_id, expected", [
    (0x0407, "de"), (0x0C07, "de"), (0x0807, "de"),  # Deutschland, Österreich, Schweiz
    (0x0409, "en"), (0x040C, "en"), (0, "en"),
])
def test_windows_language(monkeypatch, language_id, expected):
    monkeypatch.setattr("ctypes.windll.kernel32.GetUserDefaultUILanguage", lambda: language_id)
    assert windows_ui_language() == expected
