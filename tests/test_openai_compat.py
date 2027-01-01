import http.server
import json
import threading

import pytest

from approval_gates.agents import parse_json
from approval_gates.cli import main
from approval_gates.llm import BackendError, OpenAICompatBackend, make_backend


@pytest.fixture
def endpoint():
    calls = []
    reply = {"status": 200, "body": {"choices": [{"message": {"content": 'Here: {"steps":[]}'}}]}}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers.get("Authorization"), body))
            self.send_response(reply["status"])
            self.send_header("Location", "/other")
            self.end_headers()
            self.wfile.write(json.dumps(reply["body"]).encode())

        def log_message(self, *args):
            pass

    with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/prefix/v1/", calls, reply
        finally:
            server.shutdown()
            worker.join()


def test_local_default_uses_tolerant_parser_without_a_key(endpoint, monkeypatch):
    url, calls, _ = endpoint
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated")
    backend = make_backend("openai-compat", model="tiny", base_url=url)
    assert parse_json(backend.complete("planner", "sys", "你好")) == {"steps": []}
    assert calls == [("/prefix/v1/chat/completions", None, {
        "model": "tiny", "stream": False,
        "messages": [{"role": "system", "content": "sys"}, {"role": "user", "content": "你好"}],
    })]


def test_explicit_key_and_json_mode(endpoint, monkeypatch):
    url, calls, _ = endpoint
    monkeypatch.setenv("LOCAL_KEY", "example")
    backend = make_backend("openai-compat", "tiny", base_url=url, key_env="LOCAL_KEY", json_mode=True)
    backend.complete("planner", "sys", "goal")
    assert calls[0][1] == "Bearer example"
    assert calls[0][2]["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize("status", [307, 400, 401, 429, 503, 200])
def test_no_replay_or_response_echo(endpoint, status):
    url, calls, reply = endpoint
    reply.update(status=status, body={"choices": [], "error": "private content"})
    with pytest.raises(BackendError) as error:
        OpenAICompatBackend(url, "tiny").complete("planner", "sys", "goal")
    assert "private content" not in str(error.value)
    assert len(calls) == 1


@pytest.mark.parametrize("url", ["http://example.org/v1", "http://localhost:0", "https://host?x",
                                  "https://host/#abc", "https://@example.org/v1", "file:///v1"])
def test_bad_base_url(url):
    with pytest.raises(ValueError):
        OpenAICompatBackend(url, "tiny")


def test_cli_requires_explicit_configuration(endpoint, monkeypatch):
    url, calls, _ = endpoint
    monkeypatch.delenv("LOCAL_KEY", raising=False)
    args = ["run", "goal", "--backend", "openai-compat", "--deny-all"]
    assert main(args) == 2
    assert main(args + ["--base-url", url]) == 2
    assert main(args + ["--base-url", url, "--model", "tiny", "--api-key-env", "LOCAL_KEY"]) == 2
    assert calls == []
