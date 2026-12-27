"""Ausfallsicheres Lesen und Schreiben kleiner JSON-Dateien.

Gemeinsamer Unterbau für `state.json`, `history.json` und `stats.json`:

- Geschrieben wird in eine temporäre Datei im selben Ordner, die per
  `os.replace` an ihren Platz rückt. Ein Absturz lässt immer die alte oder die
  neue Fassung zurück, nie eine halbe.
- `<name>.bak` ist ein Abbild des letzten gelungenen Schreibvorgangs.
- Eine beschädigte Datei wandert nach `<name>.corrupt-<Zeitstempel>`, an ihre
  Stelle tritt die `.bak`.

Dateiinhalte werden nie geloggt — `state.json` enthält API-Keys. Das Modul hat
keine eigene Sperre; Read-Modify-Write serialisieren die Aufrufer.
"""
from __future__ import annotations

import json
import logging
import os
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

# Virenscanner und Backup-Programme halten Dateien unter Windows oft für einige
# Millisekunden offen. Zusammen < 0,4 s, damit ein UI-Thread nicht hängt.
_RETRY_DELAYS = (0.02, 0.05, 0.1, 0.2)

_MAX_CORRUPT_FILES = 3

# Temporäre Dateien, die älter sind, stammen sicher aus einem Absturz.
_STALE_TEMP_SECONDS = 3600


class UnreadableError(OSError):
    """Die Datei ist da, lässt sich aber gerade nicht lesen oder nicht sichern.

    Anders als bei einer beschädigten Datei ist ihr Inhalt vermutlich in
    Ordnung. Wer diesen Fehler bekommt, darf sie nicht überschreiben.
    """


def read_json(path: Path, expected: type) -> Any | None:
    """Liest `path`; None, wenn die Datei fehlt oder nichts zu retten war.

    Eine beschädigte Datei wird beiseitegelegt und aus der `.bak` ersetzt. Eine
    fehlende Datei holt die `.bak` bewusst nicht zurück: Wer sie löscht, will
    zurücksetzen.
    """
    raw = _read_bytes(path)
    if raw is None:
        return None
    try:
        data = _parse(raw, expected)
    except ValueError as e:
        logger.warning("%s is damaged: %s", path.name, e)
        return _recover(path, raw, expected)
    if not os.path.exists(_backup_path(path)):
        # Bestand aus Versionen ohne .bak: Schutz ab dem ersten Lesen.
        _write_backup(path, raw)
    return data


def read_backup(path: Path, expected: type) -> Any | None:
    """Liest nur die `.bak`, ohne etwas zu verändern — für den Fall, dass
    `path` gerade nicht lesbar ist."""
    try:
        raw = _read_bytes(_backup_path(path))
        return None if raw is None else _parse(raw, expected)
    except (OSError, ValueError) as e:
        logger.warning("Backup of %s is not usable: %s", path.name, e)
        return None


def write_json(path: Path, data: Any, *, ensure_ascii: bool = False) -> None:
    """Ersetzt `path` atomar und zieht die `.bak` nach. Wirft OSError, wenn
    `path` nicht geschrieben werden konnte; die alte Fassung bleibt dann heil."""
    # errors="replace": einzelne Surrogates (halbe Emojis aus LLM-Antworten)
    # lassen sich nicht kodieren und blockierten sonst jedes weitere Speichern.
    raw = json.dumps(data, indent=2, ensure_ascii=ensure_ascii).encode("utf-8", "replace")
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(path, raw)
    # Erst nach dem Erfolg und mit demselben Inhalt: So kostet eine beschädigte
    # Datei nicht einmal die letzte Änderung, und nach einem Zurücksetzen
    # bleiben keine alten API-Keys in der .bak stehen.
    _write_backup(path, raw)
    _remove_stale_temp_files(path)


def _backup_path(path: Path) -> Path:
    return path.with_name(path.name + ".bak")


def _corrupt_path(path: Path) -> Path:
    while True:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        candidate = path.with_name(f"{path.name}.corrupt-{stamp}")
        if not os.path.exists(candidate):
            return candidate


