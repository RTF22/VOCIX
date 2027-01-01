"""Ein fertiges Diktat darf bei Fehlern nicht verloren gehen."""
from __future__ import annotations

import threading
from unittest.mock import MagicMock

import numpy as np
import pytest

from vocix import i18n
from vocix.config import Config
from vocix.history import History
from vocix.main import VocixApp
from vocix.snippets import SnippetExpander
from vocix.output.injector import InsertBlocked
from vocix.processing.clean import CleanProcessor


@pytest.fixture
def app(tmp_path):
    app = VocixApp.__new__(VocixApp)
    app._config = Config(language="de")
    app._overlay = MagicMock()
    app._tray = MagicMock()
    app._recorder = MagicMock()
    app._recorder.stop.return_value = np.zeros(16000, dtype=np.float32)
    app._stt = MagicMock()
    app._stt.transcribe.return_value = "Wir treffen uns um zehn."
    app._snippets = MagicMock()
    app._snippets.expand.side_effect = lambda text: text
    app._injector = MagicMock()
    app._history = History(path=tmp_path / "history.json")
    app._stats = MagicMock()
    app._state_lock = threading.Lock()
    app._processing = True
    app._processors = {"clean": CleanProcessor(app._config)}
    return app


def _texts(path) -> list[str]:
    return [e["text"] for e in History(path=path).entries()]


def test_text_is_in_history_when_insert_fails(app, tmp_path):
    app._injector.inject.side_effect = RuntimeError("Zwischenablage gesperrt")

    app._process_pipeline("clean")

    assert _texts(tmp_path / "history.json") == ["Wir treffen uns um zehn."]
    app._stats.record.assert_not_called()


@pytest.mark.parametrize("lang,word", [("de", "Verlauf"), ("en", "history")])
def test_failed_insert_points_to_history(app, lang, word):
    previous = i18n.get_language()
    i18n.set_language(lang)
    app._injector.inject.side_effect = RuntimeError("Zwischenablage gesperrt")

    try:
        app._process_pipeline("clean")
    finally:
        i18n.set_language(previous)

    text, status = app._overlay.show_temporary.call_args.args
    assert word in text
    assert status == "error"


def test_text_is_saved_before_inserting(app, tmp_path):
    """Auch ein Absturz während des Einfügens lässt den Text im Verlauf."""
    seen = []
    app._injector.inject.side_effect = lambda _t: seen.extend(_texts(tmp_path / "history.json"))

    app._process_pipeline("clean")

    assert seen == ["Wir treffen uns um zehn."]
    app._stats.record.assert_called_once_with("Wir treffen uns um zehn.", "clean")


def test_history_failure_does_not_prevent_inserting(app):
    app._history = MagicMock()
    app._history.add.side_effect = RuntimeError("Verlauf defekt")

    app._process_pipeline("clean")

    app._injector.inject.assert_called_once_with("Wir treffen uns um zehn.")
    assert app._overlay.show_temporary.call_args.args[1] == "done"


def test_broken_snippet_file_does_not_lose_the_text(app):
    app._snippets.expand.side_effect = UnicodeDecodeError("utf-8", b"\xfc", 0, 1, "invalid start byte")

    app._process_pipeline("clean")

    app._injector.inject.assert_called_once_with("Wir treffen uns um zehn.")


def test_blocked_insert_says_where_the_text_is(app, tmp_path):
    app._injector.inject.side_effect = InsertBlocked("overlay.window_changed")
    app._process_pipeline("clean")
    assert app._overlay.show_temporary.call_args.args == (i18n.t("overlay.window_changed"), "error")
    assert _texts(tmp_path / "history.json") == ["Wir treffen uns um zehn."]
    app._stats.record.assert_not_called()


def test_broken_snippet_file_is_reported_after_inserting(app, tmp_path):
    path = tmp_path / "snippets.json"
    path.write_text('{"/sig": "x",}', encoding="utf-8")
    app._snippets = SnippetExpander(path=path)

    app._process_pipeline("clean")
    app._injector.inject.assert_called_once_with("Wir treffen uns um zehn.")
    assert app._overlay.show_temporary.call_args.args == (i18n.t("overlay.snippets_broken"), "error")
    assert "snippets.json" in i18n.t("overlay.snippets_broken")

    app._process_pipeline("clean")
    assert app._overlay.show_temporary.call_args.args[0] == i18n.t("overlay.inserted")


def test_switch_to_cpu_is_reported_after_inserting(app):
    """Scheitert die GPU, kommt der Text trotzdem an, und der Wechsel bleibt nicht verborgen."""
    def transcribe(_audio):
        app._stt.device = "cpu"
        return "Wir treffen uns um zehn."

    app._stt.device = "cuda"
    app._stt.transcribe.side_effect = transcribe

    app._process_pipeline("clean")
    app._injector.inject.assert_called_once_with("Wir treffen uns um zehn.")
    assert app._overlay.show_temporary.call_args.args[0] == i18n.t("overlay.gpu_unavailable")

    app._process_pipeline("clean")
    assert app._overlay.show_temporary.call_args.args[0] == i18n.t("overlay.inserted")


def test_disabled_history_stores_nothing(app, tmp_path):
    app._config.history_enabled = False
    app._process_pipeline("clean")
    app._injector.inject.assert_called_once_with("Wir treffen uns um zehn.")
    assert not (tmp_path / "history.json").exists()


def test_failed_insert_does_not_point_to_disabled_history(app):
    app._config.history_enabled = False
    app._injector.inject.side_effect = RuntimeError("Zwischenablage gesperrt")
    app._process_pipeline("clean")
    text, status = app._overlay.show_temporary.call_args.args
    assert (text, status) == (i18n.t("overlay.insert_failed_no_history"), "error")
