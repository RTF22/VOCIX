"""Tests für die zentrale Hotkey-Prüfung und die Auflösung beim Start.

Nutzt die echten Parser der `keyboard`-Library (reine Namenstabellen), bindet
aber nichts.
"""
import json

import keyboard
import pytest

from vocix import config as config_module
from vocix.config import Config
from vocix.hotkeys import (
    DEFAULT_HOTKEYS, HOTKEY_FIELDS, PTT_FIELD, check_hotkey, hotkey_id,
)


@pytest.fixture
def state_file(monkeypatch, tmp_path):
    path = tmp_path / "state.json"
    monkeypatch.setattr(config_module, "STATE_FILE", path)
    for name in HOTKEY_FIELDS:
        monkeypatch.delenv(f"VOCIX_{name.upper()}", raising=False)
    return path


def _load(tmp_path):
    return Config.load(env_file=tmp_path / "gibt-es-nicht.env")


# ---- check_hotkey -------------------------------------------------------

@pytest.mark.parametrize("value", [
    "pause", "f9", "F9", "scroll lock", "apps", "insert", "right ctrl",
    "1", "decimal", "plus", "comma", ",",
])
def test_single_keys_are_valid_everywhere(value):
    assert check_hotkey(value, allow_combos=False) is None
    assert check_hotkey(value, allow_combos=True) is None


@pytest.mark.parametrize("value", [
    "ctrl+shift+1", "ctrl + shift + 1", "Ctrl+Shift+L", "ctrl+plus", "ctrl+comma",
])
def test_combos_only_valid_for_mode_hotkeys(value):
    assert check_hotkey(value, allow_combos=True) is None
    assert check_hotkey(value, allow_combos=False) == "settings.error.ptt_combo_not_allowed"


@pytest.mark.parametrize("allow_combos", [True, False])
@pytest.mark.parametrize("value", ["", "   ", None])
def test_empty_is_invalid(value, allow_combos):
    assert check_hotkey(value, allow_combos=allow_combos) == "settings.error.hotkey_empty"


@pytest.mark.parametrize("value", [
    "foo", "strg+umschalt+foo", "ctrl+", "ctrl++", "kp_1", " f9", 5,
])
def test_unknown_keys_are_invalid(value):
    assert check_hotkey(value, allow_combos=True) == "settings.error.hotkey_unknown"


@pytest.mark.parametrize("value", ["ctrl+k, ctrl+c", "a,b", "ctrl+,"])
def test_multi_step_hotkeys_are_rejected(value):
    assert check_hotkey(value, allow_combos=True) == "settings.error.hotkey_sequence"


@pytest.mark.parametrize("value", ["pause", "1", "ctrl+shift+1", "foo", "", "ctrl+", "kp_1"])
def test_valid_means_bindable(value):
    """Gleiches Urteil wie die Parser, die add_hotkey/on_press_key aufrufen."""
    def accepts(parser):
        try:
            return bool(parser(value))
        except ValueError:
            return False

    assert (check_hotkey(value, allow_combos=True) is None) == accepts(keyboard.parse_hotkey_combinations)
    if "+" not in value:
        assert (check_hotkey(value, allow_combos=False) is None) == accepts(keyboard.key_to_scan_codes)


def test_defaults_are_valid_and_distinct():
    for name, value in DEFAULT_HOTKEYS.items():
        assert check_hotkey(value, allow_combos=name != PTT_FIELD) is None
    assert len({hotkey_id(v) for v in DEFAULT_HOTKEYS.values()}) == len(DEFAULT_HOTKEYS)


def test_hotkey_id_ignores_spelling():
    assert hotkey_id("ctrl+shift+1") == hotkey_id("Shift + Ctrl + 1")
    assert hotkey_id("ctrl+shift+1") != hotkey_id("ctrl+shift+2")
    # Ziffernblock-1 und Ende teilen sich einen Scancode, sind aber nicht dasselbe
    assert hotkey_id("ctrl+shift+1") != hotkey_id("ctrl+shift+end")


# ---- Config.load --------------------------------------------------------

def test_load_replaces_invalid_hotkey_from_state(state_file, tmp_path):
    state_file.write_text(json.dumps({"hotkey_mode_a": "strg+umschalt+foo",
                                      "hotkey_mode_b": "ctrl+alt+2"}))

    config = _load(tmp_path)

    assert config.hotkey_mode_a == "ctrl+shift+1"
    assert config.hotkey_mode_b == "ctrl+alt+2"  # gültige bleiben
    [replaced] = config.replaced_hotkeys
    assert (replaced.field, replaced.value, replaced.replacement, replaced.from_state) == (
        "hotkey_mode_a", "strg+umschalt+foo", "ctrl+shift+1", True)
    # load() selbst schreibt nicht — das macht erst die App nach der Meldung
    assert json.loads(state_file.read_text())["hotkey_mode_a"] == "strg+umschalt+foo"


