"""Auto-Update gegen GitHub Releases.

Prüft das neueste stabile Release im Repo RTF22/VOCIX und meldet ein
UpdateInfo zurück, wenn die verfügbare Version höher ist als die laufende
und nicht explizit vom User übersprungen wurde.

Zusätzlich: Download des Release-ZIPs, SHA256-Verifikation und Spawn eines
Helper-Batches, der nach Beenden von VOCIX die Dateien austauscht und neu
startet. Gelingt das nicht, stellt er die alte Version wieder her. Nur sinnvoll
im PyInstaller-Bundle (`sys.frozen`).
"""
from __future__ import annotations

import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib import error, request

logger = logging.getLogger(__name__)

_RELEASES_API = "https://api.github.com/repos/RTF22/VOCIX/releases/latest"
_REQUEST_TIMEOUT = 5.0
_DOWNLOAD_TIMEOUT = 60.0
_ASSET_PATTERN = re.compile(r"^VOCIX-v\d+\.\d+\.\d+-win-x64\.zip$", re.IGNORECASE)


class UpdateCheckError(Exception):
    """Die Prüfung ist gescheitert, der Stand also unbekannt."""


@dataclass(frozen=True)
class UpdateInfo:
    version: str             # normalisiert ohne 'v'-Prefix, z.B. "0.9.0"
    url: str                 # html_url des Release
    notes: str               # Release-Notes (body), kann leer sein
    asset_url: str = ""      # browser_download_url des Win-x64-ZIPs
    asset_name: str = ""     # Dateiname des Assets
    sha256: str | None = None  # erwarteter SHA256 (lowercase hex), wenn von der API geliefert


def _parse_version(tag: str) -> tuple:
    """SemVer-Parser. Gibt einen vergleichbaren Tupel zurück.

    Beispiele:
        'v0.9.0'          -> (0, 9, 0, 1)
        '1.4.0'           -> (1, 4, 0, 1)
        '1.4.0-beta.3'    -> (1, 4, 0, 0, ((1, 'beta'), (0, 3)))
        '1.4.0-rc.1'      -> (1, 4, 0, 0, ((1, 'rc'), (0, 1)))

    Stable-Releases (Index 3 = 1) sortieren über Pre-Releases (Index 3 = 0)
    derselben X.Y.Z-Basis — entspricht SemVer-Precedence (1.4.0-beta.3 < 1.4.0).

    Raised ValueError bei strukturellen Fehlern.
    """
    s = tag.strip()
    if s.startswith(("v", "V")):
        s = s[1:]
    # Pre-Release-Suffix (alles nach erstem '-') abtrennen. Build-Metadata ('+...')
    # ignorieren wir komplett — SemVer-konform irrelevant für Precedence.
    pre = ""
    if "+" in s:
        s = s.split("+", 1)[0]
    if "-" in s:
        s, pre = s.split("-", 1)
    parts = s.split(".")
    if len(parts) != 3:
        raise ValueError(f"Unerwartetes Version-Format: {tag!r}")
    major, minor, patch = (int(p) for p in parts)
    if not pre:
        return (major, minor, patch, 1)
    pre_ids: list[tuple[int, object]] = []
    for ident in pre.split("."):
        if not ident:
            raise ValueError(f"Leerer Pre-Release-Identifier in {tag!r}")
        # Numerische Identifier sortieren unter alphanumerischen (SemVer §11.4.3).
        if ident.isdigit():
            pre_ids.append((0, int(ident)))
        else:
            pre_ids.append((1, ident))
    return (major, minor, patch, 0, tuple(pre_ids))


