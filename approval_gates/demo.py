"""Walk through the team layout with sample data: python -m approval_gates.demo"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from .gates import ApprovalGate
from .orchestrator import Orchestrator

CONFIG = Path(__file__).resolve().parent.parent / "config" / "team.example.json"


def main() -> None:
    root = Path(tempfile.mkdtemp(prefix="approval-gates-demo-"))
    try:
        orch = Orchestrator(root, CONFIG)
        project = "sample-report-tool"

        print("1. Orchestrator delegates work to purpose-built bots")
        for bot, task in (("builder-bot", "build the report tool"), ("research-bot", "collect background notes")):
            out = orch.delegate(project, bot, task)
            print(f"   {bot}: finished in its own staged folders -> {out.relative_to(root)}")

        print("2. Independent security review before release")
        review = orch.request_security_review(project, "builder-bot")
        print(f"   review opened -> {review.relative_to(root)}")

        print("3. Release is prepared and waits at the approval gate")
        action = orch.prepare_release(project, "builder-bot", "publish sample-report-tool")
        gate = ApprovalGate(orch.workspace.queue_path(project))
        print(f"   {action.id} status: {action.status}; can execute: {gate.can_execute(action.id)}")

        print("4. A bot cannot approve its own work")
        try:
            gate.decide(action.id, approve=True, decided_by="builder-bot")
        except PermissionError as exc:
            print(f"   refused: {exc}")

        print("5. A human signs off on that exact action")
        decided = gate.decide(action.id, approve=True, decided_by="human:reviewer", note="demo sign-off")
        print(f"   {decided.id} status: {decided.status}; can execute: {gate.can_execute(action.id)}")

        print("\nShared project ledger:")
        print(orch.workspace.ledger_path(project).read_text())
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
