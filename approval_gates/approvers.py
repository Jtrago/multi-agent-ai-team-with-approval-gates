"""Approvers: the human side of the approval gate.

An approver is asked about one gated action at a time and returns approve or
deny. Approvers that can approve must be named "human:<name>" because the gate
refuses approvals from anything else. The deny-all policy is named
"policy:deny-all" and the gate only lets it reject. There is no auto-approve.
"""

from __future__ import annotations

import json
import sys
from typing import Callable, Protocol

from .gates import Action


class Approver(Protocol):
    name: str

    def review(self, action: Action) -> tuple[bool, str | None]:  # pragma: no cover - protocol
        ...


def _check_name(name: str) -> str:
    if not name.startswith("human:") or len(name) <= len("human:"):
        raise ValueError("approver names must look like 'human:<name>'")
    return name


class TerminalApprover:
    """Asks in the terminal. Anything other than y/yes is a denial."""

    def __init__(self, name: str = "human:operator",
                 input_fn: Callable[[str], str] = input,
                 output: Callable[[str], None] = print):
        self.name = _check_name(name)
        self._input = input_fn
        self._out = output

    def review(self, action: Action) -> tuple[bool, str | None]:
        self._out("")
        self._out(f"  APPROVAL NEEDED  {action.id}  [{action.kind}]  requested by {action.prepared_by}")
        self._out(f"    why:  {action.summary}")
        if action.args:
            self._out(f"    args: {json.dumps(action.args)[:300]}")
        try:
            answer = self._input("    Approve? [y/N] ").strip().lower()
        except EOFError:
            answer = ""
        approved = answer in ("y", "yes")
        return approved, None if approved else "denied in terminal"


class DenyAllApprover:
    """Denies every gated action. Used when there is no terminal to ask in."""

    name = "policy:deny-all"

    def review(self, action: Action) -> tuple[bool, str | None]:
        return False, "no interactive approver available; denied by default"


class ScriptedApprover:
    """Replays a fixed list of decisions. For tests only."""

    def __init__(self, decisions: list[bool], name: str = "human:test"):
        self.name = _check_name(name)
        self._decisions = list(decisions)
        self.seen: list[Action] = []

    def review(self, action: Action) -> tuple[bool, str | None]:
        self.seen.append(action)
        if not self._decisions:
            return False, "no scripted decision left"
        return self._decisions.pop(0), None


def default_approver(name: str) -> Approver:
    """Terminal approver when stdin is a terminal, otherwise deny everything."""
    if sys.stdin is not None and sys.stdin.isatty():
        return TerminalApprover(name)
    return DenyAllApprover()
