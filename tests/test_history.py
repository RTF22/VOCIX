"""Tests für den History-Ringpuffer."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from vocix.history import History


@pytest.fixture
def history_path(tmp_path):
    return tmp_path / "history.json"


def test_add_persists_entries(history_path):
    h = History(limit=5, path=history_path)
    h.add("Hallo Welt", "clean")
    h.add("Zweiter Text", "business")

    raw = json.loads(history_path.read_text(encoding="utf-8"))
    assert len(raw) == 2
    assert raw[0]["text"] == "Hallo Welt"
    assert raw[0]["mode"] == "clean"
    assert "ts" in raw[0]


def test_entries_returns_newest_first(history_path):
    h = History(limit=5, path=history_path)
    h.add("eins", "clean")
    h.add("zwei", "business")
    entries = h.entries()
    assert [e["text"] for e in entries] == ["zwei", "eins"]


def test_ring_buffer_drops_oldest(history_path):
    h = History(limit=3, path=history_path)
    for i in range(5):
        h.add(f"text {i}", "clean")
    entries = h.entries()
    assert [e["text"] for e in entries] == ["text 4", "text 3", "text 2"]


def test_empty_text_is_ignored(history_path):
    h = History(limit=5, path=history_path)
    h.add("", "clean")
    h.add("   ", "clean")
    assert h.entries() == []


def test_clear_removes_all(history_path):
    h = History(limit=5, path=history_path)
    h.add("foo", "clean")
    h.clear()
    assert h.entries() == []
    assert json.loads(history_path.read_text(encoding="utf-8")) == []


def test_load_recovers_from_disk(history_path):
    h1 = History(limit=5, path=history_path)
    h1.add("persistiert", "rage")

    h2 = History(limit=5, path=history_path)
    entries = h2.entries()
    assert len(entries) == 1
    assert entries[0]["text"] == "persistiert"


def test_corrupt_file_yields_empty(history_path):
    history_path.write_text("nicht-json", encoding="utf-8")
    h = History(limit=5, path=history_path)
    assert h.entries() == []


# --- Robustheit gegen Absturz und beschädigte Datei (#45) ---

@pytest.mark.parametrize("broken", [
    b'[{"ts": "2026-01-01", "te',
    '[{"text": "Grüße"}]'.encode("latin-1"),
    b'{"text": "Objekt statt Liste"}',
], ids=["abgeschnitten", "nicht-utf8", "objekt-statt-liste"])
def test_damaged_file_is_restored_from_backup(history_path, broken):
    History(limit=5, path=history_path).add("wichtig", "clean")
    history_path.write_bytes(broken)

    h = History(limit=5, path=history_path)
    h.add("neu", "clean")

    raw = json.loads(history_path.read_text(encoding="utf-8"))
    assert [e["text"] for e in raw] == ["wichtig", "neu"]
    corrupt = list(history_path.parent.glob("history.json.corrupt-*"))
    assert [p.read_bytes() for p in corrupt] == [broken]


def test_failed_write_keeps_old_history(history_path, monkeypatch):
    h = History(limit=5, path=history_path)
    h.add("alt", "clean")

    def _broken_replace(src, dst):
        raise OSError(28, "Datenträger voll")

    with monkeypatch.context() as m:
        m.setattr(os, "replace", _broken_replace)
        h.add("neu", "clean")

    assert [e["text"] for e in History(limit=5, path=history_path).entries()] == ["alt"]
    assert list(history_path.parent.glob("*.tmp")) == []


def test_malformed_entries_are_skipped(history_path, tmp_path):
    history_path.write_text(json.dumps([
        "nur Text", None, 7, ["x"], {"mode": "clean"}, {"text": 5}, {"text": None},
        {"text": "gut", "ts": 1, "mode": None},
    ]), encoding="utf-8")
    h = History(limit=20, path=history_path)
    assert [e["text"] for e in h.entries()] == ["gut"]
    # Textausgabe für „Verlauf öffnen“ darf nicht an Fremdtypen scheitern
    assert "gut" in h.dump_text(tmp_path / "out.txt").read_text(encoding="utf-8")


def test_locked_file_at_start_is_merged_later(history_path, monkeypatch):
    History(limit=5, path=history_path).add("alt", "clean")
    original = Path.read_bytes
    original_text = Path.read_text

    def _denied(self, *args, **kwargs):
        raise PermissionError(13, "gesperrt", str(self))

    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", _denied)
        m.setattr(Path, "read_text", _denied)
        h = History(limit=5, path=history_path)
        h.add("während der Sperre", "clean")
    assert (Path.read_bytes, Path.read_text) == (original, original_text)
    assert [e["text"] for e in json.loads(history_path.read_text(encoding="utf-8"))] == ["alt"]

    h.add("danach", "clean")
    raw = json.loads(history_path.read_text(encoding="utf-8"))
    assert [e["text"] for e in raw] == ["alt", "während der Sperre", "danach"]


def test_clear_also_empties_backup(history_path):
    h = History(limit=5, path=history_path)
    h.add("vertraulich", "clean")
    h.clear()
    for p in history_path.parent.iterdir():
        assert "vertraulich" not in p.read_text(encoding="utf-8")


def test_lone_surrogate_does_not_break_saving(history_path):
    h = History(limit=5, path=history_path)
    h.add("alt", "clean")
    h.add("kaputtes Emoji \ud83d", "clean")
    assert len(History(limit=5, path=history_path).entries()) == 2


def test_clear_leaves_no_text_on_disk(history_path):
    """Auch die Textdatei vom Öffnen, die Sicherung und beiseitegelegte Kopien."""
    h = History(limit=5, path=history_path)
    h.add("geheim", "clean")
    h.dump_text()
    history_path.with_name("history.json.corrupt-20260101-000000-000000").write_text("geheim")
    (history_path.parent / "state.json").write_text("bleibt")

    h.clear()

    assert (history_path.parent / "state.json").read_text() == "bleibt"
    for path in history_path.parent.iterdir():
        assert "geheim" not in path.read_text(encoding="utf-8"), path.name
    assert not history_path.with_suffix(".txt").exists()
