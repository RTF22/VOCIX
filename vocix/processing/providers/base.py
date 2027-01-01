"""Provider-Basis: abstrakte LLM-Schnittstelle, Fehlerklasse, Config-DTO."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


class ProviderError(Exception):
    """Einheitliche Fehlerklasse für alle LLM-Provider.

    Wird vom LLMBackedProcessor gefangen und löst Clean-Fallback + Toast aus.
    Die Provider mappen native Fehler (HTTP, SDK, Timeout, Auth, leere Antwort)
    auf diese Klasse, damit der Aufrufer nur einen Typ kennen muss.
    """

    transient = False
    """Ob ein zweiter Versuch lohnt: Anbieter überlastet oder Verbindung abgerissen."""

    @classmethod
    def from_sdk(cls, prefix: str, error: Exception) -> "ProviderError":
        """Für die SDKs von Anthropic und OpenAI, deren Fehlerklassen gleich heißen."""
        result = cls(f"{prefix}: {error}")
        status = getattr(error, "status_code", None)
        if isinstance(status, int):
            result.transient = status == 429 or status >= 500
        else:  # nicht APITimeoutError: Die Zeit ist dann schon abgelaufen
            result.transient = type(error).__name__ == "APIConnectionError"
        return result


class ModelNotFoundError(ProviderError):
    """Der Anbieter kennt das eingestellte Modell nicht (mehr).

    Eigener Typ, weil hier nur der Nutzer helfen kann: Er muss in den
    Einstellungen ein anderes Modell wählen.
    """

    def __init__(self, model: str):
        super().__init__(f"model not found: {model}")
        self.model = model


class TruncatedResponseError(ProviderError):
    """Die Antwort endete am Token-Limit und ist unvollständig."""


# Rund 220 Wörter, etwa anderthalb Minuten Sprechzeit.
_USUAL_CHARS = 1500


@dataclass(frozen=True)
class ProviderConfig:
    """In-Memory-Repräsentation eines Provider-Slots aus state.json."""
    kind: str                # "anthropic" | "openai" | "ollama"
    api_key: str = ""
    base_url: str = ""
    model: str = ""
    timeout: float = 15.0

    def timeout_for(self, text: str) -> float:
        """Wartezeit für diesen Text. Der eingestellte Wert gilt für übliche
        Diktate; längere Texte bekommen im selben Verhältnis mehr, weil die
        Antwort ungefähr so lang wird wie die Eingabe."""
        return self.timeout * max(1.0, len(text) / _USUAL_CHARS)


class LLMProvider(ABC):
    """Abstrakte Provider-Schnittstelle.

    Jede konkrete Implementierung kapselt SDK/HTTP-Aufruf und mappt
    Provider-Fehler auf ProviderError.
    """

    @abstractmethod
    def complete(self, *, system: str, user: str, max_tokens: int | None = None) -> str:
        """Sendet system+user an das Modell, liefert die Text-Completion.

        Ohne `max_tokens` wählt der Provider ein Limit, in das die Antwort auf
        `user` sicher passt.

        Raises:
            TruncatedResponseError: Die Antwort endete am Token-Limit.
            ProviderError: bei jedem Fehler (Netz, Auth, Timeout, leerer Content).
        """
        ...