def _retry(action: Callable[[], Any]) -> Any:
    for delay in _RETRY_DELAYS:
        try:
            return action()
        except PermissionError:
            time.sleep(delay)
    return action()


def _read_bytes(path: Path) -> bytes | None:
    try:
        return _retry(path.read_bytes)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise UnreadableError(str(e)) from e


def _parse(raw: bytes, expected: type) -> Any:
    """Wirft ValueError (auch JSONDecodeError, UnicodeDecodeError)."""
    try:
        data = json.loads(raw.decode("utf-8-sig"))  # -sig: BOM aus Editoren
    except RecursionError:
        raise ValueError("nested too deeply") from None
    if not isinstance(data, expected):
        raise ValueError(f"expected {expected.__name__}, got {type(data).__name__}")
    return data


def _write_atomic(path: Path, raw: bytes) -> None:
    # Eindeutiger Name, damit gleichzeitige Schreiber sich nicht die Datei
    # teilen. Kein tempfile.mkstemp: Das versucht es unter Windows in nicht
    # beschreibbaren Ordnern tausendfach, bevor es aufgibt.
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(tmp, "xb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        _retry(lambda: os.replace(tmp, path))
    except BaseException:
        _unlink_quietly(tmp)
        raise


def _write_backup(path: Path, raw: bytes) -> None:
    try:
        _write_atomic(_backup_path(path), raw)
    except OSError as e:
        logger.warning("Failed to update backup of %s: %s", path.name, e)


def _recover(path: Path, raw: bytes, expected: type) -> Any | None:
    """Legt die beschädigte Datei beiseite und stellt die `.bak` wieder her.

    Gelingt das nicht vollständig, bleibt `path` unverändert liegen und es folgt
    UnreadableError — sonst überschriebe der nächste Schreibvorgang das
    Bruchstück oder eine nur gesperrte, noch gute `.bak`.
    """
    backup = _backup_path(path)
    backup_raw = _read_bytes(backup)
    data = None
    if backup_raw is not None:
        try:
            data = _parse(backup_raw, expected)
        except ValueError as e:
            logger.warning("%s is damaged: %s", backup.name, e)
    try:
        if data is None:
            if backup_raw is not None:
                _set_aside(backup)
            _set_aside(path)
            logger.warning("No usable backup of %s, starting empty", path.name)
        else:
            # Kopieren statt verschieben: Zwischen beiden Schritten darf `path`
            # nicht fehlen, ein Absturz sähe sonst aus wie „zurückgesetzt“.
            corrupt = _corrupt_path(path)
            _write_atomic(corrupt, raw)
            try:
                _write_atomic(path, backup_raw)
            except OSError:
                _unlink_quietly(corrupt)
                raise
            logger.warning("%s restored from backup, damaged copy: %s", path.name, corrupt.name)
    except OSError as e:
        raise UnreadableError(f"could not set damaged file aside: {e}") from e
    _prune_corrupt_files(path)
    return data


def _set_aside(path: Path) -> None:
    corrupt = _corrupt_path(path)
    _retry(lambda: os.replace(path, corrupt))
    logger.warning("%s moved to %s", path.name, corrupt.name)


def _prune_corrupt_files(path: Path) -> None:
    for name in (path.name, _backup_path(path).name):
        # Der Zeitstempel im Namen sortiert die ältesten nach vorn.
        for old in sorted(_siblings(path, name + ".corrupt-"))[:-_MAX_CORRUPT_FILES]:
            _unlink_quietly(old)


def _remove_stale_temp_files(path: Path) -> None:
    """Räumt Reste abgestürzter Schreibvorgänge weg (enthalten API-Keys)."""
    limit = time.time() - _STALE_TEMP_SECONDS
    for tmp in _siblings(path, path.name + "."):
        try:
            if tmp.suffix == ".tmp" and tmp.stat().st_mtime < limit:
                tmp.unlink()
        except OSError:
            pass


def _siblings(path: Path, prefix: str) -> list[Path]:
    try:
        return [p for p in path.parent.iterdir() if p.name.startswith(prefix)]
    except OSError:
        return []


def _unlink_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as e:
        logger.warning("Failed to remove %s: %s", path.name, e)
