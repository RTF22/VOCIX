"""Snippet-Expansion: Kürzel wie /sig im Diktat durch Volltext ersetzen.

Datei: %APPDATA%/VOCIX/snippets.json — Mapping {kürzel: ersatztext}.
Hot-Reload, sobald sich das Änderungsdatum der Datei ändert.

Whisper transkribiert Slashes oft als "Schrägstrich" / "slash". „Schrägstrich
Sig" gilt deshalb ebenfalls als /sig, aber nur, wenn es das Kürzel gibt.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path

from vocix.config import APP_DIR
from vocix.i18n import t

logger = logging.getLogger(__name__)


class SnippetsFileError(Exception):
    """snippets.json ist da, aber kein gültiges JSON-Objekt."""


def _snippets_file() -> Path:
    appdata = os.getenv("APPDATA")
    base = Path(appdata) if appdata else APP_DIR
    return base / "VOCIX" / "snippets.json"


SNIPPETS_FILE = _snippets_file()


def _parse(raw: bytes) -> dict[str, str]:
    """Wirft ValueError. UTF-8 mit und ohne BOM sowie UTF-16 erkennt json selbst."""
    try:
        data = json.loads(raw)
    except UnicodeDecodeError:
        data = json.loads(raw.decode("mbcs" if os.name == "nt" else "cp1252"))  # „ANSI" im Editor
    if not isinstance(data, dict):
        raise ValueError(f"expected a JSON object, got {type(data).__name__}")
    return {str(k): str(v) for k, v in data.items()}


def _pattern(key: str) -> re.Pattern[str]:
    escaped = re.escape(key)
    if len(key) > 1 and key.startswith("/"):
        escaped = rf"(?:/|(?:schrägstrich|slash)\s+){re.escape(key[1:])}"
    # Links und rechts kein Buchstabe und keine Ziffer, sonst ist es ein anderes Wort
    return re.compile(rf"(?<!\w){escaped}(?!\w)", re.IGNORECASE)


class SnippetExpander:
    def __init__(self, path: Path | None = None):
        self._path = path or SNIPPETS_FILE
        self._lock = threading.RLock()
        self._snippets: dict[str, str] = {}
        self._mtime: float | None = None
        self._ensure_default_file()

    def _ensure_default_file(self) -> None:
        if self._path.exists():
            return
        defaults = {"/sig": t("snippets.default_sig"), "/adr": t("snippets.default_adr")}
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(defaults, indent=2, ensure_ascii=False), encoding="utf-8")
            logger.info("Snippets file created: %s", self._path)
        except OSError as e:
            logger.warning("Failed to write default snippets: %s", e)

    def reload(self) -> None:
        """Liest die Datei neu, wenn sie sich geändert hat.

        Ist sie fehlerhaft, folgt einmal je Änderung SnippetsFileError. Bis sie
        berichtigt ist, gelten die zuletzt gelesenen Snippets weiter."""
        with self._lock:
            try:
                mtime = self._path.stat().st_mtime
                if mtime == self._mtime:
                    return
                raw = self._path.read_bytes()
            except FileNotFoundError:
                self._snippets, self._mtime = {}, None
                return
            except OSError as e:
                logger.warning("Failed to read snippets: %s", e)
                return
            self._mtime = mtime
            try:
                self._snippets = _parse(raw)
            except ValueError as e:
                logger.warning("Snippets file is not valid: %s", e)
                raise SnippetsFileError(str(e)) from e
            logger.debug("Snippets reloaded: %d entries", len(self._snippets))

    def expand(self, text: str) -> str:
        if not text:
            return text
        try:
            self.reload()
        except SnippetsFileError:
            pass  # wer es melden will, ruft vorher reload() auf
        with self._lock:
            snippets = dict(self._snippets)
        # Längere Keys zuerst, damit /sigplus nicht von /sig geschnappt wird.
        for key in sorted(filter(None, snippets), key=len, reverse=True):
            text = _pattern(key).sub(lambda _m, v=snippets[key]: v, text)
        return text

    @property
    def file_path(self) -> Path:
        return self._path
