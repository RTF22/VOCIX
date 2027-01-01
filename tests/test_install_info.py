"""Version in „Installierte Apps“ nach einem Update aus VOCIX heraus."""
import sys
import uuid

import pytest

if sys.platform != "win32":
    pytest.skip("Windows", allow_module_level=True)

import winreg

from vocix import install_info
from vocix.install_info import sync_display_version


@pytest.fixture
def entry(monkeypatch):
    """Deinstallationseintrag unter einem eigenen Testschlüssel."""
    path = rf"Software\VOCIX-Test-{uuid.uuid4()}"
    monkeypatch.setattr(install_info, "_UNINSTALL_KEY", path)

    class Entry:
        def create(self, **values):
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
                for name, value in values.items():
                    winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

        @property
        def version(self):
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                return winreg.QueryValueEx(key, "DisplayVersion")[0]

    yield Entry()
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except FileNotFoundError:
        pass


def test_version_is_updated(entry, tmp_path):
    # Inno Setup hängt einen Backslash an, Groß- und Kleinschreibung zählt nicht
    entry.create(InstallLocation=str(tmp_path).upper() + "\\", DisplayVersion="1.6.0")
    assert sync_display_version("1.6.1", tmp_path)
    assert entry.version == "1.6.1"
    assert not sync_display_version("1.6.1", tmp_path), "stimmt schon"


def test_portable_copy_leaves_the_installed_one_alone(entry, tmp_path):
    entry.create(InstallLocation="C:\\anderswo\\", DisplayVersion="1.6.0")
    assert not sync_display_version("1.6.1", tmp_path)
    assert entry.version == "1.6.0"


def test_not_installed(entry, tmp_path):
    assert not sync_display_version("1.6.1", tmp_path)


def test_incomplete_entry_is_left_alone(entry, tmp_path):
    entry.create(DisplayVersion="1.6.0")
    assert not sync_display_version("1.6.1", tmp_path)


def test_key_belongs_to_the_installer():
    """Inno Setup bildet den Namen aus AppId samt Klammern und „_is1“."""
    assert install_info.APP_ID == "92500733-206C-4134-A803-CF95D60EB29B"  # nie ändern
    assert install_info._UNINSTALL_KEY.endswith(r"\Uninstall\{92500733-206C-4134-A803-CF95D60EB29B}_is1")
