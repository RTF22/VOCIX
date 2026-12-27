"""Anthropic-Provider — kapselt anthropic.Anthropic.messages.create."""
from __future__ import annotations

import logging
import re

from vocix.processing.providers.base import (
    LLMProvider, ModelNotFoundError, ProviderConfig, ProviderError,
)

logger = logging.getLogger(__name__)

# Denk-Tokens zählen gegen max_tokens, deshalb deutlich mehr als der
# Basis-Default. Ohne Streaming zulässig (SDK-Grenze: 10 Minuten Laufzeit).
_MAX_TOKENS = 8192

# Nur die 5er-Familie bekommt `effort`. Bei Modellen wie Haiku 4.5 oder
# Sonnet 4.5 lehnt die API den Parameter ab.
_EFFORT_MODELS = re.compile(r"claude-(?:fable|mythos|opus|sonnet|haiku)-5(?:-|$)")


def is_model_not_found(error: Exception) -> bool:
    """Ob ein SDK-Fehler „Modell unbekannt oder abgeschaltet" bedeutet.

    Der Fehlertyp aus dem Body zählt mit: Ein 404 ohne `not_found_error`
    stammt von einem Proxy oder einer falschen Basis-URL.
    """
    body = getattr(error, "body", None)
    detail = body.get("error") if isinstance(body, dict) else None
    return (getattr(error, "status_code", None) == 404
            and isinstance(detail, dict) and detail.get("type") == "not_found_error")


class AnthropicProvider(LLMProvider):
    def __init__(self, config: ProviderConfig):
        if not config.api_key:
            raise ProviderError("Anthropic: API-Key fehlt")
        try:
            import anthropic  # type: ignore
        except ImportError as e:
            raise ProviderError(f"anthropic package not installed: {e}") from e

        self._config = config
        self._client = anthropic.Anthropic(api_key=config.api_key, timeout=config.timeout)

    def complete(self, *, system: str, user: str, max_tokens: int = _MAX_TOKENS) -> str:
        # Denken lässt sich bei aktuellen Modellen nicht abschalten, `thinking`
        # bleibt daher weg; niedriger Effort hält Wartezeit und Kosten klein.
        options = {}
        if _EFFORT_MODELS.match(self._config.model):
            options["output_config"] = {"effort": "low"}
        try:
            response = self._client.messages.create(
                model=self._config.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                **options,
            )
        except Exception as e:
            if is_model_not_found(e):
                raise ModelNotFoundError(self._config.model) from e
            raise ProviderError(f"Anthropic API error: {e}") from e

        # Vor dem Inhalt prüfen: Eine Ablehnung kann angefangenen Text enthalten.
        if getattr(response, "stop_reason", None) == "refusal":
            category = getattr(getattr(response, "stop_details", None), "category", None)
            raise ProviderError(f"Anthropic: request refused (category: {category or 'unknown'})")

        # Vor dem Text können thinking-Blöcke stehen, und Text kann auf mehrere
        # Blöcke verteilt sein.
        text = "".join(
            getattr(block, "text", "")
            for block in getattr(response, "content", None) or []
            if getattr(block, "type", "text") == "text"
        ).strip()
        if not text:
            raise ProviderError("Anthropic: no text in response")
        return text
