"""The Anthropic client (Otto's Carbon-billed key) and the provider choice: Anthropic first, Beam when it fails.
Local fake servers only; the real APIs are never called."""
import asyncio
import http.server
import json
import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "backend"))
import test_api  # noqa: F401,E402  (shared DB path)

import migrate  # noqa: E402
migrate.run()

from ai import Completion, ModelError  # noqa: E402
from ai.claude import AnthropicClient  # noqa: E402
from ai import clients  # noqa: E402


def arun(coro):
    """A loop of its own: asyncio.run would clear the main thread's loop, which test_ai_client relies on."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def serve(status, body, seen):
    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append({"path": self.path, "headers": dict(self.headers),
                         "body": json.loads(self.rfile.read(int(self.headers["Content-Length"])))})
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_anthropic_request_and_reply():
    seen = []
    srv, url = serve(200, {"content": [{"type": "text", "text": "¡Hola! "}, {"type": "text", "text": "Sigamos."}],
                           "usage": {"input_tokens": 12, "output_tokens": 4}}, seen)
    client = AnthropicClient(api_key="k-test", base_url=url, model="claude-test")
    msgs = [{"role": "assistant", "content": "Bienvenida", "reasoning_content": "beam only"},
            {"role": "user", "content": "a"}, {"role": "user", "content": "b"}]
    out = arun(client.complete("persona", msgs, 50, purpose="aprende_chat_learn", temperature=0.4))
    srv.shutdown()
    assert out.text == "¡Hola! Sigamos." and out.usage["output_tokens"] == 4
    req = seen[0]
    assert req["path"] == "/v1/messages" and req["headers"]["x-api-key"] == "k-test"
    assert req["body"]["system"] == "persona" and req["body"]["model"] == "claude-test" and req["body"]["temperature"] == 0.4
    # starts with the user, alternates, and carries no Beam-only fields
    assert [m["role"] for m in req["body"]["messages"]] == ["user", "assistant", "user"]
    assert req["body"]["messages"][2]["content"] == "a\n\nb"
    assert all(set(m) == {"role", "content"} for m in req["body"]["messages"])


def test_a_refused_call_is_a_model_error():
    seen = []
    srv, url = serve(400, {"type": "error", "error": {"type": "invalid_request_error", "message": "usage limits"}}, seen)
    try:
        arun(AnthropicClient(api_key="k", base_url=url).complete("s", [], 10, purpose="aprende_nudge"))
        assert False, "expected ModelError"
    except ModelError:
        pass
    srv.shutdown()
    assert len(seen) == 1                                   # a client error is not retried


class Fake:
    def __init__(self, text=None):
        self.text, self.model, self.calls = text, "fake", 0

    async def complete(self, system, messages, max_tokens, *, purpose, temperature=None):
        self.calls += 1
        if self.text is None:
            raise ModelError("down")
        return Completion(text=self.text)


def test_beam_answers_when_anthropic_fails():
    primary, fallback = Fake(None), Fake("de Beam")
    out = arun(clients.FallbackClient(primary, fallback).complete("s", [], 10, purpose="aprende_chat_learn"))
    assert out.text == "de Beam" and primary.calls == fallback.calls == 1
    primary, fallback = Fake("de Claude"), Fake("de Beam")
    assert arun(clients.FallbackClient(primary, fallback).complete("s", [], 10, purpose="x")).text == "de Claude"
    assert fallback.calls == 0


def test_provider_choice(monkeypatch):
    from ai.beam import BeamClient
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    assert isinstance(clients.chat_client(), BeamClient)
    monkeypatch.setenv("AI_PROVIDER", "anthropic")
    c = clients.chat_client()
    assert isinstance(c.primary, AnthropicClient) and isinstance(c.fallback, BeamClient)
