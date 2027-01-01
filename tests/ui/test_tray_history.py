"""Verlauf im Tray: öffnen und löschen."""
from unittest.mock import MagicMock

from vocix.config import Config
from vocix.history import History
from vocix.i18n import t
from vocix.ui.tray import TrayApp


def test_history_can_be_cleared_from_the_tray(tmp_path):
    history = History(path=tmp_path / "history.json")
    history.add("geheim", "clean")
    tray = TrayApp(current_mode="clean", on_mode_change=MagicMock(), on_quit=MagicMock(), config=Config(),
                   history=history, on_history_open=MagicMock(), on_overlay_message=MagicMock())
    [entry] = [item for item in tray._build_menu().items if item.text == t("tray.history")]
    actions = {item.text: item for item in entry.submenu.items}

    actions[t("tray.history_open")](None)
    tray._on_history_open.assert_called_once()
    actions[t("tray.history_clear")](None)

    assert history.entries() == []
    tray._on_overlay_message.assert_called_once_with(t("toast.history_cleared"), "done")
