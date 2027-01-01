"""Tests für state.json: Absturz beim Schreiben, beschädigte und gesperrte Datei (#45)."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest

from vocix import config as config_module

SECRET = "sk-ant-GEHEIM-0123456789"
FULL_STATE = {
    "language": "en",
    "whisper_model": "medium",
    "llm": {"providers": {"anthropic": {"api_key": SECRET}}},
    "hotkey_record": "f9",
}


@pytest.fixture
def isolated_state(monkeypatch, tmp_path):
    state_file = tmp_path / "state.json"
    monkeypatch.setattr(config_module, "STATE_FILE", state_file)
    return state_file


def _read(path: Path):
    """Gespeicherter Stand, API-Keys entschlüsselt (siehe test_secret_storage)."""
    return config_module._decrypt_keys(json.loads(path.read_text(encoding="utf-8")))


def _backup(state_file: Path) -> Path:
    return state_file.with_name(state_file.name + ".bak")


def _corrupt_files(state_file: Path) -> list[Path]:
    return sorted(state_file.parent.glob(state_file.name + ".corrupt-*"))


def _tmp_files(state_file: Path) -> list[Path]:
    return sorted(state_file.parent.glob("*.tmp"))


def _deny(monkeypatch, name: str, target: Path, times: int | None = None):
    """Lässt `Path.<name>` für `target` mit PermissionError scheitern."""
    original = getattr(Path, name)
    calls = {"n": 0}

    def _denied(self, *args, **kwargs):
        if self == target and (times is None or calls["n"] < times):
            calls["n"] += 1
            raise PermissionError(13, "gesperrt", str(self))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, name, _denied)
    return calls


# --- Beschädigte Datei ---------------------------------------------------

DAMAGE = {
    "abgeschnitten": lambda raw: raw[:60],
    "leer": lambda raw: b"",
    "nullbytes": lambda raw: b"\0" * len(raw),
    "nicht-utf8": lambda raw: '{"language": "en", "x": "Grüße"}'.encode("latin-1"),
    "liste-statt-objekt": lambda raw: b'["language", "en"]',
    "null": lambda raw: b"null",
    "zu-tief-verschachtelt": lambda raw: b"[" * 200_000,
}


@pytest.mark.parametrize("damage", DAMAGE.values(), ids=DAMAGE.keys())
def test_damaged_state_keeps_all_other_values(isolated_state, damage):
    config_module.save_state(FULL_STATE)
    broken = damage(isolated_state.read_bytes())
    isolated_state.write_bytes(broken)

    with config_module.update_state() as s:
        s["translate_to_english"] = True

    assert _read(isolated_state) == {**FULL_STATE, "translate_to_english": True}
    # Beschädigte Fassung bleibt zur Rettung von Hand erhalten
    assert [p.read_bytes() for p in _corrupt_files(isolated_state)] == [broken]


@pytest.mark.parametrize("damage", DAMAGE.values(), ids=DAMAGE.keys())
def test_damaged_state_without_backup_does_not_stop_start(isolated_state, tmp_path, damage):
    broken = damage(json.dumps(FULL_STATE).encode("utf-8"))
    isolated_state.write_bytes(broken)

    cfg = config_module.Config.load(env_file=tmp_path / "fehlt.env")

    assert isinstance(cfg, config_module.Config)
    assert config_module.load_state() == {"language": "de"}
    assert [p.read_bytes() for p in _corrupt_files(isolated_state)] == [broken]


def test_start_uses_restored_settings(isolated_state, tmp_path):
    config_module.save_state(FULL_STATE)
    isolated_state.write_bytes(isolated_state.read_bytes()[:60])

    cfg = config_module.Config.load(env_file=tmp_path / "fehlt.env")

    assert cfg.hotkey_record == "f9"
    assert cfg.llm == FULL_STATE["llm"]
    # Auch jeder weitere Lesezugriff sieht den wiederhergestellten Stand
    assert config_module.load_state() == FULL_STATE
    assert _read(isolated_state) == FULL_STATE
    assert len(_corrupt_files(isolated_state)) == 1


def test_damaged_state_and_damaged_backup_yield_empty(isolated_state):
    config_module.save_state(FULL_STATE)
    isolated_state.write_bytes(b'{"haupt')
    _backup(isolated_state).write_bytes(b'{"sicherung')

    with config_module.update_state() as s:
        assert s == {}
        s["language"] = "de"

    assert _read(isolated_state) == {"language": "de"}
    assert _read(_backup(isolated_state)) == {"language": "de"}
    # Beide Bruchstücke bleiben liegen, sie können noch API-Keys enthalten
    kept = {p.read_bytes() for p in isolated_state.parent.glob("*.corrupt-*")}
    assert kept == {b'{"haupt', b'{"sicherung'}


def test_backup_is_never_replaced_by_damaged_file(isolated_state):
    config_module.save_state(FULL_STATE)
    for _ in range(3):
        isolated_state.write_bytes(b'{"kaputt')
        assert config_module.load_state() == FULL_STATE
        assert _read(_backup(isolated_state)) == FULL_STATE


def test_upgrade_gets_backup_on_first_read(isolated_state):
    """Vor #45 gab es keine .bak — der Schutz soll nicht erst nach der ersten
    Änderung greifen."""
    isolated_state.write_text(json.dumps(FULL_STATE), encoding="utf-8")
    assert config_module.load_state() == FULL_STATE

    isolated_state.write_bytes(b'{"von Hand verschrieben')
    assert config_module.load_state() == FULL_STATE


def test_corrupt_files_do_not_pile_up(isolated_state):
    config_module.save_state(FULL_STATE)
    for i in range(8):
        isolated_state.write_text(f"kaputt {i}", encoding="utf-8")
        config_module.load_state()

    kept = [p.read_text(encoding="utf-8") for p in _corrupt_files(isolated_state)]
    assert kept == ["kaputt 5", "kaputt 6", "kaputt 7"]


def test_utf8_with_bom_is_readable(isolated_state):
    isolated_state.write_text(json.dumps(FULL_STATE), encoding="utf-8-sig")
    assert config_module.load_state() == FULL_STATE
    assert _corrupt_files(isolated_state) == []


def test_missing_file_yields_empty_despite_backup(isolated_state):
    """Wer state.json löscht, will zurücksetzen — die .bak holt nichts zurück."""
    config_module.save_state(FULL_STATE)
    isolated_state.unlink()
    assert config_module.load_state() == {}


def test_missing_folder(monkeypatch, tmp_path):
    state_file = tmp_path / "neu" / "VOCIX" / "state.json"
    monkeypatch.setattr(config_module, "STATE_FILE", state_file)
    assert config_module.load_state() == {}
    assert not state_file.parent.exists()
    with config_module.update_state() as s:
        s["language"] = "en"
    assert _read(state_file) == {"language": "en"}


def test_factory_reset_leaves_no_keys_in_backup(isolated_state):
    config_module.save_state(FULL_STATE)
    config_module.save_state({})
    assert _read(isolated_state) == {}
    assert _read(_backup(isolated_state)) == {}  # auch kein verschlüsselter Key mehr


def test_log_contains_no_content(isolated_state, caplog):
    caplog.set_level(logging.DEBUG)
    config_module.save_state(FULL_STATE)
    for broken in (
        json.dumps(FULL_STATE)[:-5].encode("utf-8"),
        json.dumps([SECRET]).encode("utf-8"),
        f'{{"k": "{SECRET}ü"}}'.encode("latin-1"),
    ):
        isolated_state.write_bytes(broken)
        config_module.load_state()
    assert "state.json" in caplog.text
    assert "GEHEIM" not in caplog.text


# --- Absturz und Fehler beim Schreiben -----------------------------------

def test_failure_before_replace_keeps_old_state(isolated_state, monkeypatch):
    config_module.save_state(FULL_STATE)

    def _broken_replace(src, dst):
        raise OSError(28, "Datenträger voll")

    with monkeypatch.context() as m:
        m.setattr(os, "replace", _broken_replace)
        with config_module.update_state() as s:   # geloggt, nicht geraised
            s["language"] = "de"

    assert _read(isolated_state) == FULL_STATE
    assert _read(_backup(isolated_state)) == FULL_STATE
    assert _tmp_files(isolated_state) == []


def test_process_killed_before_replace_keeps_old_state(isolated_state):
    """Echter Prozessabbruch zwischen Schreiben und os.replace."""
    config_module.save_state(FULL_STATE)
    script = textwrap.dedent("""
        import os, sys
        from pathlib import Path
        from vocix import config
        config.STATE_FILE = Path(sys.argv[1])
        os.replace = lambda src, dst: os._exit(42)
        with config.update_state() as s:
            s["language"] = "de"
    """)
    env = {**os.environ, "APPDATA": str(isolated_state.parent / "appdata")}
    result = subprocess.run(
        [sys.executable, "-c", script, str(isolated_state)],
        cwd=Path(__file__).resolve().parent.parent, env=env, timeout=60,
    )
    assert result.returncode == 42
    assert config_module.load_state() == FULL_STATE

    # Der Rest des Abbruchs enthält API-Keys und wird später aufgeräumt
    leftovers = _tmp_files(isolated_state)
    assert len(leftovers) == 1
    os.utime(leftovers[0], (1, 1))
    config_module.save_state(FULL_STATE)
    assert _tmp_files(isolated_state) == []


def test_replace_is_retried_when_file_is_briefly_open(isolated_state, monkeypatch):
    config_module.save_state(FULL_STATE)
    real_replace = os.replace
    calls = {"n": 0}

    def _busy_replace(src, dst):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(13, "Virenscanner")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _busy_replace)
    with config_module.update_state() as s:
        s["language"] = "de"

    assert calls["n"] > 2
    assert _read(isolated_state)["language"] == "de"


def test_unserializable_state_leaves_file_untouched(isolated_state):
    config_module.save_state(FULL_STATE)
    with pytest.raises(TypeError):
        config_module.save_state({"x": object()})
    assert _read(isolated_state) == FULL_STATE
    assert _tmp_files(isolated_state) == []


def test_exception_in_update_block_saves_nothing(isolated_state):
    config_module.save_state(FULL_STATE)
    with pytest.raises(RuntimeError):
        with config_module.update_state() as s:
            s["language"] = "de"
            raise RuntimeError("abgebrochen")
    assert _read(isolated_state) == FULL_STATE


def test_parallel_updates_during_damage_lose_nothing(isolated_state):
    config_module.save_state(FULL_STATE)
    isolated_state.write_bytes(isolated_state.read_bytes()[:60])
    barrier = threading.Barrier(4)

    def writer(prefix: str):
        barrier.wait()
        for i in range(10):
            with config_module.update_state() as s:
                s[f"{prefix}_{i}"] = i

    threads = [threading.Thread(target=writer, args=(p,)) for p in "abcd"]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    data = _read(isolated_state)
    assert {k: data[k] for k in FULL_STATE} == FULL_STATE
    assert len(data) == len(FULL_STATE) + 40
    assert _read(_backup(isolated_state)) == data
    assert _tmp_files(isolated_state) == []


# --- Gesperrte Datei -----------------------------------------------------

def test_locked_state_is_not_overwritten(isolated_state, monkeypatch):
    """Hier lässt sich nur das Lesen nicht ausführen, das Ersetzen schon —
    genau dann ginge ohne Schutz alles verloren."""
    isolated_state.write_text(json.dumps(FULL_STATE), encoding="utf-8")
    with monkeypatch.context() as m:
        _deny(m, "read_bytes", isolated_state)
        _deny(m, "read_text", isolated_state)
        with config_module.update_state() as s:
            s["translate_to_english"] = True

    assert _read(isolated_state) == FULL_STATE
    assert _corrupt_files(isolated_state) == []


def test_locked_state_reads_backup(isolated_state, monkeypatch, tmp_path):
    config_module.save_state(FULL_STATE)
    _deny(monkeypatch, "read_bytes", isolated_state)
    _deny(monkeypatch, "read_text", isolated_state)
    cfg = config_module.Config.load(env_file=tmp_path / "fehlt.env")
    assert cfg.hotkey_record == "f9"


def test_briefly_locked_state_is_retried(isolated_state, monkeypatch):
    config_module.save_state(FULL_STATE)
    with monkeypatch.context() as m:
        _deny(m, "read_bytes", isolated_state, times=2)
        _deny(m, "read_text", isolated_state, times=2)
        with config_module.update_state() as s:
            s["translate_to_english"] = True
    assert _read(isolated_state) == {**FULL_STATE, "translate_to_english": True}


def test_damaged_state_with_locked_backup_is_left_alone(isolated_state, monkeypatch):
    """Sonst überschriebe der nächste Schreibvorgang die noch gute .bak."""
    config_module.save_state(FULL_STATE)
    isolated_state.write_bytes(b'{"kaputt')
    with monkeypatch.context() as m:
        _deny(m, "read_bytes", _backup(isolated_state))
        with config_module.update_state() as s:
            s["translate_to_english"] = True
    assert config_module.load_state() == FULL_STATE


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-Dateisperre")
def test_real_exclusive_lock_on_windows(isolated_state):
    import ctypes
    from ctypes import wintypes

    config_module.save_state(FULL_STATE)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    # GENERIC_READ, keine Freigabe (dwShareMode=0), OPEN_EXISTING
    handle = kernel32.CreateFileW(str(isolated_state), 0x80000000, 0, None, 3, 0, None)
    assert handle not in (None, wintypes.HANDLE(-1).value)
    try:
        assert config_module.load_state() == FULL_STATE   # aus der .bak
        with config_module.update_state() as s:
            s["translate_to_english"] = True
    finally:
        kernel32.CloseHandle(handle)

    assert config_module.load_state() == FULL_STATE
    assert _tmp_files(isolated_state) == []
    with config_module.update_state() as s:
        s["translate_to_english"] = True
    assert _read(isolated_state)["translate_to_english"] is True


def test_migration_hint_survives_llm_block_of_wrong_type(tmp_path, monkeypatch):
    """Ein `llm`-Block, der kein Objekt ist, darf den Start nicht abbrechen."""
    from unittest.mock import MagicMock

    from vocix.config import Config
    from vocix.main import VocixApp

    state_file = tmp_path / "state.json"
    state_file.write_text('{"llm": ["kaputt"]}', encoding="utf-8")
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")

    app = VocixApp.__new__(VocixApp)
    app._config = Config.load(env_file=tmp_path / "keine.env")
    app._overlay = MagicMock()
    app._maybe_show_llm_migration_hint()

    app._overlay.show_temporary.assert_called_once()
