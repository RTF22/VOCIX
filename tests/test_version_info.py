"""Angaben in den Dateieigenschaften von VOCIX.exe."""
import importlib.util
from pathlib import Path

import pytest

import vocix

_spec = importlib.util.spec_from_file_location(
    "version_info", Path(vocix.__file__).parents[1] / "scripts" / "version_info.py")
version_info = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(version_info)


@pytest.mark.parametrize("version, expected", [
    ("1.6.0", (1, 6, 0, 0)), ("1.6.0-beta.1", (1, 6, 0, 0)), ("2.10.3", (2, 10, 3, 0)),
])
def test_numeric_version(version, expected):
    assert version_info.numeric_version(version) == expected


def test_project_values():
    """Aus denselben Dateien, die auch das Release bestimmen."""
    assert version_info.project_version() == vocix.__version__
    assert version_info.project_copyright() == "Copyright (c) 2026 RTF22"


def test_file_properties():
    pytest.importorskip("PyInstaller")
    text = str(version_info.build("1.6.0-beta.1", "Copyright (c) 2026 RTF22"))
    assert "filevers=(1, 6, 0, 0)" in text
    for name, value in {"ProductName": "VOCIX", "FileDescription": "VOCIX", "CompanyName": "RTF22",
                        "ProductVersion": "1.6.0-beta.1", "LegalCopyright": "Copyright (c) 2026 RTF22",
                        "OriginalFilename": "VOCIX.exe"}.items():
        assert f"StringStruct('{name}', '{value}')" in text or f'StringStruct(u"{name}", u"{value}")' in text \
            or f"StringStruct(u'{name}', u'{value}')" in text
