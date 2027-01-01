"""Ringpuffer für die letzten Transkriptionen.

Persistiert in `%APPDATA%/VOCIX/history.json`. Thread-safe.
"""
from __future__ import annotations

import logging
import os
import threading
from datetime import datetime
from pathlib import Path

from vocix import safe_json
from vocix.config import APP_DIR

logger = logging.getLogger(__name__)


def _history_file() -> Path:
    appdata = os.getenv("APPDATA")
    base = Path(appdata) if appdata else APP_DIR
    return base / "VOCIX" / "history.json"


HISTORY_FILE = _history_file()

DEFAULT_LIMIT = 20


class History:
    def __init__(self, limit: int = DEFAULT_LIMIT, path: Path | None = None):
        self._limit = max(1, int(limit))
        self._path = path or HISTORY_FILE
        self._lock = threading.RLock()
        self._entries: list[dict] = []
        self._loaded = False
        self._load()

    def _load(self) -> None:
        """Stellt die gespeicherten Einträge vor die bereits vorhandenen.

        Ist die Datei gesperrt, bleibt `_loaded` False: Einträge sammeln sich
        dann nur im Speicher, bis `add` sie mit der Datei zusammenführen kann.
        """
        try:
            data = safe_json.read_json(self._path, list) or []
        except safe_json.UnreadableError as e:
            logger.warning("Failed to read history, keeping entries in memory: %s", e)
            return
        stored = [e for e in data if isinstance(e, dict) and isinstance(e.get("text"), str)]
        if len(stored) < len(data):
            logger.warning("Skipped %d malformed history entries", len(data) - len(stored))
        self._entries = (stored + self._entries)[-self._limit:]
        self._loaded = True

    def _save(self) -> None:
        if not self._loaded:
            return
        try:
            safe_json.write_json(self._path, self._entries)
        except OSError as e:
            logger.warning("Failed to save history: %s", e)

    def add(self, text: str, mode: str) -> None:
        if not text or not text.strip():
            return
        entry = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "mode": mode,
            "text": text,
        }
        with self._lock:
            if not self._loaded:
                self._load()
            self._entries.append(entry)
            if len(self._entries) > self._limit:
                self._entries = self._entries[-self._limit:]
            self._save()

    def entries(self) -> list[dict]:
        """Neueste zuerst."""
        with self._lock:
            return list(reversed(self._entries))

    def clear(self) -> None:
        """Löscht alle Einträge, auch aus der Textdatei von `dump_text` und aus
        beschädigten Fassungen, die `safe_json` beiseitegelegt hat."""
        with self._lock:
            self._entries.clear()
            self._loaded = True  # Alter Stand ist verworfen, nichts zusammenzuführen
            self._save()
            for leftover in (self._path.with_suffix(".txt"),
                             *self._path.parent.glob(f"{self._path.name}*.corrupt-*")):
                try:
                    leftover.unlink(missing_ok=True)
                except OSError as e:
                    logger.warning("Failed to remove %s: %s", leftover.name, e)

    def dump_text(self, path: Path | None = None) -> Path:
        """Schreibt eine menschlich lesbare Textdatei aller Einträge
        (neueste zuerst) und gibt den Pfad zurück."""
        target = path or self._path.with_suffix(".txt")
        with self._lock:
            entries = list(reversed(self._entries))
        lines = [f"VOCIX Verlauf — {len(entries)} Einträge", "=" * 50, ""]
        for e in entries:
            ts = e.get("ts", "")
            mode = e.get("mode", "")
            text = e.get("text", "")
            lines.append(f"[{ts}] ({mode})")
            lines.append(text)
            lines.append("")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("\n".join(lines), encoding="utf-8")
        except OSError as e:
            logger.warning("History text dump failed: %s", e)
        return target
