"""Die Update-Probe benutzt den echten Updater, nur ohne Download."""
import importlib.util
import zipfile
from pathlib import Path

import pytest

from vocix import updater

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("rehearse_update", ROOT / "scripts" / "rehearse_update.py")
rehearse_update = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rehearse_update)


def test_release_is_prepared_in_the_target(tmp_path):
    release = tmp_path / "VOCIX-v9.9.9-win-x64.zip"
    with zipfile.ZipFile(release, "w") as zf:
        zf.writestr("VOCIX/VOCIX.exe", "neu")
    target = tmp_path / "VOCIX"
    target.mkdir()
    with pytest.raises(SystemExit):
        rehearse_update.rehearse(Path(updater.__file__), release, target, spawn=False)
    (target / "VOCIX.exe").write_text("alt")
    helper = rehearse_update.rehearse(Path(updater.__file__), release, target, spawn=False)
    assert helper.is_file()
    helper.unlink()
    assert [p.read_text() for p in target.glob("update-new/**/VOCIX.exe")] == ["neu"]
    assert not updater.is_frozen_bundle(), "nur die geladene Kopie ist verändert"