def _fetch_latest_release(current_version: str) -> dict:
    req = request.Request(
        _RELEASES_API,
        headers={
            "User-Agent": f"VOCIX/{current_version}",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with request.urlopen(req, timeout=_REQUEST_TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8"))
    except (OSError, http.client.HTTPException, ValueError) as e:  # URLError ist ein OSError
        raise UpdateCheckError(str(e)) from e


def _pick_asset(data: dict) -> tuple[str, str, str | None]:
    """Sucht das Win-x64-ZIP im Release. Returnt (url, name, sha256?)."""
    for asset in data.get("assets", []) or []:
        name = asset.get("name", "")
        if _ASSET_PATTERN.match(name):
            url = asset.get("browser_download_url", "") or ""
            digest = asset.get("digest", "") or ""
            sha = None
            if digest.lower().startswith("sha256:"):
                sha = digest.split(":", 1)[1].strip().lower() or None
            return url, name, sha
    return "", "", None


def check_latest(
    current_version: str,
    skip_version: str | None = None,
) -> UpdateInfo | None:
    """Prüft GitHub auf neueres Release.

    Returns:
        UpdateInfo, wenn latest > current und latest != skip_version, sonst None.

    Raises:
        UpdateCheckError, wenn GitHub nicht oder nicht brauchbar antwortet.
    """
    data = _fetch_latest_release(current_version)

    tag = data.get("tag_name", "")
    try:
        latest = _parse_version(tag)
        current = _parse_version(current_version)
    except ValueError as e:
        raise UpdateCheckError(f"Version parse failed: {e}") from e

    if latest <= current:
        return None

    # Anzeigeform: "X.Y.Z" für Stable, "X.Y.Z-pre.id" für Pre-Release.
    # GitHubs /releases/latest filtert prerelease=true ohnehin raus, aber wir
    # rekonstruieren aus dem Tag, damit das Format dem Tag entspricht.
    normalized = tag.lstrip("vV")
    if skip_version and skip_version.lstrip("vV") == normalized:
        logger.info("Update %s skipped by user", normalized)
        return None

    asset_url, asset_name, sha256 = _pick_asset(data)
    return UpdateInfo(
        version=normalized,
        url=data.get("html_url", ""),
        notes=data.get("body", "") or "",
        asset_url=asset_url,
        asset_name=asset_name,
        sha256=sha256,
    )


def check_async(
    current_version: str,
    skip_version: str | None,
    on_update_found: Callable[[UpdateInfo], None],
) -> threading.Thread:
    """Startet Daemon-Thread, ruft Callback nur bei verfügbarem Update."""
    def _run():
        try:
            info = check_latest(current_version, skip_version)
            if info is not None:
                on_update_found(info)
        except UpdateCheckError as e:
            logger.warning("Update check failed: %s", e)
        except Exception as e:
            logger.error("Update thread error: %s", e, exc_info=True)

    thread = threading.Thread(target=_run, name="UpdateChecker", daemon=True)
    thread.start()
    return thread


# ---------------------------------------------------------------------------
# Download / Install
# ---------------------------------------------------------------------------


def is_frozen_bundle() -> bool:
    """True nur, wenn als PyInstaller-Bundle ausgeführt — dann ist Auto-Install
    sinnvoll. Im Source-Run gibt's keine .exe, die ersetzt werden könnte."""
    return bool(getattr(sys, "frozen", False))


def install_dir() -> Path:
    """Verzeichnis, in dem die laufende VOCIX-EXE liegt."""
    return Path(sys.executable).resolve().parent


def download_asset(
    info: UpdateInfo,
    dest_dir: Path,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """Lädt das Release-ZIP. Raised RuntimeError bei Fehlern."""
    if not info.asset_url:
        raise RuntimeError("No asset URL in release")
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / (info.asset_name or "vocix-update.zip")

    req = request.Request(
        info.asset_url,
        headers={"User-Agent": f"VOCIX-updater/{info.version}"},
    )
    try:
        with request.urlopen(req, timeout=_DOWNLOAD_TIMEOUT) as resp, open(target, "wb") as out:
            total = int(resp.headers.get("Content-Length", 0) or 0)
            downloaded = 0
            chunk = 64 * 1024
            while True:
                buf = resp.read(chunk)
                if not buf:
                    break
                out.write(buf)
                downloaded += len(buf)
                if progress_cb is not None:
                    try:
                        progress_cb(downloaded, total)
                    except Exception:
                        pass
    except (error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(f"Download failed: {e}") from e
    return target


def verify_sha256(path: Path, expected: str | None) -> bool:
    """True nur bei Übereinstimmung. Ohne erwarteten Wert gilt die Datei als ungeprüft."""
    if not expected:
        logger.error("No expected SHA256 for %s", path.name)
        return False
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    actual = h.hexdigest().lower()
    expected = expected.strip().lower()
    if actual != expected:
        logger.error("SHA256 mismatch: expected=%s, actual=%s", expected, actual)
        return False
    return True


def _extract_payload(zip_path: Path, work_dir: Path) -> Path:
    """Entpackt das ZIP in work_dir und liefert den Ordner mit den Programmdateien."""
    work_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(work_dir)
    inner = work_dir / "VOCIX"
    if inner.is_dir():
        return inner
    # Fallback: ZIP enthält Inhalt direkt ohne VOCIX-Wrapper
    return work_dir


# Arbeitsordner im Programmordner. Auf demselben Laufwerk genügt zum Austausch
# ein Umbenennen, und das gelingt ganz oder gar nicht.
_NEW_DIR = "update-new"    # entpacktes Release, nach einem Fehlschlag leer
_OLD_DIR = "update-old"    # bisherige Version, bis die neue läuft
_TRASH_DIR = "update-trash"

# Gehören dem Nutzer und werden auch dann nicht ersetzt, wenn ein Release sie enthält
_USER_ITEMS = frozenset({".env", "models", "vocix.log"})


def _program_items(staging: Path) -> list[str]:
    """Namen der obersten Ebene, die der Helfer austauscht. Alles andere im
    Programmordner bleibt unberührt. `_internal` zuerst: Hält noch jemand eine
    DLL offen, scheitert der Austausch, bevor sich etwas geändert hat."""
    names = [p.name for p in staging.iterdir() if p.name.lower() not in _USER_ITEMS]
    for name in names:
        # Die Namen stehen im Helfer in einer for-Liste
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+", name):
            raise RuntimeError(f"Unexpected file name in release: {name!r}")
    return sorted(names, key=lambda n: (n != "_internal", n.lower().endswith(".exe"), n))


# Reines ASCII ohne eingesetzte Werte: cmd liest Batch-Dateien in der
# OEM-Codepage, Umlaute oder „Łukasz" gingen dabei verloren. Alle Pfade kommen
# deshalb als Umgebungsvariablen (Unicode) vom Aufrufer, siehe _helper_env().
# %VAR% nur innerhalb von Anführungszeichen verwenden, auch bei echo — sonst
# zerlegt ein & oder ) im Pfad die Zeile. Delayed Expansion bleibt aus, damit !
# im Pfad erhalten bleibt.
#
# Ablauf: alte Dateien nach update-old, neue an ihre Stelle, neue Version
# starten. Scheitert etwas davon, kommt die alte zurück. update-old räumt die
# neue Version weg, sobald sie läuft (finish_update), der Helfer wartet darauf.
_HELPER_BATCH = r"""@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "SYS=%SystemRoot%\System32"
set "POWERSHELL=%SYS%\WindowsPowerShell\v1.0\powershell.exe"
set "LOG=%TEMP%\vocix-update.log"
set "NEW=%VOCIX_UPDATE_TARGET%\update-new"
set "OLD=%VOCIX_UPDATE_TARGET%\update-old"
set "TRIES=0"
set "UNDO=0"

echo [%date% %time%] Updater gestartet, warte auf PID %VOCIX_UPDATE_PID% > "%LOG%"
echo Quelle: "%VOCIX_UPDATE_STAGING%" >> "%LOG%"
echo Ziel: "%VOCIX_UPDATE_TARGET%" >> "%LOG%"

"%POWERSHELL%" -NoProfile -ExecutionPolicy Bypass -Command "try { Wait-Process -Id %VOCIX_UPDATE_PID% -Timeout 30 -ErrorAction Stop } catch { }" >>"%LOG%" 2>&1

"%POWERSHELL%" -NoProfile -ExecutionPolicy Bypass -Command "if (Get-Process -Id %VOCIX_UPDATE_PID% -ErrorAction SilentlyContinue) { Stop-Process -Id %VOCIX_UPDATE_PID% -Force }" >>"%LOG%" 2>&1

"%SYS%\timeout.exe" /t 2 /nobreak >NUL

echo [%date% %time%] VOCIX beendet, tausche Dateien aus >> "%LOG%"
rd /s /q "%OLD%" 2>NUL

:swap
set /a TRIES+=1
for %%F in (%VOCIX_UPDATE_ITEMS%) do if not exist "%VOCIX_UPDATE_STAGING%\%%F" goto swap_failed
if not exist "%OLD%" md "%OLD%" >>"%LOG%" 2>&1
for %%F in (%VOCIX_UPDATE_ITEMS%) do (
  if exist "%VOCIX_UPDATE_TARGET%\%%F" move /Y "%VOCIX_UPDATE_TARGET%\%%F" "%OLD%\%%F" >>"%LOG%" 2>&1 || goto swap_failed
  move /Y "%VOCIX_UPDATE_STAGING%\%%F" "%VOCIX_UPDATE_TARGET%\%%F" >>"%LOG%" 2>&1 || goto swap_failed
)
rd /s /q "%NEW%" 2>NUL

echo [%date% %time%] Starte die neue Version >> "%LOG%"
"%POWERSHELL%" -NoProfile -ExecutionPolicy Bypass -Command "$dir = $env:VOCIX_UPDATE_TARGET; $old = [IO.Path]::Combine($dir, 'update-old'); try { $p = Start-Process -FilePath ([IO.Path]::Combine($dir, $env:VOCIX_UPDATE_EXE)) -WorkingDirectory $dir -PassThru -ErrorAction Stop } catch { Write-Output $_.Exception.Message; exit 42 }; $null = $p.Handle; $end = (Get-Date).AddMinutes(10); while (-not $p.HasExited -and [IO.Directory]::Exists($old) -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 300 }; if ($p.HasExited -and $p.ExitCode -ne 0 -and [IO.Directory]::Exists($old)) { exit 42 }; if ($p.HasExited) { exit 0 }; exit 43" >>"%LOG%" 2>&1
set "RC=%errorlevel%"
if "%RC%"=="42" goto start_failed
rem 0: schon wieder beendet, 43: laeuft und raeumt selbst auf, sonst: PowerShell gesperrt
if "%RC%"=="0" rd /s /q "%OLD%" 2>NUL
if "%RC%"=="0" goto cleanup
if "%RC%"=="43" goto cleanup
echo [%date% %time%] PowerShell nicht nutzbar, Code %RC% >> "%LOG%"
goto launch

:start_failed
echo [%date% %time%] Die neue Version startet nicht, stelle die alte wieder her >> "%LOG%"
set "TRIES=3"

:swap_failed
echo [%date% %time%] Austausch nicht gelungen, Versuch %TRIES% von 3 >> "%LOG%"

:undo
set /a UNDO+=1
if not exist "%VOCIX_UPDATE_STAGING%" md "%VOCIX_UPDATE_STAGING%" >>"%LOG%" 2>&1
for %%F in (%VOCIX_UPDATE_ITEMS%) do if exist "%OLD%\%%F" (
  if exist "%VOCIX_UPDATE_TARGET%\%%F" move /Y "%VOCIX_UPDATE_TARGET%\%%F" "%VOCIX_UPDATE_STAGING%\%%F" >>"%LOG%" 2>&1
  if not exist "%VOCIX_UPDATE_TARGET%\%%F" move /Y "%OLD%\%%F" "%VOCIX_UPDATE_TARGET%\%%F" >>"%LOG%" 2>&1
)
rem Ohne /s: gelingt nur, wenn nichts mehr zurueckzuholen ist
rd "%OLD%" 2>NUL
if not exist "%OLD%" goto undone
if %UNDO% GEQ 10 goto undone
"%SYS%\timeout.exe" /t 2 /nobreak >NUL
goto undo

:undone
if %TRIES% GEQ 3 goto give_up
"%SYS%\timeout.exe" /t 2 /nobreak >NUL
goto swap

:give_up
echo [%date% %time%] Update abgebrochen, starte die vorhandene Version >> "%LOG%"
rem Der leere Ordner sagt VOCIX beim Start, dass das Update gescheitert ist
rd /s /q "%NEW%" 2>NUL
if not exist "%NEW%" md "%NEW%" 2>NUL

:launch
if not exist "%VOCIX_UPDATE_TARGET%\%VOCIX_UPDATE_EXE%" goto no_exe
echo [%date% %time%] Starte "%VOCIX_UPDATE_TARGET%\%VOCIX_UPDATE_EXE%" >> "%LOG%"
start "" "%VOCIX_UPDATE_TARGET%\%VOCIX_UPDATE_EXE%"
goto cleanup

:no_exe
echo [%date% %time%] Nicht gefunden: "%VOCIX_UPDATE_TARGET%\%VOCIX_UPDATE_EXE%" >> "%LOG%"

:cleanup
echo [%date% %time%] Fertig >> "%LOG%"
endlocal
(goto) 2>nul & del "%~f0"
"""


def _write_helper_batch(pid: int) -> Path:
    """Schreibt den Helper-Batch in %TEMP% und gibt seinen Pfad zurück."""
    temp = Path(tempfile.gettempdir()) / f"vocix-update-{pid}.bat"
    temp.write_text(_HELPER_BATCH, encoding="ascii")
    return temp


def _helper_env(staging: Path, target: Path, exe_name: str, pid: int) -> dict[str, str]:
    """Umgebung für den Helper-Batch: die eigene plus dessen Parameter."""
    return {
        **os.environ,
        "VOCIX_UPDATE_PID": str(pid),
        "VOCIX_UPDATE_STAGING": str(staging),
        "VOCIX_UPDATE_TARGET": str(target),
        "VOCIX_UPDATE_EXE": exe_name,
        "VOCIX_UPDATE_ITEMS": " ".join(_program_items(staging)),
    }


def install_update(
    info: UpdateInfo,
    progress_cb: Callable[[int, int], None] | None = None,
    target_dir: Path | None = None,
    exe_name: str = "VOCIX.exe",
    spawn: bool = True,
) -> Path:
    """Vollständiger Update-Flow: Download → SHA256 → Extract → Helper-Batch.

    Das Release wird schon hier in den Programmordner entpackt. Fehlende
    Schreibrechte oder ein voller Datenträger fallen so auf, solange die alte
    Version noch läuft.

    Bei Erfolg ist der Helper-Batch gestartet (sofern spawn=True) und der Caller
    sollte die App sauber beenden, damit der Helper die Dateien austauschen
    kann. Returnt den Pfad zum geschriebenen Batch.
    """
    if not is_frozen_bundle():
        raise RuntimeError("Auto-Update nur im PyInstaller-Bundle verfügbar")
    if not info.sha256:
        raise RuntimeError("Release without SHA256 checksum, refusing to install")

    target = (target_dir or install_dir()).resolve()
    new_dir = target / _NEW_DIR
    work_root = Path(tempfile.mkdtemp(prefix=f"vocix-update-{info.version}-"))
    try:
        zip_path = download_asset(info, work_root, progress_cb=progress_cb)
        if not verify_sha256(zip_path, info.sha256):
            raise RuntimeError("SHA256-Verifikation fehlgeschlagen")

        shutil.rmtree(new_dir, ignore_errors=True)
        staging = _extract_payload(zip_path, new_dir)
        if not (staging / exe_name).is_file():
            raise RuntimeError(f"Release does not contain {exe_name}")
        pid = os.getpid()
        env = _helper_env(staging, target, exe_name, pid)
        batch = _write_helper_batch(pid)
        if spawn:
            _spawn_detached(batch, env)
        return batch
    except Exception:
        # Im Erfolgsfall macht das der Helfer
        shutil.rmtree(new_dir, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(work_root, ignore_errors=True)


def finish_update() -> bool | None:
    """Räumt nach einem Update auf. Aufrufen, sobald die App läuft: Bis dahin
    hält der Helfer die alte Version bereit.

    Liefert True nach einem gelungenen Update, False nach einem gescheiterten
    und None, wenn es keines gab.
    """
    if not is_frozen_bundle():
        return None
    folder = install_dir()
    old, new, trash = (folder / name for name in (_OLD_DIR, _NEW_DIR, _TRASH_DIR))
    result = True if old.exists() else False if new.exists() else None
    shutil.rmtree(trash, ignore_errors=True)
    if old.exists():
        # Erst umbenennen: Aus einem halb gelöschten Ordner könnte der Helfer
        # die alte Version nicht wiederherstellen.
        try:
            old.rename(trash)
        except OSError as e:
            logger.warning("Failed to remove the previous version: %s", e)
    for leftover in (trash, new):
        shutil.rmtree(leftover, ignore_errors=True)
    return result


def _spawn_detached(batch: Path, env: dict[str, str]) -> None:
    """Startet den Batch losgelöst, ohne sichtbares Fenster."""
    flags = 0
    if os.name == "nt":
        # CREATE_NO_WINDOW. Nicht mit DETACHED_PROCESS kombinieren —
        # die Flags sind laut Win32-Doku mutually exclusive und führen
        # sonst zu undefiniertem Verhalten (sichtbare Console).
        flags = 0x08000000
    # Auch der Batch-Pfad geht als Variable an cmd: Direkt in der Befehlszeile
    # würden & ( ) und %NAME% darin ausgewertet. /d ignoriert AutoRun-Einträge.
    # stdin nicht umleiten, sonst bricht timeout.exe sofort ab, statt zu warten.
    cmd = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "cmd.exe")
    subprocess.Popen(
        f'"{cmd}" /d /v:off /s /c ""%VOCIX_UPDATE_BATCH%""',
        env={**env, "VOCIX_UPDATE_BATCH": str(batch)},
        creationflags=flags,
        close_fds=True,
        shell=False,
    )
