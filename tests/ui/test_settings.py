import threading
import time
from dataclasses import replace

import pytest

from vocix.config import DEFAULT_MODEL_DIR, Config
from vocix.i18n import t
from vocix.ui.settings import SettingsDialog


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
    assert dlg._var_ui_lang.get() == "en"
    assert dlg._var_whisper_model.get() == "medium"
    assert dlg._var_acceleration.get() == "cpu"
    dlg.destroy()


def test_basics_default_mode_only_clean_when_no_valid_key(root):
    cfg = Config(anthropic_api_key="")
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: None)
    values = dlg._mode_combo["values"]
    assert tuple(values) == ("clean",)
    dlg.destroy()


def _save(dlg, received):
    dlg._on_save()
    assert dlg._error_var.get() == ""
    return received[-1]


def test_interface_and_input_language_are_separate(root):
    received = []
    dlg = SettingsDialog(root, config=Config(language="de"), on_apply=received.append)
    dlg._var_input_lang.set("Français")
    saved = _save(dlg, received)
    assert (saved.language, saved.whisper_language) == ("de", "fr")

    dlg = SettingsDialog(root, config=saved, on_apply=received.append)
    assert dlg._var_input_lang.get() == "Français"
    dlg._var_ui_lang.set("en")
    saved = _save(dlg, received)
    assert (saved.language, saved.whisper_language) == ("en", "fr")


def test_input_language_follows_interface_by_default(root):
    received = []
    dlg = SettingsDialog(root, config=Config(language="de"), on_apply=received.append)
    dlg._var_ui_lang.set("en")
    saved = _save(dlg, received)
    assert (saved.language, saved.whisper_language) == ("en", "en")


def test_microphone_can_be_selected(root, monkeypatch):
    plugged = ["Mikrofon (WM8)"]
    monkeypatch.setattr("vocix.ui.settings.devices.names", lambda: tuple(plugged))
    received = []
    dlg = SettingsDialog(root, config=Config(language="de"), on_apply=received.append)
    combo = dlg._device_combo
    assert combo.get() == t("settings.device.windows_default")
    plugged.append("Mikrofon (Headset)")  # bei offenem Dialog angesteckt
    root.tk.call(combo.cget("postcommand"))
    assert combo["values"] == (t("settings.device.windows_default"), "Mikrofon (WM8)", "Mikrofon (Headset)")
    combo.set("Mikrofon (Headset)")
    saved = _save(dlg, received)
    assert saved.input_device == "Mikrofon (Headset)"

    plugged.clear()  # abgesteckt: Die Auswahl bleibt trotzdem erhalten
    dlg = SettingsDialog(root, config=saved, on_apply=received.append)
    assert _save(dlg, received).input_device == "Mikrofon (Headset)"

    dlg = SettingsDialog(root, config=saved, on_apply=received.append)
    dlg._device_combo.set(t("settings.device.windows_default"))
    assert _save(dlg, received).input_device == ""


def test_unlisted_input_language_is_kept(root):
    """Whisper kann mehr Sprachen, einstellbar über VOCIX_WHISPER_LANGUAGE."""
    received = []
    dlg = SettingsDialog(root, config=Config(language="de", whisper_language_override="sv"), on_apply=received.append)
    assert _save(dlg, received).whisper_language == "sv"


def _config_with_providers(**anthropic) -> Config:
    config = Config(language="de")
    config.llm = {"providers": {
        "anthropic": {"api_key": "sk-ant-alt", "model": "claude-sonnet-5-6", "timeout": 15.0,
                      "validated": True, **anthropic},
        "openai": {"api_key": "sk-alt", "base_url": "https://a.example/v1", "model": "m", "timeout": 15.0,
                   "validated": True},
    }}
    return config


@pytest.mark.parametrize("slot,var,value,still_valid", [
    ("anthropic", None, None, True),
    ("anthropic", "_var_llm_anth_timeout", 30.0, True),
    ("anthropic", "_var_llm_anth_key", "sk-ant-neu", False),
    ("anthropic", "_var_llm_anth_model", "claude-opus-5-6", False),
    ("openai", "_var_llm_oai_key", "sk-neu", False),
    ("openai", "_var_llm_oai_url", "https://b.example/v1", False),
    ("openai", "_var_llm_oai_model", "n", False),
])
def test_check_result_only_covers_the_tested_values(root, slot, var, value, still_valid):
    received = []
    dlg = SettingsDialog(root, config=_config_with_providers(), on_apply=received.append)
    if var:
        getattr(dlg, var).set(value)
    saved = _save(dlg, received)
    assert saved.llm["providers"][slot]["validated"] is still_valid


def test_check_result_of_old_format_is_taken_over(root, tmp_path, monkeypatch):
    """Vor 1.4 stand der Prüfstatus außerhalb des llm-Blocks."""
    state_file = tmp_path / "state.json"
    state_file.write_text('{"anthropic_key_validated": true}')
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)
    received = []
    dlg = SettingsDialog(root, config=Config(language="de", anthropic_api_key="sk-ant-alt"), on_apply=received.append)
    assert _save(dlg, received).llm["providers"]["anthropic"]["validated"] is True


