"""VOCIX fügt die Antwort unformatiert ein. Markdown stünde dort als Zeichen im Text."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from vocix import i18n
from vocix.config import Config
from vocix.processing.business import BusinessProcessor
from vocix.processing.rage import RageProcessor


@pytest.fixture(autouse=True)
def _restore_language():
    before = i18n.get_language()
    yield
    i18n.set_language(before)


@pytest.mark.parametrize("processor", [BusinessProcessor, RageProcessor])
@pytest.mark.parametrize("language, rule", [
    ("de", "reinem Text ohne Markdown"),
    ("en", "plain text without Markdown"),
])
def test_provider_is_told_to_answer_in_plain_text(processor, language, rule):
    provider = MagicMock()
    provider.complete.return_value = "ok"
    i18n.set_language(language)
    with patch("vocix.processing.llm_backed.build_provider", return_value=provider):
        processor(Config(language=language)).process("Das ist ein Test.")
    assert rule in provider.complete.call_args.kwargs["system"]
