"""vocix.de zeigt für jeden Modus der App eine Karte."""
import re
from pathlib import Path

import pytest

from vocix.config import Config
from vocix.ui.hotkey_capture import format_hotkey
from vocix.ui.tray import _MODE_KEYS

DOCS = Path(__file__).resolve().parent.parent / "docs"


@pytest.mark.parametrize("name", ["index.html", "de/index.html"], ids=["en", "de"])
def test_every_mode_has_a_card(name, monkeypatch):
    for letter in "ABCD":
        monkeypatch.delenv(f"VOCIX_HOTKEY_MODE_{letter}", raising=False)
    config = Config()
    page = (DOCS / name).read_text(encoding="utf-8")
    cards = re.search(r'<section id="modes">.*?</section>', page, re.S).group(0).split('class="mode-card"')[1:]
    assert len(cards) == len(_MODE_KEYS)
    hotkeys = (config.hotkey_mode_a, config.hotkey_mode_b, config.hotkey_mode_c, config.hotkey_mode_d)
    for card, mode, hotkey in zip(cards, _MODE_KEYS, hotkeys):
        assert f'class="mode-name">{mode}<' .lower() in card.lower()
        assert format_hotkey(hotkey).replace(" ", "") in card.replace(" ", "")