@pytest.mark.parametrize("var,label,value", [
    ("_var_overlay", "settings.field.overlay_seconds", ""),
    ("_var_overlay", "settings.field.overlay_seconds", "abc"),
    ("_var_overlay", "settings.field.overlay_seconds", "0"),
    ("_var_overlay", "settings.field.overlay_seconds", "-1"),
    ("_var_overlay", "settings.field.overlay_seconds", "nan"),
    ("_var_clipboard", "settings.field.clipboard_delay", ""),
    ("_var_paste", "settings.field.paste_delay", ""),
    ("_var_min_dur", "settings.field.min_duration", ""),
    ("_var_llm_anth_timeout", "provider.anthropic.name", ""),
    ("_var_llm_oai_timeout", "provider.openai.name", ""),
    ("_var_llm_oll_timeout", "provider.ollama.name", ""),
])
def test_invalid_number_blocks_save_and_names_field(root, var, label, value):
    received = []
    dlg = SettingsDialog(root, config=Config(language="de"), on_apply=received.append)
    root.setvar(str(getattr(dlg, var)), value)  # so steht getippter Text in der Variablen
    dlg._on_save()
    assert received == []
    assert t(label) in dlg._error_var.get()
    assert dlg._win.winfo_exists()
    dlg.destroy()


def test_decimal_comma_is_accepted(root):
    received = []
    dlg = SettingsDialog(root, config=Config(language="de"), on_apply=received.append)
    root.setvar(str(dlg._var_overlay), "2,5")
    root.setvar(str(dlg._var_llm_anth_timeout), "12,5")
    saved = _save(dlg, received)
    assert saved.overlay_display_seconds == 2.5
    assert saved.llm["providers"]["anthropic"]["timeout"] == 12.5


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


def _wait_for(root, condition):
    deadline = time.monotonic() + 5
    while not condition() and time.monotonic() < deadline:
        root.update()
        time.sleep(0.01)
    assert condition()


@pytest.fixture
def slow_ping(monkeypatch):
    """Anbieter, der erst antwortet, wenn der Test es erlaubt."""
    answer = threading.Event()

    def ping(key, model, timeout):
        answer.wait(5)
        return False, "keine Antwort"

    monkeypatch.setattr("vocix.ui.settings._ping_anthropic", ping)
    yield answer
    answer.set()


def test_dialog_stays_usable_during_provider_test(root, slow_ping):
    dlg = SettingsDialog(root, config=Config(language="de"), on_apply=lambda c: None)
    button = dlg._llm_test_buttons["anthropic"]
    clicked = time.monotonic()
    button.invoke()
    assert time.monotonic() - clicked < 1
    root.update()
    assert dlg._llm_status_vars["anthropic"].get() == t("provider.test.in_progress")
    assert button.instate(["disabled"])  # kein zweiter Test gleichzeitig
    slow_ping.set()
    _wait_for(root, lambda: "keine Antwort" in dlg._llm_status_vars["anthropic"].get())
    assert button.instate(["!disabled"])
    dlg.destroy()


def test_saving_waits_for_the_provider_test(root, slow_ping):
    """Sonst schlösse der Dialog, bevor das Ergebnis da ist."""
    dlg = SettingsDialog(root, config=Config(language="de"), on_apply=lambda c: None)
    dlg._on_llm_test("anthropic")
    assert dlg._save_btn.instate(["disabled"])
    slow_ping.set()
    _wait_for(root, lambda: dlg._save_btn.instate(["!disabled"]))

    slow_ping.clear()
    dlg._on_llm_test("anthropic")
    dlg._on_external_language_change("en")
    slow_ping.set()
    _wait_for(root, lambda: dlg._llm_test_buttons["anthropic"].instate(["!disabled"]))
    root.update()
    assert dlg._save_btn.instate(["disabled"])  # Sprachwechsel sperrt weiterhin
    dlg.destroy()


def test_only_changed_fields_are_applied(root):
    """Was sich im Tray ändert, während der Dialog offen ist, bleibt gültig."""
    received = []
    live = Config(language="de", whisper_model="small", overlay_display_seconds=1.5)
    dlg = SettingsDialog(root, config=live, on_apply=received.append)
    live.whisper_model = "medium"
    live.translate_to_english = True
    dlg._var_overlay.set(3.0)
    saved = _save(dlg, received)
    assert (saved.whisper_model, saved.translate_to_english, saved.overlay_display_seconds) == ("medium", True, 3.0)


def test_empty_model_folder_means_the_default_folder(root):
    received = []
    dlg = SettingsDialog(root, config=Config(language="de", whisper_model_dir="X:/weg"), on_apply=received.append)
    dlg._var_model_dir.set("  ")
    assert _save(dlg, received).whisper_model_dir == str(DEFAULT_MODEL_DIR)


def test_default_mode_is_kept_without_validated_provider(root):
    received = []
    dlg = SettingsDialog(root, config=Config(language="de", default_mode="business"), on_apply=received.append)
    assert dlg._mode_combo["values"] == ("clean",)  # neu wählen lässt er sich nicht
    dlg._var_overlay.set(3.0)
    assert _save(dlg, received).default_mode == "business"


