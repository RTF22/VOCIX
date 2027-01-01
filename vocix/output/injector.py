import logging
import time

import keyboard

from vocix.config import Config
from vocix.output import clipboard, window

logger = logging.getLogger(__name__)


class InsertBlocked(Exception):
    """Nicht eingefügt, der Text liegt zum Einfügen von Hand in der Zwischenablage."""

    def __init__(self, message_key: str):
        super().__init__(message_key)
        self.message_key = message_key


class TextInjector:
    """Fügt Text an der aktuellen Cursorposition ein (systemweit).

    Methode: Zwischenablage sichern → Text kopieren → Ctrl+V → Zwischenablage wiederherstellen.
    Dies ist die einzige Methode, die zuverlässig in allen Windows-Anwendungen
    funktioniert, einschließlich Umlaute und Sonderzeichen.

    Im RDP-Modus werden längere Delays verwendet, da die Clipboard-Synchronisation
    zwischen lokalem und Remote-Rechner Zeit benötigt.
    """

    def __init__(self, config: Config):
        self._config = config
        self._target = 0

    def remember_target(self) -> None:
        """Am Aufnahmeende aufrufen: Nur in dieses Fenster darf `inject` schreiben.
        Bis ein LLM geantwortet hat, kann längst ein anderes vorn sein."""
        self._target = window.foreground()

    def inject(self, text: str) -> None:
        """Wirft InsertBlocked oder ClipboardError, wenn nichts eingefügt wurde."""
        if not text.strip():
            logger.warning("Empty text, nothing to inject")
            return

        # Bei jedem Einfügen gelesen, damit Änderungen im Dialog sofort gelten
        clipboard_delay = self._config.effective_clipboard_delay
        paste_delay = self._config.effective_paste_delay

        previous = clipboard.replace_with_text(text)
        # Pause damit die Zwischenablage (und ggf. RDP-Sync) bereit ist
        time.sleep(clipboard_delay)
        self._check_target()
        try:
            keyboard.send("ctrl+v")
            # Pause damit die Anwendung den Paste verarbeiten kann.
            # Bei längeren Texten brauchen manche Apps mehr Zeit (~0.2s pro 1000
            # Zeichen), aber bei 2 s abgeriegelt — sonst fühlt sich die App nach
            # einem langen Diktat/Business-Output wie eingefroren an.
            extra_delay = min(len(text) / 5000, 2.0)
            time.sleep(paste_delay + extra_delay)
            logger.info("Text injected (%d chars, paste_delay=%.2fs)",
                        len(text), paste_delay + extra_delay)
        finally:
            time.sleep(clipboard_delay)
            try:
                clipboard.restore(previous)
            except clipboard.ClipboardError as e:
                logger.warning("Previous clipboard content could not be restored: %s", e)

    def _check_target(self) -> None:
        current = window.foreground()
        if self._target and current != self._target:
            raise InsertBlocked("overlay.window_changed")
        if not window.accepts_input(current):
            raise InsertBlocked("overlay.window_elevated")
