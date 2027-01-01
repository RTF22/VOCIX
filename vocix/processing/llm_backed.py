"""LLM-gestützter Text-Processor — generalisiert ClaudeProcessor.

Löst pro process()-Call den Provider via Config auf. Fällt bei jedem Fehler
(ProviderError, Config-Issue oder unerwartete Exception) auf
CleanProcessor zurück und ruft optional den on_fallback-Callback für
das Toast-Overlay.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Callable

from vocix.config import Config
from vocix.i18n import t
from vocix.processing.base import TextProcessor
from vocix.processing.clean import CleanProcessor
from vocix.processing.providers import ProviderError, build_provider

logger = logging.getLogger(__name__)

_RETRY_DELAY = 0.5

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

    def warm_up(self) -> None:
        """Importiert das SDK und baut den Client, damit das erste Diktat nicht
        darauf wartet. Gehört in einen Hintergrund-Thread."""
        try:
            build_provider(self._config.llm_provider_for(self._mode))
        except Exception as e:  # nicht eingerichtet: meldet sich beim Diktat
            logger.debug("%s: provider not prepared: %s", self._name, e)

    def _complete(self, text: str) -> str:
        """Fragt das LLM, höchstens bis zum eingestellten Zeitlimit.

        Die Timeouts der SDKs gelten je Netzwerkschritt und Versuch. Eine feste
        Frist gibt es nur mit einem eigenen Thread, der notfalls zurückbleibt."""
        config = self._config.llm_provider_for(self._mode)
        system = t(self._prompt_key)
        seconds = config.timeout_for(text)
        start = time.monotonic()
        answer: queue.SimpleQueue = queue.SimpleQueue()

        def ask() -> str:
            provider = build_provider(config)
            try:
                return provider.complete(system=system, user=text)
            except ProviderError as e:
                # Spät gescheitert: Für einen zweiten Versuch bliebe zu wenig Zeit
                if not e.transient or time.monotonic() - start > seconds / 2:
                    raise
                logger.info("%s: %s — trying once more", self._name, e)
            time.sleep(_RETRY_DELAY)
            return provider.complete(system=system, user=text)

        def run() -> None:
            try:
                answer.put((ask(), None))
            except Exception as e:
                answer.put((None, e))

        threading.Thread(target=run, name="LLM", daemon=True).start()
        try:
            result, error = answer.get(timeout=seconds)
        except queue.Empty:
            raise ProviderError(f"no answer within {seconds:.0f} s") from None
        if error is not None:
            raise error
        return result

    def process(self, text: str) -> str:
        self.last_error = None
        if not text.strip():
            return text

        try:
            return self._complete(text)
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
