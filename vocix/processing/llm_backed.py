"""LLM-gestützter Text-Processor — generalisiert ClaudeProcessor.

Löst pro process()-Call den Provider via Config auf. Fällt bei jedem Fehler
(ProviderError, Config-Issue oder unerwartete Exception) auf
CleanProcessor zurück und ruft optional den on_fallback-Callback für
das Toast-Overlay.
"""
from __future__ import annotations

import logging
from typing import Callable

from vocix.config import Config
from vocix.i18n import t
from vocix.processing.base import TextProcessor
from vocix.processing.clean import CleanProcessor
from vocix.processing.providers import ProviderError, build_provider

logger = logging.getLogger(__name__)

FallbackCallback = Callable[[str, str], None]
"""(mode_name, reason) → wird gefeuert, wenn auf Clean-Fallback zurückgefallen wird."""


class LLMBackedProcessor(TextProcessor):
    """Modus-Processor, der ein LLM via konfigurierbarem Provider aufruft."""

    def __init__(
        self,
        config: Config,
        *,
        name: str,
        prompt_key: str,
        mode: str,  # "business" | "rage" | "latex"
        on_fallback: FallbackCallback | None = None,
        fallback_processor: TextProcessor | None = None,
    ):
        self._config = config
        self._name = name
        self._prompt_key = prompt_key
        self._mode = mode
        # Default: Clean. LaTeX-Mode setzt PassthroughProcessor, damit Mathe-
        # Aussprache bei Provider-Fehler nicht zerschnitten wird.
        self._fallback = fallback_processor if fallback_processor is not None else CleanProcessor(config)
        self._on_fallback = on_fallback
        # Fehler des letzten process()-Laufs, None nach Erfolg. Der Callback
        # bekommt nur Text; hierüber erkennt der Aufrufer die Fehlerart.
        self.last_error: ProviderError | None = None

    def set_fallback_callback(self, cb: FallbackCallback | None) -> None:
        self._on_fallback = cb

    @property
    def name(self) -> str:
        return self._name

    def process(self, text: str) -> str:
        self.last_error = None
        if not text.strip():
            return text

        try:
            provider = build_provider(self._config.llm_provider_for(self._mode))
            return provider.complete(system=t(self._prompt_key), user=text)
        except ProviderError as e:
            logger.info("%s: provider failed (%s) — falling back to %s",
                        self._name, e, self._fallback.name)
            self.last_error = e
        except Exception as e:
            # Auch ein Programmfehler darf das Diktat nicht kosten.
            logger.exception("%s: unexpected error — falling back to %s",
                             self._name, self._fallback.name)
            self.last_error = ProviderError(f"{type(e).__name__}: {e}")

        if self._on_fallback is not None:
            try:
                self._on_fallback(self._name, str(self.last_error))
            except Exception:  # nie an Callback-Fehler scheitern
                logger.exception("on_fallback callback raised")
        return self._fallback.process(text)
