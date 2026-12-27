"""AnthropicProvider mit dem echten SDK gegen einen lokalen Fake-Server.

Prüft, was wirklich über die Leitung geht (Request-Body) und wie echte
SDK-Antworten und -Fehler ankommen. Kein Kontakt zur Anthropic-API.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from vocix.config import Config
from vocix.processing.business import BusinessProcessor
from vocix.processing.latex import LatexProcessor
from vocix.processing.providers import (
    ModelNotFoundError, ProviderConfig, ProviderError, TruncatedResponseError,
)
from vocix.processing.providers.anthropic_provider import AnthropicProvider
from vocix.processing.rage import RageProcessor

THINKING = {"type": "thinking", "thinking": "", "signature": "sig"}


def _message(*content: dict, stop_reason: str = "end_turn", **extra) -> dict:
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-sonnet-5-6",
        "content": list(content), "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1}, **extra,
    }


def _text(text: str) -> dict:
    return {"type": "text", "text": text}


def _not_found(model: str) -> dict:
    return {"type": "error", "error": {"type": "not_found_error", "message": f"model: {model}"}}


@pytest.fixture
def api(monkeypatch, tmp_path):
    """Fake-Server: `api.reply` = (Status, JSON), `api.requests` = empfangene Bodies,
    `api.delay` = Sekunden bis zur Antwort."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers["Content-Length"])
            self.server.requests.append(json.loads(self.rfile.read(length)))
            time.sleep(self.server.delay)
            status, payload = self.server.reply
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.requests = []
    server.delay = 0.0
    server.reply = (200, _message(THINKING, _text("Ergebnis")))
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr("vocix.config.STATE_FILE", tmp_path / "state.json")
    for var in ("VOCIX_LLM_DEFAULT", "VOCIX_LLM_BUSINESS", "VOCIX_LLM_RAGE", "VOCIX_LLM_LATEX",
                "VOCIX_LLM_ANTHROPIC_API_KEY", "VOCIX_LLM_ANTHROPIC_MODEL"):
        monkeypatch.delenv(var, raising=False)
    yield server
    server.shutdown()
    server.server_close()


def _provider(model: str = "claude-sonnet-5-6") -> AnthropicProvider:
    return AnthropicProvider(ProviderConfig(kind="anthropic", api_key="sk-ant-fake",
                                            model=model, timeout=5.0))


def test_request_body_for_default_model(api):
    _provider().complete(system="sys", user="hallo")
    assert api.requests == [{
        "model": "claude-sonnet-5-6",
        "max_tokens": 8192,
        "system": "sys",
        "messages": [{"role": "user", "content": "hallo"}],
        "output_config": {"effort": "low"},
    }]


@pytest.mark.parametrize("models,expected", [
    (("claude-haiku-4-5-20251001", "claude-haiku-4-5", "claude-sonnet-4-5-20250929",
      "claude-opus-4-5-20251101", "claude-sonnet-4-6", "eigenes-modell"), None),
    (("claude-sonnet-5", "claude-sonnet-5-5", "claude-opus-5-6", "claude-haiku-5-5",
      "claude-fable-5-2"), {"effort": "low"}),
])
def test_effort_only_for_the_5_family(api, models, expected):
    provider = _provider()
    for model in models:
        provider._config.model = model
        provider.complete(system="sys", user="hallo")
    assert [(r["model"], r.get("output_config")) for r in api.requests] == [
        (model, expected) for model in models]


def test_leading_thinking_block_is_skipped(api):
    api.reply = (200, _message(THINKING, _text("Hallo "), _text("Welt")))
    assert _provider().complete(system="sys", user="hallo") == "Hallo Welt"


def test_thinking_without_text_raises(api):
    api.reply = (200, _message(THINKING))
    with pytest.raises(ProviderError):
        _provider().complete(system="sys", user="hallo")


def test_refusal_raises_even_with_partial_text(api):
    api.reply = (200, _message(
        _text("Angefangener Te"), stop_reason="refusal",
        stop_details={"type": "refusal", "category": "cyber", "explanation": None}))
    with pytest.raises(ProviderError, match="refus.*cyber"):
        _provider().complete(system="sys", user="hallo")


def test_refusal_without_content_raises(api):
    api.reply = (200, _message(stop_reason="refusal"))
    with pytest.raises(ProviderError, match="refus"):
        _provider().complete(system="sys", user="hallo")


def test_unknown_model_raises_model_not_found(api):
    api.reply = (404, _not_found("claude-weg"))
    with pytest.raises(ModelNotFoundError) as exc:
        _provider("claude-weg").complete(system="sys", user="hallo")
    assert exc.value.model == "claude-weg"
    assert len(api.requests) == 1


def test_404_from_a_proxy_is_not_a_missing_model(api):
    api.reply = (404, {"detail": "no such route"})
    with pytest.raises(ProviderError) as exc:
        _provider().complete(system="sys", user="hallo")
    assert not isinstance(exc.value, ModelNotFoundError)


@pytest.mark.parametrize("processor", [BusinessProcessor, RageProcessor, LatexProcessor])
def test_fresh_install_with_key_reaches_claude(api, processor, tmp_path, monkeypatch):
    """Nur ein API-Key gesetzt, sonst alles Default: LLM-Ergebnis statt Fallback."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-fake")
    config = Config.load(env_file=tmp_path / ".env-does-not-exist")
    assert processor(config).process("äh x quadrat") == "Ergebnis"
    assert api.requests[0]["model"] == "claude-sonnet-5-6"


def test_dialog_ping_names_missing_model(api):
    from vocix import i18n
    from vocix.ui.settings import _ping_anthropic

    model = "claude-sonnet-4-5-20250929"  # längste offizielle ID
    api.reply = (404, _not_found(model))
    previous = i18n.get_language()
    try:
        for lang, phrase in (("de", "Modell nicht mehr verfügbar"),
                             ("en", "Model no longer available")):
            i18n.set_language(lang)
            ok, err = _ping_anthropic("sk-ant-fake", model, 5.0)
            assert ok is False
            # Der Dialog zeigt nur die ersten 80 Zeichen
            assert phrase in err[:80] and model in err[:80]
    finally:
        i18n.set_language(previous)


def test_truncated_answer_raises(api):
    api.reply = (200, _message(_text("Der Satz endet mitten im"), stop_reason="max_tokens"))
    with pytest.raises(TruncatedResponseError):
        _provider().complete(system="sys", user="hallo")


def test_limit_grows_with_input(api):
    """10.000 Zeichen brauchen grob 4000 Tokens Antwort, dazu Reserve fürs Denken."""
    _provider().complete(system="sys", user="y" * 10_000)
    assert 12_000 <= api.requests[0]["max_tokens"] <= 32_000


def test_limit_stays_below_model_maximum(api):
    _provider().complete(system="sys", user="y" * 200_000)
    assert api.requests[0]["max_tokens"] <= 64_000


def test_long_dictation_gets_more_time(api):
    api.delay = 0.6
    provider = AnthropicProvider(ProviderConfig(kind="anthropic", api_key="sk-ant-fake",
                                                model="claude-sonnet-5-6", timeout=0.3))
    assert provider.complete(system="sys", user="y" * 15_000) == "Ergebnis"
