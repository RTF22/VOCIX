"""Verbindungstest im Einstellungsdialog für OpenAI-kompatible Anbieter und Ollama."""
import io
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from vocix.ui.settings import _ping_ollama, _ping_openai


def test_openai_ping_accepts_answer_cut_at_one_token():
    """Der Test fordert nur ein Token an — die gekürzte Antwort heißt „erreichbar“."""
    choice = SimpleNamespace(message=SimpleNamespace(content="Hel"), finish_reason="length")
    client = MagicMock()
    client.chat.completions.create.return_value = SimpleNamespace(choices=[choice])
    with patch("openai.OpenAI", return_value=client):
        assert _ping_openai("sk-x", "", "gpt-4o-mini", 5.0) == (True, "")


def test_ollama_ping_accepts_model_that_only_started_thinking():
    reply = io.BytesIO(json.dumps({"message": {"content": ""}, "done_reason": "length"}).encode())
    with patch("urllib.request.urlopen", return_value=reply):
        assert _ping_ollama("http://localhost:11434", "qwen3", 5.0) == (True, "")


def test_ollama_ping_still_reports_missing_answer():
    reply = io.BytesIO(json.dumps({"message": {"content": ""}, "done_reason": "stop"}).encode())
    with patch("urllib.request.urlopen", return_value=reply):
        ok, detail = _ping_ollama("http://localhost:11434", "llama3.1:8b", 5.0)
    assert not ok and detail
