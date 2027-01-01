"""Tools the agents can ask for, each with a risk level.

Safe tools run immediately. Gated tools only run after a human approves that
exact call at the approval gate. File tools are confined to the project work
folder, and publish/send never touch the network: they write to an outbox
folder so the effect is visible and reversible.
"""

from __future__ import annotations

import json
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

SAFE = "safe"
GATED = "gated"


class ToolError(RuntimeError):
    pass


@dataclass(frozen=True)
class Tool:
    name: str
    risk: str
    description: str
    run: Callable[[Path, dict], str]


def _inside(root: Path, rel: str) -> Path:
    if not isinstance(rel, str) or not rel:
        raise ToolError("path is required")
    target = (root / rel).resolve()
    root = root.resolve()
    if target != root and root not in target.parents:
        raise ToolError(f"path escapes the project folder: {rel!r}")
    return target


def _list_files(root: Path, args: dict) -> str:
    base = _inside(root, args.get("path", "."))
    if not base.exists():
        return "(empty)"
    names = sorted(str(p.relative_to(root)) for p in base.rglob("*") if p.is_file())
    return "\n".join(names) or "(empty)"


def _read_file(root: Path, args: dict) -> str:
    path = _inside(root, args.get("path", ""))
    if not path.is_file():
        raise ToolError(f"no such file: {args.get('path')}")
    return path.read_text()[:4000]


def _write_file(root: Path, args: dict) -> str:
    path = _inside(root, args.get("path", ""))
    content = str(args.get("content", ""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return f"wrote {path.relative_to(root.resolve())} ({len(content)} chars)"


def _delete_file(root: Path, args: dict) -> str:
    path = _inside(root, args.get("path", ""))
    if not path.is_file():
        raise ToolError(f"no such file: {args.get('path')}")
    path.unlink()
    return f"deleted {args['path']}"


def _run_shell(root: Path, args: dict) -> str:
    command = args.get("command")
    if not isinstance(command, str) or not command.strip():
        raise ToolError("command is required")
    proc = subprocess.run(
        shlex.split(command), cwd=root, capture_output=True, text=True, timeout=60
    )
    out = (proc.stdout + proc.stderr).strip()
    if proc.returncode != 0:
        raise ToolError(f"command exited {proc.returncode}: {out[:500]}")
    return out[:2000] or "(no output)"


def _outbox(root: Path, kind: str, args: dict) -> str:
    box = root / "outbox"
    box.mkdir(parents=True, exist_ok=True)
    n = len(list(box.glob("*.json"))) + 1
    record = {"kind": kind, **args}
    if kind == "publish":
        record["content"] = _read_file(root, {"path": args.get("path", "")})
    (box / f"{n:03d}-{kind}.json").write_text(json.dumps(record, indent=2) + "\n")
    return f"{kind} recorded in outbox/{n:03d}-{kind}.json (no network used)"


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in (
        Tool("list_files", SAFE, "List files in the project folder. args: {path}", _list_files),
        Tool("read_file", SAFE, "Read a text file in the project folder. args: {path}", _read_file),
        Tool("write_file", SAFE, "Create or overwrite a file in the project folder. args: {path, content}", _write_file),
        Tool("delete_file", GATED, "Delete a file in the project folder. args: {path}", _delete_file),
        Tool("run_shell", GATED, "Run a command in the project folder. args: {command}", _run_shell),
        Tool("publish", GATED, "Publish a file to a target. args: {path, target}", lambda r, a: _outbox(r, "publish", a)),
        Tool("send", GATED, "Send a message. args: {to, message}", lambda r, a: _outbox(r, "send", a)),
    )
}


def gated_tools(extra: list[str] | None = None) -> set[str]:
    """Built-in gated tools plus any extra ones from config.

    Config can add gates (for example to gate write_file) but can never remove
    a built-in gate.
    """
    names = {t.name for t in TOOLS.values() if t.risk == GATED}
    for name in extra or []:
        if name not in TOOLS:
            raise ValueError(f"unknown tool in gated_tools: {name!r}")
        names.add(name)
    return names


def describe_tools() -> str:
    return "\n".join(f"- {t.name} ({t.risk}): {t.description}" for t in TOOLS.values())
