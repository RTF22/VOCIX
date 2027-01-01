"""API-Keys liegen in state.json nur verschlüsselt (Windows DPAPI)."""
from __future__ import annotations

import json
import sys

import pytest

from vocix import config as config_module
from vocix import dpapi
from vocix.config import Config, load_state, save_state, update_state

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI gibt es nur unter Windows")

KEY = "sk-ant-geheim-ÄÖ"


@pytest.fixture
def state_file(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    monkeypatch.setattr(config_module, "STATE_FILE", path)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return path


def _stored_text(state_file) -> str:
    """Alles, was auf der Platte liegt, samt .bak."""
    return "".join(p.read_text(encoding="utf-8") for p in state_file.parent.iterdir())


def _state(key: str) -> dict:
    return {"anthropic_api_key": key,
            "llm": {"providers": {"openai": {"api_key": key, "model": "m"}, "ollama": {"model": "x"}}}}


def test_keys_are_encrypted_on_disk_and_readable_for_the_app(state_file):
    save_state(_state("sk-geheim"))
    assert "sk-geheim" not in _stored_text(state_file)
    assert load_state() == _state("sk-geheim")


def test_saving_does_not_change_the_given_state(state_file):
    """`state["llm"]` ist dasselbe Objekt wie `config.llm`."""
    state = _state(KEY)
    save_state(state)
    assert state == _state(KEY)


def test_plaintext_keys_are_encrypted_on_first_start(state_file):
    state_file.write_text(json.dumps(_state("sk-geheim")), encoding="utf-8")
    config = Config.load(env_file=state_file.parent / "keine.env")
    assert config.llm_resolve("openai").api_key == "sk-geheim"
    assert "sk-geheim" not in _stored_text(state_file)


def test_key_from_another_computer_is_dropped(state_file):
    """Nach dem Kopieren auf einen anderen PC lässt sich der Key nicht entschlüsseln.
    Er darf dann auf keinen Fall als Key verschickt werden."""
    state_file.write_text(json.dumps(_state(dpapi.PREFIX + "AAAA")), encoding="utf-8")
    config = Config.load(env_file=state_file.parent / "keine.env")
    assert config.llm_resolve("openai").api_key == ""
    assert config.llm_resolve("openai").model == "m"


def test_other_changes_keep_the_key(state_file):
    save_state(_state(KEY))
    with update_state() as state:
        state["language"] = "en"
    assert load_state() == {**_state(KEY), "language": "en"}


@pytest.mark.parametrize("state", [{}, {"llm": None}, {"llm": {"providers": []}}, {"llm": {"providers": {"openai": 1}}},
                                   {"anthropic_api_key": None}, {"anthropic_api_key": ""}])
def test_unusual_states_survive(state_file, state):
    save_state(state)
    assert load_state() == state
