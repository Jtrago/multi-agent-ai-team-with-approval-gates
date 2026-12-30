"""Approval gate: consequential actions wait for an explicit human sign-off.

A bot can prepare an action, but the action only moves to "approved" when a
human records a decision for that exact action. There is no default approval
and no timeout that approves on its own.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

# Action kinds that always need sign-off before they happen.
GATED_KINDS = ("publish", "send", "install", "run_unattended", "release")

PENDING = "pending_approval"
APPROVED = "approved"
REJECTED = "rejected"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Action:
    id: str
    kind: str
    summary: str
    prepared_by: str
    project: str
    status: str = PENDING
    decided_by: str | None = None
    decided_at: str | None = None
    note: str | None = None
    prepared_at: str = field(default_factory=_now)


class ApprovalGate:
    """Keeps prepared actions in a queue until a human approves or rejects each one."""

    def __init__(self, queue_path: Path):
        self.queue_path = Path(queue_path)
        self.actions: dict[str, Action] = {}
        if self.queue_path.exists():
            for row in json.loads(self.queue_path.read_text()):
                self.actions[row["id"]] = Action(**row)

    def prepare(self, kind: str, summary: str, prepared_by: str, project: str) -> Action:
        if kind not in GATED_KINDS:
            raise ValueError(f"unknown action kind: {kind!r}; expected one of {GATED_KINDS}")
        action_id = f"A{len(self.actions) + 1:03d}"
        action = Action(action_id, kind, summary, prepared_by, project)
        self.actions[action_id] = action
        self._save()
        return action

    def decide(self, action_id: str, approve: bool, decided_by: str, note: str | None = None) -> Action:
        """Record a human decision. Only a named human reviewer may decide."""
        if not decided_by or not decided_by.startswith("human:"):
            raise PermissionError("decisions must be recorded by a human reviewer (decided_by='human:<name>')")
        action = self.actions[action_id]
        if action.status != PENDING:
            raise RuntimeError(f"{action_id} was already {action.status}")
        action.status = APPROVED if approve else REJECTED
        action.decided_by = decided_by
        action.decided_at = _now()
        action.note = note
        self._save()
        return action

    def can_execute(self, action_id: str) -> bool:
        return self.actions[action_id].status == APPROVED

    def pending(self) -> list[Action]:
        return [a for a in self.actions.values() if a.status == PENDING]

    def _save(self) -> None:
        self.queue_path.parent.mkdir(parents=True, exist_ok=True)
        rows = [asdict(a) for a in self.actions.values()]
        self.queue_path.write_text(json.dumps(rows, indent=2) + "\n")