def test_dialog_can_be_closed_during_provider_test(root, slow_ping, monkeypatch):
    errors = []
    monkeypatch.setattr(root, "report_callback_exception", lambda *e: errors.append(e))
    dlg = SettingsDialog(root, config=Config(language="de"), on_apply=lambda c: None)
    dlg._on_llm_test("anthropic")
    dlg.destroy()
    slow_ping.set()
    until = time.monotonic() + 0.3
    while time.monotonic() < until:
        root.update()
        time.sleep(0.01)
    assert errors == []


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
    _wait_for(root, lambda: dlg._llm_status_vars["anthropic"].get() == t("provider.test.success"))
    import json
    # state.json bleibt unangetastet
    assert json.loads(state_file.read_text()) == {}
    # Ergebnis + getestete Feldwerte stehen im Draft
    anth = dlg._draft.llm["providers"]["anthropic"]
    assert anth["validated"] is True
    assert anth["api_key"] == "sk-ant-test-XYZ"
    dlg.destroy()


@pytest.mark.parametrize("windows", ["de", "en"])
def test_expert_factory_reset_clears_state(root, tmp_path, monkeypatch, windows):
    """Danach gilt die Windows-Sprache wie bei einem neuen Nutzer."""
    state_file = tmp_path / "state.json"
    state_file.write_text('{"language": "en", "whisper_model": "tiny"}')
    monkeypatch.setattr("vocix.config.windows_ui_language", lambda: windows)
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)
    cfg = Config(language="de")
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: None)
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **k: True)
    monkeypatch.setattr("tkinter.messagebox.showinfo", lambda *a, **k: None)
    dlg._on_factory_reset()
    import json
    assert json.loads(state_file.read_text()) == {"language": windows}
    # Wer die Sprache in der .env festlegt, behält sie
    monkeypatch.setenv("VOCIX_LANGUAGE", "en")
    dlg = SettingsDialog(root, config=cfg, on_apply=lambda c: None)
    dlg._on_factory_reset()
    assert "language" not in json.loads(state_file.read_text())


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
    # Der höchste Tab (KI-Provider) passt auf kleinen Bildschirmen nicht ganz
    tab = dlg._tab_basics
    dlg.notebook.select(0)
    win.update_idletasks()
    win.update()
    assert tab._bar_visible is False

    win.geometry("700x300")
    win.update_idletasks()
    win.update()
    assert tab._bar_visible is True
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


def test_dialog_stays_when_overlay_message_ends(root):
    """Die Meldung „Eingefügt“ steht noch, während der Dialog aufgeht."""
    root.deiconify()
    root.update()
    dlg = SettingsDialog(root, config=Config(language="de"), on_apply=lambda c: None)
    root.update()
    root.withdraw()  # so blendet sich das Overlay aus
    root.update()
    assert dlg._win.winfo_viewable()
    dlg.destroy()


@pytest.fixture
def dialog_after_start(root, tmp_path, monkeypatch):
    """Öffnet den Dialog wie nach einem Neustart, mit einem Key in der .env."""
    from unittest.mock import MagicMock
    from vocix.main import VocixApp

    monkeypatch.setattr("vocix.config.STATE_FILE", tmp_path / "state.json")
    for name in ("VOCIX_LLM_ANTHROPIC_API_KEY", "VOCIX_LLM_ANTHROPIC_MODEL", "VOCIX_LLM_ANTHROPIC_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-aus-env")

    def start():
        app = VocixApp.__new__(VocixApp)
        app._config = Config.load(env_file=tmp_path / "keine.env")
        app._tray = app._overlay = MagicMock()
        app._injector = None
        return app, SettingsDialog(root, config=app._config, on_apply=app.apply_settings)
    return start


def test_key_from_env_is_used_but_not_stored(dialog_after_start):
    from vocix.config import load_state

    app, dlg = dialog_after_start()
    dlg._var_llm_anth_timeout.set(42.0)
    dlg._llm_tested["anthropic"] = dlg._llm_identity(dlg._llm_values("anthropic"))  # Test war erfolgreich
    dlg._on_save()

    assert "sk-ant-aus-env" not in str(load_state())
    for config in (app._config, dialog_after_start()[0]._config):  # sofort und nach einem Neustart
        resolved = config.llm_resolve("anthropic")
        assert (resolved.api_key, resolved.timeout) == ("sk-ant-aus-env", 42.0)
        assert config.llm_validated("anthropic")


def test_other_key_than_in_env_is_stored(dialog_after_start):
    _, dlg = dialog_after_start()
    dlg._var_llm_anth_key.set("sk-ant-eigener")
    dlg._on_save()
    assert dialog_after_start()[0]._config.llm_resolve("anthropic").api_key == "sk-ant-eigener"


def test_history_can_be_turned_off(dialog_after_start):
    app, dlg = dialog_after_start()
    assert app._config.history_enabled is True
    dlg._var_history.set(False)
    dlg._on_save()
    assert app._config.history_enabled is False
    assert dialog_after_start()[0]._config.history_enabled is False
