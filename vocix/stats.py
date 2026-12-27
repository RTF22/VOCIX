"""Aggregierte Nutzungsstatistik (Diktate pro Tag/Modus, Wortzahl).

Persistiert in `%APPDATA%/VOCIX/stats.json`. Thread-safe.
"""
from __future__ import annotations

import logging
import os
import re
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from vocix import safe_json
from vocix.config import APP_DIR

logger = logging.getLogger(__name__)


def _stats_file() -> Path:
    appdata = os.getenv("APPDATA")
    base = Path(appdata) if appdata else APP_DIR
    return base / "VOCIX" / "stats.json"


STATS_FILE = _stats_file()

# Anschläge pro Minute beim Tippen — Annahme für gesparte-Zeit-Schätzung
TYPING_CHARS_PER_MINUTE = 200


def _word_count(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text, flags=re.UNICODE))


def _count(value: object) -> int:
    """Zähler aus der Datei — auch als Text; Unbrauchbares zählt als 0."""
    try:
        return int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError, OverflowError):
        return 0


def _clean_day(day: dict) -> dict:
    modes = day.get("modes")
    return {
        **day,
        "words": _count(day.get("words")),
        "chars": _count(day.get("chars")),
        "dictations": _count(day.get("dictations")),
        "modes": {m: _count(c) for m, c in modes.items()} if isinstance(modes, dict) else {},
    }


class Stats:
    def __init__(self, path: Path | None = None):
        self._path = path or STATS_FILE
        self._lock = threading.RLock()
        self._data: dict = {}
        self._loaded = False
        self._load()

    def _load(self) -> None:
        """Übernimmt die gespeicherten Tage und zählt bereits Erfasstes dazu.

        Ist die Datei gesperrt, bleibt `_loaded` False: Gezählt wird dann nur im
        Speicher, bis `record` beides zusammenführen kann.
        """
        try:
            data = safe_json.read_json(self._path, dict) or {}
        except safe_json.UnreadableError as e:
            logger.warning("Failed to read stats, counting in memory: %s", e)
            return
        pending = self._data
        self._data = {k: _clean_day(day) for k, day in data.items() if isinstance(day, dict)}
        if len(self._data) < len(data):
            logger.warning("Skipped %d malformed stats entries", len(data) - len(self._data))
        for day_str, day in pending.items():
            self._add(day_str, day["words"], day["chars"], day["dictations"], day["modes"])
        self._loaded = True

    def _add(self, day_str: str, words: int, chars: int, dictations: int,
             modes: dict[str, int]) -> None:
        day = self._data.setdefault(day_str, {
            "words": 0, "chars": 0, "dictations": 0, "modes": {},
        })
        day["words"] += words
        day["chars"] += chars
        day["dictations"] += dictations
        for mode, count in modes.items():
            day["modes"][mode] = day["modes"].get(mode, 0) + count

    def _save(self) -> None:
        if not self._loaded:
            return
        try:
            safe_json.write_json(self._path, self._data)
        except OSError as e:
            logger.warning("Failed to save stats: %s", e)

    def record(self, text: str, mode: str) -> None:
        if not text:
            return
        words = _word_count(text)
        chars = len(text)
        today = date.today().isoformat()
        with self._lock:
            if not self._loaded:
                self._load()
            self._add(today, words, chars, 1, {mode: 1})
            self._save()

    def reset(self) -> None:
        with self._lock:
            self._data.clear()
            self._loaded = True  # Alter Stand ist verworfen, nichts zusammenzuführen
            self._save()

    # --- Aggregationen ---

    def _sum_range(self, days: int) -> dict:
        cutoff = date.today() - timedelta(days=days - 1)
        words = chars = dictations = 0
        modes: dict[str, int] = {}
        with self._lock:
            for day_str, day in self._data.items():
                try:
                    d = datetime.strptime(day_str, "%Y-%m-%d").date()
                except ValueError:
                    continue
                if d < cutoff:
                    continue
                words += int(day.get("words", 0))
                chars += int(day.get("chars", 0))
                dictations += int(day.get("dictations", 0))
                for m, c in day.get("modes", {}).items():
                    modes[m] = modes.get(m, 0) + int(c)
        return {"words": words, "chars": chars, "dictations": dictations, "modes": modes}

    def today(self) -> dict:
        return self._sum_range(1)

    def week(self) -> dict:
        return self._sum_range(7)

    def total(self) -> dict:
        words = chars = dictations = 0
        modes: dict[str, int] = {}
        with self._lock:
            for day in self._data.values():
                words += int(day.get("words", 0))
                chars += int(day.get("chars", 0))
                dictations += int(day.get("dictations", 0))
                for m, c in day.get("modes", {}).items():
                    modes[m] = modes.get(m, 0) + int(c)
        return {"words": words, "chars": chars, "dictations": dictations, "modes": modes}

    @staticmethod
    def estimated_minutes_saved(chars: int) -> float:
        if chars <= 0:
            return 0.0
        return chars / TYPING_CHARS_PER_MINUTE
