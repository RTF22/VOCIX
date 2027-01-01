"""Der Sticker auf vocix.de nennt die aktuelle Version."""
import html
import re
from pathlib import Path

import pytest

from vocix import __version__

DOCS = Path(__file__).resolve().parent.parent / "docs"


@pytest.mark.skipif("-" in __version__, reason="Vorabversionen stehen nicht auf der Seite")
@pytest.mark.parametrize("name, text", [
    ("index.html", f"New version {__version__} available"),
    ("de/index.html", f"Neue Version {__version__} verfügbar"),
], ids=["en", "de"])
def test_sticker_names_the_current_version(name, text):
    page = (DOCS / name).read_text(encoding="utf-8")
    sticker = re.search(r'<a class="hero-sticker".*?</a>', page, re.S)
    assert sticker, "Sticker fehlt"
    words = html.unescape(re.sub(r"<[^>]+>", " ", sticker.group(0))).split()
    assert " ".join(words) == text
