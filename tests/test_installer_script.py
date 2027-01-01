"""Der Installer muss dieselben Kennungen benutzen wie VOCIX selbst."""
import re
from pathlib import Path

import pytest

from vocix import install_info, single_instance, updater

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = (ROOT / "packaging" / "installer" / "vocix.iss").read_text(encoding="utf-8-sig")


def _section(name: str) -> str:
    return re.search(rf"^\[{name}\]\n(.*?)(?=^\[|\Z)", SCRIPT, re.M | re.S).group(1)


@pytest.mark.parametrize("line", [
    # Einfache geschweifte Klammern sind in Inno Setup Konstanten, daher doppelt
    f"AppId={{{{{install_info.APP_ID}}}",
    f"AppMutex={single_instance._MUTEX_NAME}",
    "PrivilegesRequired=lowest",       # Updater und Modelle brauchen Schreibrechte im Programmordner
    "OutputBaseFilename=VOCIX-Setup",  # fester Name für den Link auf vocix.de
])
def test_setup_values(line):
    assert line in _section("Setup").splitlines()


def test_update_keeps_user_files():
    removed = _section("InstallDelete")
    assert r"{app}\_internal" in removed
    for name in updater._USER_ITEMS:
        assert rf"{{app}}\{name}" not in removed


def test_uninstall_removes_known_names_only():
    removed = _section("UninstallDelete")
    for name in ("_internal", "models", "vocix.log*", updater._NEW_DIR, updater._OLD_DIR, updater._TRASH_DIR):
        assert rf'"{{app}}\{name}"' in removed
    # Nie der ganze Ordner: Mit /DIR= kann er auch fremde Dateien enthalten
    assert re.findall(r'Type: (\w+); Name: "\{app\}"', removed) == ["dirifempty"]
    assert ".env" not in removed.replace(".env.example", ""), "enthält API-Keys, darüber entscheidet der Nutzer"
