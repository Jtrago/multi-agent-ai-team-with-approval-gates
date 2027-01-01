"""Pluggable LLM backends.

Every backend implements one method, `complete(role, system, prompt) -> str`,
and returns the model's raw text. Agents ask for JSON and parse it themselves.

- `MockBackend` is offline and deterministic. It needs no model or API key,
  so the tests, CI and the demo always behave the same way.
- `OllamaBackend` talks to a local Ollama server over its HTTP API using only
  the standard library.
- `OpenAICompatBackend` uses an explicitly configured Chat Completions endpoint.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import urllib.error
import urllib.request
from typing import Protocol
from urllib.parse import urlsplit


class LLMBackend(Protocol):
    name: str

    def complete(self, role: str, system: str, prompt: str) -> str:  # pragma: no cover - protocol
        ...


class BackendError(RuntimeError):
    """The backend could not produce a response."""


def _slug(text: str, limit: int = 32) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (slug[:limit].rstrip("-")) or "task"


class MockBackend:
    """Deterministic stand-in for a model.

    It returns a fixed, realistic plan for any goal: research, build, then
    review. The builder proposes two gated actions (running a check command and
    publishing the draft) so the approval flow is always exercised.
    """

    name = "mock"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def complete(self, role: str, system: str, prompt: str) -> str:
        self.calls.append((role, prompt))
        goal = _extract(prompt, "GOAL") or "the requested task"
        slug = _slug(goal)
        if role == "planner":
            return json.dumps({"steps": [
                {"agent": "researcher", "task": f"Collect what is already known about: {goal}"},
                {"agent": "builder", "task": f"Draft the deliverable for: {goal}"},
                {"agent": "reviewer", "task": "Review the results before anything is final"},
            ]})
        if role == "researcher":
            return json.dumps({"actions": [
                {"tool": "list_files", "args": {"path": "."}, "reason": "See what already exists in the project"},
                {"tool": "write_file", "args": {
                    "path": f"notes/{slug}-research.md",
                    "content": f"# Research notes\n\nGoal: {goal}\n\n- Existing files reviewed\n- No blockers found\n",
                }, "reason": "Record findings for the builder"},
            ]})
        if role == "builder":
            return json.dumps({"actions": [
                {"tool": "read_file", "args": {"path": f"notes/{slug}-research.md"}, "reason": "Use the research notes"},
                {"tool": "write_file", "args": {
                    "path": f"drafts/{slug}.md",
                    "content": f"# Draft\n\n{goal}\n\nPrepared by the builder agent from the research notes.\n",
                }, "reason": "Write the draft deliverable"},
                {"tool": "run_shell", "args": {"command": "python3 -c \"print('checks passed')\""},
                 "reason": "Run a quick check before publishing"},
                {"tool": "publish", "args": {"path": f"drafts/{slug}.md", "target": "project-site"},
                 "reason": "Share the finished draft"},
            ]})
        if role == "reviewer":
            results = _extract(prompt, "RESULTS") or ""
            problems = results.count("error")
            verdict = "pass" if problems == 0 else "changes_requested"
            return json.dumps({"verdict": verdict,
                               "summary": f"Reviewed the run; {problems} error(s) found."})
        raise BackendError(f"mock backend has no script for role {role!r}")


def _extract(prompt: str, label: str) -> str | None:
    match = re.search(rf"^{label}:\s*(.+?)(?:\n[A-Z]+:|\Z)", prompt, re.S | re.M)
    return match.group(1).strip() if match else None


class OllamaBackend:
    """Local model served by Ollama (https://ollama.com). No API key needed."""

    name = "ollama"

    def __init__(self, model: str = "llama3.2", host: str | None = None, timeout: float = 120.0):
        self.model = model
        host = host or os.environ.get("OLLAMA_HOST") or "http://localhost:11434"
        if not host.startswith(("http://", "https://")):
            host = "http://" + host
        self.host = host.rstrip("/")
        self.timeout = timeout

    def complete(self, role: str, system: str, prompt: str) -> str:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "format": "json",
            "options": {"temperature": 0},
        }
        req = urllib.request.Request(
            self.host + "/api/chat",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.load(resp)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise BackendError(f"could not reach Ollama at {self.host}: {exc}") from exc
        try:
            return data["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise BackendError(f"unexpected Ollama response: {data!r}") from exc


class OpenAICompatBackend:
    """Chat Completions over a single direct connection. Never replay a prompt on redirect."""

    name = "openai-compat"

    def __init__(self, base_url: str, model: str, api_key: str | None = None, *,
                 json_mode: bool = False, timeout: float = 120.0):
        if not model.strip():
            raise ValueError("openai-compat requires --model")
        try:
            url = urlsplit(base_url)
            host = url.hostname
            port = url.port
        except ValueError:
            raise ValueError("invalid --base-url") from None
        if (not host or url.username is not None or "?" in base_url or "#" in base_url
                or "\\" in base_url or not base_url.isascii() or port == 0
                or any(not c.isprintable() or c.isspace() for c in base_url)
                or url.netloc.lower() != (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")):
            raise ValueError("provide an API base URL without credentials, query or fragment")
        if url.scheme != "https" and not (url.scheme == "http" and host in {"localhost", "127.0.0.1", "::1"}):
            raise ValueError("use HTTPS or a local HTTP server on loopback")
        if api_key is not None and (not api_key.isascii() or not api_key.isprintable() or not api_key.strip()):
            raise ValueError("invalid API key")
        self.url = url
        self.model = model
        self.api_key = api_key
        self.json_mode = json_mode
        self.timeout = timeout

    def complete(self, role: str, system: str, prompt: str) -> str:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "stream": False,
        }
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        connection = http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection
        conn = connection(self.url.hostname, self.url.port, timeout=self.timeout)
        try:
            path = self.url.path.rstrip("/") + "/chat/completions"
            conn.request("POST", path, json.dumps(body).encode(), headers)
            response = conn.getresponse()
            if response.status != 200:
                raise BackendError(f"chat completions returned HTTP {response.status}")
            text = json.load(response)["choices"][0]["message"]["content"]
            if not isinstance(text, str) or not text.strip():
                raise BackendError("missing chat completion text")
            return text
        except (OSError, http.client.HTTPException) as exc:
            raise BackendError("could not reach the chat completions endpoint") from exc
        except (ValueError, KeyError, IndexError, TypeError):
            raise BackendError("unexpected chat completions response") from None
        finally:
            conn.close()


def make_backend(name: str, model: str | None = None, host: str | None = None, *,
                 base_url: str | None = None, key_env: str | None = None,
                 json_mode: bool = False) -> LLMBackend:
    if name == "openai-compat":
        if host is not None or not base_url:
            raise ValueError("use --base-url for openai-compat (--host is for Ollama)")
        key = os.environ.get(key_env) if key_env is not None else None
        if key_env is not None and not key:
            raise ValueError("the variable selected by --api-key-env is unset or empty")
        return OpenAICompatBackend(base_url, model or "", key, json_mode=json_mode)
    if base_url is not None or key_env is not None or json_mode:
        raise ValueError("--base-url, --api-key-env and --json-mode require --backend openai-compat")
    if name == "mock":
        return MockBackend()
    if name == "ollama":
        return OllamaBackend(model=model or "llama3.2", host=host)
    raise ValueError(f"unknown backend {name!r}; expected 'mock', 'ollama' or 'openai-compat'")
