import tkinter as tk
from dataclasses import replace

import pytest

from vocix.config import Config
from vocix.i18n import t
from vocix.ui.settings import SettingsDialog


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("Kein Display verfuegbar")
    r.withdraw()
    yield r
    r.destroy()


@pytest.fixture
def base_config():
    return Config(language="de", whisper_model="small", whisper_acceleration="auto")


def test_dialog_opens_with_four_tabs(root, base_config):
    dlg = SettingsDialog(root, config=base_config, on_apply=lambda c: None)
    assert dlg.notebook is not None
    # Basics, KI-Provider, Erweitert, Expert
    assert len(dlg.notebook.tabs()) == 4
    dlg.destroy()


def test_dialog_cancel_calls_no_apply(root, base_config):
    called = {"n": 0}
    dlg = SettingsDialog(root, config=base_config, on_apply=lambda c: called.update(n=called["n"] + 1))
    dlg._on_cancel()
    assert called["n"] == 0


def test_dialog_save_calls_callback_with_config_copy(root, base_config):
    received = []
    dlg = SettingsDialog(root, config=base_config,
                         on_apply=lambda c: received.append(c) or None)
    dlg._on_save()
    assert len(received) == 1
    assert received[0] is not base_config
    assert received[0].language == "de"
    dlg.destroy()


def test_basics_initial_values_match_config(root):
    cfg = Config(language="en", whisper_model="medium", whisper_acceleration="cpu",
                 default_mode="clean", anthropic_api_key="")
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: None)
    assert dlg._var_input_lang.get() == "en"
    assert dlg._var_whisper_model.get() == "medium"
    assert dlg._var_acceleration.get() == "cpu"
    dlg.destroy()


def test_basics_default_mode_only_clean_when_no_valid_key(root):
    cfg = Config(anthropic_api_key="")
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: None)
    values = dlg._mode_combo["values"]
    assert tuple(values) == ("clean",)
    dlg.destroy()


def test_basics_changing_input_lang_updates_draft(root):
    cfg = Config(language="de")
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: None)
    dlg._var_input_lang.set("en")
    dlg._on_input_lang_changed()
    assert dlg._draft.language == "en"
    dlg.destroy()


def test_advanced_rdp_toggle_disables_delays(root):
    cfg = Config(language="de", rdp_mode=False)
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: None)
    dlg._var_rdp.set(True)
    dlg._on_rdp_changed()
    assert "disabled" in dlg._clipboard_spin.state()
    dlg.destroy()


def test_advanced_silence_threshold_round_trip(root):
    cfg = Config(language="de")
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: None)
    dlg._var_silence.set(0.05)
    setattr(dlg._draft, "silence_threshold", float(dlg._var_silence.get()))
    assert dlg._draft.silence_threshold == pytest.approx(0.05)
    dlg.destroy()


def test_api_key_masked_display_for_saved_key(root):
    cfg = Config(language="de", anthropic_api_key="sk-ant-abcdefghijklmnopqrstuvwxyz1234")
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: None)
    assert dlg._displayed_api_key() == "sk-ant-…1234"
    dlg.destroy()


def test_llm_anthropic_test_marks_validated_in_draft_not_state(root, tmp_path, monkeypatch):
    """Provider-Test schreibt das Ergebnis in den Draft, NICHT sofort nach
    state.json — erst Speichern persistiert (überlebt Abbrechen)."""
    state_file = tmp_path / "state.json"
    state_file.write_text("{}")
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)
    cfg = Config(language="de")
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: None)
    dlg._var_llm_anth_key.set("sk-ant-test-XYZ")
    monkeypatch.setattr("vocix.ui.settings._ping_anthropic",
                        lambda key, model, timeout: (True, ""))
    dlg._on_llm_test("anthropic")
    import json
    # state.json bleibt unangetastet
    assert json.loads(state_file.read_text()) == {}
    # Ergebnis + getestete Feldwerte stehen im Draft
    anth = dlg._draft.llm["providers"]["anthropic"]
    assert anth["validated"] is True
    assert anth["api_key"] == "sk-ant-test-XYZ"
    dlg.destroy()


def test_expert_factory_reset_clears_state(root, tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    state_file.write_text('{"language": "en"}')
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)
    cfg = Config(language="de")
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: None)
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **k: True)
    monkeypatch.setattr("tkinter.messagebox.showinfo", lambda *a, **k: None)
    dlg._on_factory_reset()
    import json
    assert json.loads(state_file.read_text()) == {}


def test_duplicate_hotkey_blocks_save(root):
    received = []
    cfg = Config(language="de")
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: received.append(c))
    dlg._hotkey_vars["hotkey_record"].set("f9")
    dlg._hotkey_vars["hotkey_mode_a"].set("f9")
    dlg._on_save()
    assert received == []
    assert dlg._error_var.get() != ""
    dlg.destroy()


def test_ptt_combo_blocks_save(root):
    received = []
    cfg = Config(language="de")
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: received.append(c))
    dlg._hotkey_vars["hotkey_record"].set("ctrl+f9")
    dlg._on_save()
    assert received == []
    dlg.destroy()


@pytest.mark.parametrize("attr, value", [
    ("hotkey_mode_a", "strg+umschalt+foo"),
    ("hotkey_mode_a", ""),
    ("hotkey_mode_a", "ctrl+k, ctrl+c"),
    ("hotkey_record", "foo"),
    ("hotkey_record", ""),
    ("hotkey_record", "ctrl+f9"),
])
def test_invalid_hotkey_blocks_save_and_names_field(root, attr, value):
    received = []
    dlg = SettingsDialog(root, config=Config(language="de"), on_apply=lambda c: received.append(c))
    dlg._hotkey_vars[attr].set(value)
    dlg._on_save()
    assert received == []
    assert t(f"settings.field.{attr}") in dlg._error_var.get()
    assert value in dlg._error_var.get()
    assert dlg._win.winfo_exists()
    dlg.destroy()