def test_load_replaces_ptt_combo_from_state(state_file, tmp_path):
    state_file.write_text(json.dumps({"hotkey_record": "ctrl+shift+space"}))
    config = _load(tmp_path)
    assert config.hotkey_record == "pause"
    assert config.replaced_hotkeys[0].field == "hotkey_record"


@pytest.mark.parametrize("value", ["ctrl+shift+space", "foo", ""])
def test_load_replaces_invalid_ptt_from_env(state_file, tmp_path, monkeypatch, value):
    monkeypatch.setenv("VOCIX_HOTKEY_RECORD", value)
    config = _load(tmp_path)
    assert config.hotkey_record == "pause"
    [replaced] = config.replaced_hotkeys
    assert replaced.value == value
    assert replaced.source == "VOCIX_HOTKEY_RECORD"
    assert replaced.from_state is False


def test_load_replaces_invalid_hotkey_from_env_file(state_file, tmp_path, monkeypatch):
    # setenv+delenv, damit monkeypatch die von load_dotenv gesetzte Variable wegräumt
    monkeypatch.setenv("VOCIX_HOTKEY_RECORD", "x")
    monkeypatch.delenv("VOCIX_HOTKEY_RECORD")
    env_file = tmp_path / "test.env"
    env_file.write_text("VOCIX_HOTKEY_RECORD=ctrl+shift+space\n")
    assert Config.load(env_file=env_file).hotkey_record == "pause"


def test_valid_state_hides_invalid_env(state_file, tmp_path, monkeypatch):
    monkeypatch.setenv("VOCIX_HOTKEY_RECORD", "ctrl+shift+space")
    state_file.write_text(json.dumps({"hotkey_record": "f9"}))
    config = _load(tmp_path)
    assert config.hotkey_record == "f9"
    assert config.replaced_hotkeys == []


def test_invalid_state_falls_back_to_valid_env(state_file, tmp_path, monkeypatch):
    monkeypatch.setenv("VOCIX_HOTKEY_RECORD", "f8")
    state_file.write_text(json.dumps({"hotkey_record": "foo"}))
    config = _load(tmp_path)
    assert config.hotkey_record == "f8"
    assert config.replaced_hotkeys[0].replacement == "f8"


def test_replacement_avoids_hotkeys_already_in_use(state_file, tmp_path):
    state_file.write_text(json.dumps({"hotkey_mode_a": "Ctrl+Shift+2",
                                      "hotkey_mode_b": "foo"}))
    config = _load(tmp_path)
    ids = [hotkey_id(getattr(config, name)) for name in HOTKEY_FIELDS]
    assert len(set(ids)) == len(ids)
    assert config.hotkey_mode_a == "Ctrl+Shift+2"


def test_all_hotkeys_broken_still_gives_distinct_defaults(state_file, tmp_path):
    state_file.write_text(json.dumps({name: "foo" for name in HOTKEY_FIELDS}))
    config = _load(tmp_path)
    assert {name: getattr(config, name) for name in HOTKEY_FIELDS} == DEFAULT_HOTKEYS
    assert len(config.replaced_hotkeys) == len(HOTKEY_FIELDS)


def test_non_string_in_state_is_replaced(state_file, tmp_path):
    state_file.write_text(json.dumps({"hotkey_mode_a": ["f9"]}))
    config = _load(tmp_path)
    assert config.hotkey_mode_a == "ctrl+shift+1"
    assert len(config.replaced_hotkeys) == 1


def test_direct_config_still_rejects_ptt_combo():
    with pytest.raises(ValueError):
        Config(hotkey_record="ctrl+f9")


def test_env_example_ptt_examples_are_single_keys():
    text = (config_module.Path(__file__).resolve().parent.parent / ".env.example").read_text(encoding="utf-8")
    [line] = [l for l in text.splitlines() if "Single keys" in l]
    examples = [e.strip() for e in line.split(":", 1)[1].split(",")]
    assert examples
    for example in examples:
        assert check_hotkey(example, allow_combos=False) is None, example
    # Kombinationen nur ausdrücklich für die Moduswechsel
    for line in text.splitlines():
        if "ctrl+" in line or "alt+" in line:
            assert "MODE_" in line, line
