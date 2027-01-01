"""Prüft, woher die Dateien im Windows-Paket stammen.

    <Python der Build-Umgebung> scripts/check_bundle.py build/vocix/COLLECT-00.toc

Mit vollem PATH hat PyInstaller schon DLLs aus einem Android-JDK eingepackt.
Erlaubt sind nur das Projekt, die Build-Umgebung, ihr Python und System32.
"""
from __future__ import annotations

import ast
import os
import sys
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parent.parent


def _sources(node) -> list[str]:
    """Alle absoluten Pfade im verschachtelten Inhalt der TOC-Datei."""
    if isinstance(node, str):
        return [node] if PureWindowsPath(node).is_absolute() else []
    if isinstance(node, (list, tuple)):
        return [path for child in node for path in _sources(child)]
    return []


def foreign_sources(toc: str, allowed: list[str]) -> list[str]:
    """Quellpfade aus `toc`, die in keinem der Ordner `allowed` liegen."""
    folders = [PureWindowsPath(folder) for folder in allowed]
    return [path for path in _sources(ast.literal_eval(toc))
            if not any(PureWindowsPath(path).is_relative_to(folder) for folder in folders)]


def main(args: list[str]) -> int:
    toc = Path(args[0]).read_text(encoding="utf-8")
    total = len(_sources(ast.literal_eval(toc)))
    system32 = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32")
    foreign = foreign_sources(toc, [str(ROOT), sys.prefix, sys.base_prefix, system32, *args[1:]])
    for path in foreign:
        print(f"Fremde Datei im Paket: {path}")
    print(f"{total} Dateien geprüft, {len(foreign)} aus fremden Ordnern")
    return 1 if foreign or not total else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
