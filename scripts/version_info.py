"""Versionsangaben für die Dateieigenschaften von VOCIX.exe (von vocix.spec benutzt).

`python scripts/version_info.py` gibt Version und Zahlenversion für den Installer aus.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def project_version() -> str:
    """`__version__`, ohne das Paket zu importieren."""
    source = (ROOT / "vocix" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'^__version__ = "([^"]+)"', source, re.M).group(1)


def project_copyright() -> str:
    return re.search(r"^Copyright .+$", (ROOT / "LICENSE").read_text(encoding="utf-8"), re.M).group(0).strip()


def numeric_version(version: str) -> tuple[int, int, int, int]:
    """Windows kennt nur vier Zahlen: „1.6.0-beta.1“ wird zu (1, 6, 0, 0)."""
    major, minor, patch = (int(part) for part in version.split("-")[0].split("."))
    return major, minor, patch, 0


def build(version: str, copyright_line: str):
    """Liefert die `VSVersionInfo` für PyInstaller."""
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )

    numbers = numeric_version(version)
    values = {
        "CompanyName": "RTF22",
        "FileDescription": "VOCIX",  # so heißt VOCIX im Task-Manager
        "FileVersion": version,
        "InternalName": "VOCIX",
        "LegalCopyright": copyright_line,
        "OriginalFilename": "VOCIX.exe",
        "ProductName": "VOCIX",
        "ProductVersion": version,
    }
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[
            StringFileInfo([StringTable("040904B0", [StringStruct(k, v) for k, v in values.items()])]),
            VarFileInfo([VarStruct("Translation", [0x0409, 0x04B0])]),
        ],
    )


if __name__ == "__main__":
    print(project_version(), ".".join(map(str, numeric_version(project_version()))))
