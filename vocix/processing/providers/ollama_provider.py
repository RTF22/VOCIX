"""Ollama-Provider — HTTP-basiert, kein SDK, stdlib urllib.

API: POST {base_url}/api/chat mit JSON {model, messages, stream:false}.
Antwort: {"message": {"role": "assistant", "content": "..."}, ...}.
"""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

from vocix.processing.providers.base import (
    LLMProvider, ProviderConfig, ProviderError, TruncatedResponseError,
)

logger = logging.getLogger(__name__)


_MIN_TOKENS = 4096
# So viel Kontext hält Ollama ohne Vorgabe bereit (4096, ältere Versionen 2048).
# Was nicht hineinpasst, schneidet Ollama ohne Fehlermeldung ab.
_SERVER_CONTEXT = 4096
_MAX_CONTEXT = 32_768


def _options(system: str, user: str) -> dict:
    """Token-Limit und, nur bei langen Texten, ein größerer Kontext.

    Ein abweichendes num_ctx lädt das Modell neu und braucht mehr Speicher.
    Deshalb bleibt es bei üblichen Diktaten weg und wächst sonst in Stufen.
    """
    # Vorsichtig geschätzt: 2,5 Zeichen je Token, die Antwort so lang wie die Eingabe.
    needed = int((len(system) + 2 * len(user)) / 2.5) + 512
    options = {"num_predict": max(_MIN_TOKENS, len(user))}
    if needed > _SERVER_CONTEXT:
        context = _SERVER_CONTEXT
        while context < needed and context < _MAX_CONTEXT:
            context *= 2
        options["num_ctx"] = context
    return options


class OllamaProvider(LLMProvider):
    def __init__(self, config: ProviderConfig):
        if not config.base_url:
            raise ProviderError("Ollama: base_url fehlt")
        if not config.model:
            raise ProviderError("Ollama: model fehlt")
        self._config = config
        self._endpoint = config.base_url.rstrip("/") + "/api/chat"

    def complete(self, *, system: str, user: str, max_tokens: int | None = None) -> str:
        options = _options(system, user) if max_tokens is None else {"num_predict": max_tokens}
        body = json.dumps({
            "model": self._config.model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "options": options,
        }).encode("utf-8")

        req = urllib.request.Request(
            self._endpoint,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self._config.timeout_for(user)) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise ProviderError(f"Ollama HTTP {e.code}: {e.reason}") from e
        except urllib.error.URLError as e:
            raise ProviderError(f"Ollama connection error: {e.reason}") from e
        except (TimeoutError, OSError) as e:
            raise ProviderError(f"Ollama I/O error: {e}") from e
        except json.JSONDecodeError as e:
            raise ProviderError(f"Ollama: invalid JSON response: {e}") from e

        msg = payload.get("message")
        if not isinstance(msg, dict):
            raise ProviderError("Ollama: missing 'message' in response")
        if payload.get("done_reason") == "length":
            raise TruncatedResponseError("Ollama: response cut off at token limit")
        content = msg.get("content", "")
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("Ollama: blank content")
        return content.strip()
