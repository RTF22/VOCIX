"""Tests für die Stats-Aggregation."""
from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path

import pytest

from vocix.stats import Stats, _word_count


@pytest.fixture
def stats_path(tmp_path):
    return tmp_path / "stats.json"


def test_word_count_handles_unicode():
    assert _word_count("Hallo Welt mit Ümlaut") == 4
    assert _word_count("") == 0
    assert _word_count("eins.") == 1


def test_record_increments_today(stats_path):
    s = Stats(path=stats_path)
    s.record("Hallo Welt", "clean")
    today = s.today()
    assert today["dictations"] == 1
    assert today["words"] == 2
    assert today["chars"] == len("Hallo Welt")
    assert today["modes"] == {"clean": 1}


def test_record_aggregates_modes(stats_path):
    s = Stats(path=stats_path)
    s.record("a b c", "clean")
    s.record("d e", "business")
    s.record("f", "business")
    today = s.today()
    assert today["dictations"] == 3
    assert today["words"] == 6
    assert today["modes"] == {"clean": 1, "business": 2}


def test_persistence_across_instances(stats_path):
    s1 = Stats(path=stats_path)
    s1.record("eins zwei", "clean")
    s2 = Stats(path=stats_path)
    assert s2.today()["words"] == 2


def test_reset_clears_data(stats_path):
    s = Stats(path=stats_path)
    s.record("foo bar", "clean")
    s.reset()
    assert s.total()["dictations"] == 0
    assert json.loads(stats_path.read_text(encoding="utf-8")) == {}


def test_week_excludes_older_days(stats_path):
    s = Stats(path=stats_path)
    old_day = (date.today() - timedelta(days=30)).isoformat()
    s._data[old_day] = {"words": 100, "chars": 500, "dictations": 5, "modes": {"clean": 5}}
    s.record("heute test", "clean")
    week = s.week()
    assert week["dictations"] == 1
    assert week["words"] == 2
    total = s.total()
    assert total["dictations"] == 6
    assert total["words"] == 102


def test_estimated_minutes_saved():
    assert Stats.estimated_minutes_saved(0) == 0
    assert Stats.estimated_minutes_saved(200) == pytest.approx(1.0)
    assert Stats.estimated_minutes_saved(1000) == pytest.approx(5.0)


def test_corrupt_file_yields_empty(stats_path):
    stats_path.write_text("kaputt", encoding="utf-8")
    s = Stats(path=stats_path)
    assert s.total()["dictations"] == 0


# --- Robustheit gegen Absturz und beschädigte Datei (#45) ---

@pytest.mark.parametrize("broken", [
    b'{"2026-01-01": {"wor',
    '{"2026-01-01": "Grüße"}'.encode("latin-1"),
    b'[1, 2]',
], ids=["abgeschnitten", "nicht-utf8", "liste-statt-objekt"])
def test_damaged_file_is_restored_from_backup(stats_path, broken):
    Stats(path=stats_path).record("eins zwei", "clean")
    stats_path.write_bytes(broken)

    s = Stats(path=stats_path)
    s.record("drei", "clean")

    assert s.total()["words"] == 3
    assert Stats(path=stats_path).total()["words"] == 3
    corrupt = list(stats_path.parent.glob("stats.json.corrupt-*"))
    assert [p.read_bytes() for p in corrupt] == [broken]


def test_failed_write_keeps_old_stats(stats_path, monkeypatch):
    s = Stats(path=stats_path)
    s.record("eins", "clean")

    def _broken_replace(src, dst):
        raise OSError(28, "Datenträger voll")

    with monkeypatch.context() as m:
        m.setattr(os, "replace", _broken_replace)
        s.record("zwei", "clean")

    assert Stats(path=stats_path).total()["dictations"] == 1
    assert list(stats_path.parent.glob("*.tmp")) == []


@pytest.mark.parametrize("day, expected", [
    ("kein Objekt", (1, 1)),
    (None, (1, 1)),
    ({"words": "5", "chars": "20", "dictations": "2", "modes": {"clean": "2"}}, (6, 3)),
    ({"words": "viele", "chars": None, "dictations": [], "modes": {"clean": {}}}, (1, 1)),
    ({"words": float("inf"), "chars": float("nan"), "dictations": 2, "modes": []}, (1, 3)),
    ({"words": 5}, (6, 1)),
    ({}, (1, 1)),
], ids=["text", "null", "zahl-als-text", "falsche-typen", "inf-nan", "felder-fehlen", "leer"])
def test_malformed_day_is_tolerated(stats_path, day, expected):
    stats_path.write_text(json.dumps({date.today().isoformat(): day}), encoding="utf-8")
    s = Stats(path=stats_path)
    s.today(), s.week(), s.total()   # dürfen vor dem ersten Diktat nicht werfen
    s.record("wort", "clean")
    for result in (s.today(), s.week(), s.total()):
        assert (result["words"], result["dictations"]) == expected


def test_locked_file_at_start_is_merged_later(stats_path, monkeypatch):
    Stats(path=stats_path).record("eins zwei", "clean")

    def _denied(self, *args, **kwargs):
        raise PermissionError(13, "gesperrt", str(self))

    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", _denied)
        m.setattr(Path, "read_text", _denied)
        s = Stats(path=stats_path)
        s.record("drei", "rage")
    assert Stats(path=stats_path).total()["words"] == 2   # nicht überschrieben

    s.record("vier", "clean")
    total = Stats(path=stats_path).total()
    assert total["words"] == 4
    assert total["dictations"] == 3
    assert total["modes"] == {"clean": 2, "rage": 1}
