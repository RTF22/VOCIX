# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec für VOCIX — portable Standalone-App."""

import os
import sys
import importlib

sys.path.insert(0, os.path.join(SPECPATH, "scripts"))
import version_info

block_cipher = None

# faster-whisper Assets (VAD-Modell) und CTranslate2 DLLs müssen mitgebundelt werden
faster_whisper_path = os.path.dirname(importlib.import_module("faster_whisper").__file__)
ctranslate2_path = os.path.dirname(importlib.import_module("ctranslate2").__file__)

a = Analysis(
    ["vocix/main.py"],
    pathex=[],
    binaries=[],
    datas=[
        (".env.example", "."),
        ("LICENSE", "."),
        ("THIRD_PARTY_LICENSES.md", "."),
        ("licenses", "licenses"),
        (os.path.join(faster_whisper_path, "assets"), "faster_whisper/assets"),
        ("vocix/locales", "vocix/locales"),
    ],
    hiddenimports=[
        "faster_whisper",
        "ctranslate2",
        "sounddevice",
        "numpy",
        "keyboard",
        "pystray",
        "PIL",
        "anthropic",
        "dotenv",
        "tkinter",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["hf_xet"],  # abgeschaltet, siehe stt/whisper_stt.py
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VOCIX",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX-Komprimierung deaktiviert — Hauptursache für Defender-FPs (Wacatac.H!ml)
    console=False,  # Kein Konsolenfenster
    icon="logo/vocix.ico",
    version=version_info.build(version_info.project_version(), version_info.project_copyright()),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,  # siehe oben
    upx_exclude=[],
    name="VOCIX",
)
