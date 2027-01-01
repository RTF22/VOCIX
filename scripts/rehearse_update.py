"""Spielt ein Update durch, bevor das Release veröffentlicht ist.

    python scripts/rehearse_update.py --updater updater-1.5.3.py --zip dist/VOCIX-v1.6.0-win-x64.zip --target <Kopie>

Der Updater fragt GitHub nur nach stabilen Releases. Hier läuft deshalb sein
echter Code mit einem ZIP von der Platte: `--updater` ist die updater.py der
alten Version (`git show v1.5.3:vocix/updater.py`), `--target` eine Kopie ihres
Programmordners. Der Helfer tauscht die Dateien aus, sobald dieses Skript endet,
und startet dann VOCIX. Sein Protokoll liegt in %TEMP%\\vocix-update.log.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import shutil
import sys
from pathlib import Path


def _load_updater(path: Path):
    spec = importlib.util.spec_from_file_location("rehearsed_updater", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # braucht @dataclass
    spec.loader.exec_module(module)
    return module


def rehearse(updater_path: Path, zip_path: Path, target: Path, *, spawn: bool = True) -> Path:
    """Startet das Update und liefert den Pfad des Helfers."""
    if not (target / "VOCIX.exe").is_file():
        raise SystemExit(f"Kein VOCIX-Ordner: {target}")
    updater = _load_updater(updater_path)
    updater.is_frozen_bundle = lambda: True

    def download_asset(info, dest_dir, progress_cb=None):
        dest_dir.mkdir(parents=True, exist_ok=True)
        return Path(shutil.copy(zip_path, dest_dir / info.asset_name))

    updater.download_asset = download_asset
    with open(zip_path, "rb") as f:
        sha256 = hashlib.file_digest(f, "sha256").hexdigest()
    info = updater.UpdateInfo(version="0.0.0-probe", url="", notes="", asset_url=zip_path.as_uri(),
                              asset_name=zip_path.name, sha256=sha256)
    return updater.install_update(info, target_dir=target, spawn=spawn)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ("--updater", "--zip", "--target"):
        parser.add_argument(name, type=Path, required=True)
    args = parser.parse_args()
    print("Helfer gestartet:", rehearse(args.updater.resolve(), args.zip.resolve(), args.target.resolve()))
