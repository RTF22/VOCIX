"""Tests für das Claude-Default-Modell und die Migration abgeschalteter IDs."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from vocix import config as config_module
from vocix.config import Config

RETIRED = "claude-sonnet-4-20250514"
DEFAULT = "claude-sonnet-5-6"
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def state_file(monkeypatch, tmp_path):
    path = tmp_path / "state.json"
    monkeypatch.setattr("vocix.config.STATE_FILE", path)
    for var in ("ANTHROPIC_API_KEY", "VOCIX_LLM_DEFAULT", "VOCIX_LLM_ANTHROPIC_API_KEY",
                "VOCIX_LLM_ANTHROPIC_MODEL", "VOCIX_LLM_ANTHROPIC_TIMEOUT"):
        monkeypatch.delenv(var, raising=False)
    return path


def _load(tmp_path) -> Config:
    return Config.load(env_file=tmp_path / ".env-does-not-exist")


def _write(path: Path, state: dict) -> None:
    path.write_text(json.dumps(config_module._encrypt_keys(state)), encoding="utf-8")


def _read(path: Path) -> dict:
    return config_module._decrypt_keys(json.loads(path.read_text(encoding="utf-8")))


def _slot_state(model: str) -> dict:
    return {
        "language": "en",
        "llm": {
            "default": "anthropic",
            "business": None,
            "providers": {
                "anthropic": {"api_key": "sk-ant-x", "model": model,
                              "timeout": 20.0, "validated": True},
                "openai": {"api_key": "sk-o", "model": "gpt-4o-mini"},
            },
        },
    }


def test_default_model_is_active(state_file, tmp_path):
    assert _load(tmp_path).anthropic_model == DEFAULT


def test_load_without_state_stores_only_the_language(state_file, tmp_path):
    _load(tmp_path)
    assert _read(state_file) == {"language": "de"}


def test_retired_model_in_llm_block_is_migrated_and_persisted(state_file, tmp_path):
    _write(state_file, _slot_state(RETIRED))

    config = _load(tmp_path)

    assert config.llm_resolve("anthropic").model == DEFAULT
    # Dauerhaft ersetzt, alles andere bleibt wie es war
    assert _read(state_file) == _slot_state(DEFAULT)


def test_retired_legacy_model_is_migrated_and_persisted(state_file, tmp_path):
    _write(state_file, {"anthropic_api_key": "sk-ant-x", "anthropic_model": RETIRED,
                        "anthropic_timeout": 17.0})

    config = _load(tmp_path)

    assert config.anthropic_model == DEFAULT
    assert config.llm_resolve("anthropic").model == DEFAULT
    assert _read(state_file) == {"anthropic_api_key": "sk-ant-x", "anthropic_model": DEFAULT,
                                 "anthropic_timeout": 17.0, "language": "de"}


@pytest.mark.parametrize("model", [
    "claude-opus-4-1-20250805", "claude-opus-4-20250514",
    "claude-sonnet-4-5-20250929", "claude-sonnet-4-5",
    "claude-3-7-sonnet-20250219", "claude-3-5-haiku-20241022",
])
def test_other_retired_models_are_migrated(state_file, tmp_path, model):
    _write(state_file, _slot_state(model))
    assert _load(tmp_path).llm_resolve("anthropic").model == DEFAULT


@pytest.mark.parametrize("model", [
    "claude-opus-5-6", "claude-haiku-5-5", "claude-sonnet-4-6",
    "claude-haiku-4-5-20251001",
    "claude-opus-4-5-20251101",  # angekündigt, aber noch nicht abgeschaltet
    "mein-eigenes-modell",
])
def test_active_model_choice_stays_untouched(state_file, tmp_path, model):
    _write(state_file, _slot_state(model))
    before = state_file.read_bytes()

    assert _load(tmp_path).llm_resolve("anthropic").model == model
    assert state_file.read_bytes() == before


def test_retired_model_from_env_is_migrated(state_file, tmp_path, monkeypatch):
    monkeypatch.setenv("VOCIX_LLM_ANTHROPIC_API_KEY", "sk-ant-env")
    monkeypatch.setenv("VOCIX_LLM_ANTHROPIC_MODEL", RETIRED)
    assert _load(tmp_path).llm_resolve("anthropic").model == DEFAULT


def test_active_model_from_env_is_kept(state_file, tmp_path, monkeypatch):
    monkeypatch.setenv("VOCIX_LLM_ANTHROPIC_API_KEY", "sk-ant-env")
    monkeypatch.setenv("VOCIX_LLM_ANTHROPIC_MODEL", "claude-opus-5-6")
    assert _load(tmp_path).llm_resolve("anthropic").model == "claude-opus-5-6"


def test_env_key_without_model_uses_default(state_file, tmp_path, monkeypatch):
    """Nur der Key gesetzt: Ohne Default ginge eine leere Modell-ID an die API."""
    monkeypatch.setenv("VOCIX_LLM_ANTHROPIC_API_KEY", "sk-ant-env")
    assert _load(tmp_path).llm_resolve("anthropic").model == DEFAULT


def test_migration_leaves_other_providers_alone(state_file, tmp_path):
    state = _slot_state("claude-opus-5-6")
    state["llm"]["providers"]["openai"]["model"] = RETIRED  # z. B. über einen Proxy
    _write(state_file, state)

    assert _load(tmp_path).llm_resolve("openai").model == RETIRED
    assert _read(state_file) == state


@pytest.mark.parametrize("llm", [None, [], {"providers": None}, {"providers": {"anthropic": None}},
                                 {"providers": {"anthropic": {"model": 5}}}])
def test_migration_survives_malformed_llm_block(state_file, tmp_path, llm):
    _write(state_file, {"llm": llm})
    _load(tmp_path)


@pytest.mark.parametrize("name", [
    "vocix/locales/de.json", "vocix/locales/en.json", "README.md", "README.de.md", ".env.example",
])
def test_docs_name_default_and_no_retired_model(name):
    from vocix.config import RETIRED_ANTHROPIC_MODELS

    text = (ROOT / name).read_text(encoding="utf-8")
    models = set(re.findall(r"claude-[a-z0-9.-]*\d", text))
    assert DEFAULT in models
    assert not models & RETIRED_ANTHROPIC_MODELS


@pytest.mark.parametrize("lang,marker", [("de", "(Default)"), ("en", "(default)")])
def test_model_help_marks_the_real_default(lang, marker):
    data = json.loads((ROOT / f"vocix/locales/{lang}.json").read_text(encoding="utf-8"))
    body = data["settings"]["help"]["anthropic_model"]["body"]
    marked = [line for line in body.splitlines() if marker in line]
    assert len(marked) == 1 and marked[0].startswith(DEFAULT + " ")