def test_duplicate_hotkey_in_other_spelling_blocks_save(root):
    received = []
    dlg = SettingsDialog(root, config=Config(language="de"), on_apply=lambda c: received.append(c))
    dlg._hotkey_vars["hotkey_mode_a"].set("Shift+Ctrl+2")  # hotkey_mode_b: ctrl+shift+2
    dlg._on_save()
    assert received == []
    assert "ctrl+shift+2" in dlg._error_var.get()
    dlg.destroy()


def test_failed_binding_is_shown_and_dialog_stays_open(root):
    from vocix.hotkeys import HotkeyBindError

    def apply(_config):
        raise HotkeyBindError("Hook abgelehnt")

    config = Config(language="de")
    dlg = SettingsDialog(root, config=config, on_apply=apply)
    dlg._on_save()
    assert "Hook abgelehnt" in dlg._error_var.get()
    assert dlg._win.winfo_exists()
    # Der Dialog darf die laufende Config auch über das llm-Dict nicht verändern
    assert config.llm == {}
    dlg.destroy()


def test_factory_reset_works_with_invalid_ptt_in_env(root, tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    state_file.write_text('{"language": "en"}')
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)
    monkeypatch.setattr("vocix.config.APP_DIR", tmp_path)
    monkeypatch.setenv("VOCIX_HOTKEY_RECORD", "ctrl+shift+space")
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **k: True)
    done = []
    monkeypatch.setattr("tkinter.messagebox.showinfo", lambda *a, **k: done.append(a))
    dlg = SettingsDialog(root, config=Config(language="de", hotkey_record="pause"), on_apply=lambda c: None)
    dlg._on_factory_reset()
    assert len(done) == 1


def test_save_commits_typed_spinbox_value_to_draft(root):
    """Getippter Spinbox-Wert (ohne Pfeil-Klick) landet beim Speichern im
    Draft — schließt die Lücke der command-only-Bindung."""
    received = []
    cfg = Config(language="de", overlay_display_seconds=1.5)
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: received.append(c))
    dlg._var_overlay.set(4.0)  # nur die Variable, kein command-Event
    dlg._on_save()
    assert len(received) == 1
    assert received[0].overlay_display_seconds == pytest.approx(4.0)
    dlg.destroy()


def test_buttons_stay_visible_when_window_is_small(root, base_config):
    """Regression: Buttonleiste wurde vom Notebook aus dem sichtbaren Bereich
    gedrängt, wenn der Inhalt höher war als das Fenster."""
    dlg = SettingsDialog(root, config=base_config, on_apply=lambda c: None)
    win = dlg._win
    win.geometry("700x400")
    win.update_idletasks()
    btn_bar = dlg._save_btn.master
    assert btn_bar.winfo_y() + btn_bar.winfo_height() <= win.winfo_height()
    dlg.destroy()


def test_scrollbar_appears_only_when_content_does_not_fit(root, base_config):
    """Scrollbar bleibt bei ausreichender Höhe unsichtbar und erscheint erst,
    wenn der Tab-Inhalt nicht mehr passt."""
    dlg = SettingsDialog(root, config=base_config, on_apply=lambda c: None)
    win = dlg._win
    llm = dlg._tab_llm
    dlg.notebook.select(1)
    win.update_idletasks()
    win.update()
    assert llm._bar_visible is False

    win.geometry("700x400")
    win.update_idletasks()
    win.update()
    assert llm._bar_visible is True
    dlg.destroy()


def test_anthropic_slot_survives_restart_and_second_save(root, tmp_path, monkeypatch):
    """Regression: Nach dem ersten Speichern steht der Key nur noch im llm-Block.
    Der Dialog las nach einem Neustart aber die geleerten Altfelder und
    überschrieb Key, Modell und Timeout beim nächsten Speichern."""
    from unittest.mock import MagicMock
    from vocix.main import VocixApp

    monkeypatch.setattr("vocix.config.STATE_FILE", tmp_path / "state.json")
    for name in ("ANTHROPIC_API_KEY", "VOCIX_LLM_ANTHROPIC_API_KEY",
                 "VOCIX_LLM_ANTHROPIC_MODEL", "VOCIX_LLM_ANTHROPIC_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)

    def open_dialog_after_start():
        app = VocixApp.__new__(VocixApp)
        app._config = Config.load(env_file=tmp_path / "keine.env")
        app._tray = app._overlay = MagicMock()
        app._injector = None
        return SettingsDialog(root, config=app._config, on_apply=app.apply_settings)

    dlg = open_dialog_after_start()
    dlg._var_llm_anth_key.set("sk-ant-test")
    dlg._var_llm_anth_model.set("claude-opus-5-6")
    dlg._var_llm_anth_timeout.set(42.0)
    dlg._on_save()

    dlg = open_dialog_after_start()
    assert dlg._var_llm_anth_key.get() == "sk-ant-test"
    assert dlg._var_llm_anth_model.get() == "claude-opus-5-6"
    assert dlg._var_llm_anth_timeout.get() == pytest.approx(42.0)
    dlg._on_save()  # nichts geändert

    resolved = Config.load(env_file=tmp_path / "keine.env").llm_resolve("anthropic")
    assert (resolved.api_key, resolved.model, resolved.timeout) == (
        "sk-ant-test", "claude-opus-5-6", 42.0)
