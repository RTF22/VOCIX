"""Eintrag von VOCIX in den Windows-Einstellungen unter „Installierte Apps“.

Ihn legt der Installer an (packaging/installer/vocix.iss). Ein Update aus VOCIX
heraus tauscht nur die Programmdateien, dort stünde danach die alte Version, und
winget böte dasselbe Update noch einmal an.
"""
import os
import winreg
from pathlib import Path

# Daran erkennt der Installer eine vorhandene Installation. Nie ändern, sonst
# stünde VOCIX nach dem nächsten Update zweimal unter „Installierte Apps“.
APP_ID = "92500733-206C-4134-A803-CF95D60EB29B"

_UNINSTALL_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{{{APP_ID}}}_is1"


def _normalized(folder: str | Path) -> str:
    return os.path.normcase(os.path.normpath(folder))


def sync_display_version(version: str, app_dir: Path) -> bool:
    """Trägt `version` ein, wenn die Installation in `app_dir` liegt. Liefert
    True, wenn sich der Eintrag geändert hat. Eine portable Kopie daneben lässt
    ihn unberührt."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _UNINSTALL_KEY, 0,
                            winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            if _normalized(winreg.QueryValueEx(key, "InstallLocation")[0]) != _normalized(app_dir):
                return False
            if winreg.QueryValueEx(key, "DisplayVersion")[0] == version:
                return False
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, version)
            return True
    except FileNotFoundError:  # nicht über den Installer installiert
        return False
