"""Wartezeiten der LLM-Modi: mit den echten SDKs gegen einen lokalen Server."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from vocix.config import Config
from vocix.processing.llm_backed import LLMBackedProcessor

ANSWERS = {
    "anthropic": {"id": "m", "type": "message", "role": "assistant", "model": "m", "stop_reason": "end_turn",
                  "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
                  "content": [{"type": "text", "text": "Vom Modell."}]},
    "openai": {"id": "c", "object": "chat.completion", "created": 0, "model": "m", "choices": [
        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Vom Modell."}}]},
    "ollama": {"message": {"role": "assistant", "content": "Vom Modell."}},
}


@pytest.fixture(params=["anthropic", "openai", "ollama"])
def server(request, monkeypatch):
    """`replies` bestimmt je Anfrage die Antwort: HTTP-Status oder None = hängt."""
    kind = request.param
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            server.requests += 1
            server.clients.add(self.client_address)
            status = server.replies.pop(0) if server.replies else 200
            if status is None:
                release.wait(10)
                self.close_connection = True
                return
            body = json.dumps(ANSWERS[kind] if status == 200 else {"error": {"type": "x", "message": "x"}}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.kind, server.requests, server.clients, server.replies = kind, 0, set(), []
    url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv("ANTHROPIC_BASE_URL", url)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    server.config = Config(llm={"default": kind, "providers": {kind: {
        "api_key": "sk-x", "model": "m", "base_url": url, "timeout": 5.0}}})
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    yield server
    release.set()
    server.shutdown()
    server.server_close()


def _processor(server, mode="business") -> LLMBackedProcessor:
    return LLMBackedProcessor(server.config, name=mode, prompt_key=f"prompt.{mode}", mode=mode)


def test_fallback_comes_right_after_the_timeout(server):
    processor = _processor(server)
    processor.warm_up()  # sonst misst der Test den Import des SDK mit
    server.config.llm["providers"][server.kind]["timeout"] = 1.0
    server.replies = [None] * 5
    start = time.monotonic()
    assert processor.process("äh das ist gut.") == "Das ist gut."
    assert 0.9 < time.monotonic() - start < 1.8
    time.sleep(1.0)
    assert server.requests == 1, "nach Ablauf der Zeit wird nicht noch einmal gefragt"


def test_overloaded_provider_is_asked_once_more(server):
    if server.kind == "ollama":
        pytest.skip("läuft lokal")
    server.replies = [529, 200]
    assert _processor(server).process("das ist gut.") == "Vom Modell."
    server.replies = [529, 529, 200]
    assert _processor(server).process("das ist gut.") == "Das ist gut."


def test_wrong_key_is_not_tried_twice(server):
    server.replies = [401, 200]
    assert _processor(server).process("das ist gut.") == "Das ist gut."
    assert server.requests == 1


def test_dictations_share_one_connection(server):
    if server.kind == "ollama":
        pytest.skip("stdlib ohne dauerhafte Verbindung")
    for mode in ("business", "business", "rage"):
        assert _processor(server, mode).process("das ist gut.") == "Vom Modell."
    assert len(server.clients) == 1


def test_changed_settings_take_effect(server):
    processor = _processor(server)
    assert processor.process("das ist gut.") == "Vom Modell."
    server.config.llm["providers"][server.kind].update(api_key="", base_url="")
    assert processor.process("das ist gut.") == "Das ist gut."


def test_warm_up_without_configured_provider_is_silent(caplog):
    LLMBackedProcessor(Config(llm={}, anthropic_api_key=""), name="b", prompt_key="prompt.business",
                       mode="business").warm_up()
    assert not [r for r in caplog.records if r.levelname in ("WARNING", "ERROR")]
