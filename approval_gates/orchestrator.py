"""Orchestrator: delegates tasks to purpose-built bots and routes results through the gates.

This module models the team layout: named bots, staged step folders, an
independent security review, and releases queued for sign-off. The LLM-driven
workflow (planner, researcher, builder, reviewer) lives in runtime.py.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .gates import ApprovalGate
from .records import ProjectLedger
from .workspace import STEP_NAMES, ProjectWorkspace


@dataclass
class Bot:
    name: str
    role: str  # building, research, feeds, or security-review


class Orchestrator:
    def __init__(self, root: Path, config_path: Path):
        cfg = json.loads(Path(config_path).read_text())
        self.bots = {b["name"]: Bot(b["name"], b["role"]) for b in cfg["bots"]}
        self.workspace = ProjectWorkspace(root)

    def delegate(self, project: str, bot_name: str, task: str) -> Path:
        """Give a task to one bot. The bot works only inside its own step folders."""
        bot = self.bots[bot_name]
        self.workspace.create_bot_folder(project, bot.name)
        ledger = ProjectLedger(self.workspace.ledger_path(project))
        outputs = []
        for step in STEP_NAMES:
            out = self.workspace.step_dir(project, bot.name, step) / "output.md"
            out.write_text(f"# {bot.name} / {step}\n\nPlaceholder output for: {task}\n")
            outputs.append(out)
            ledger.log(bot.name, step, f"wrote {out.name}", "next step" if step != STEP_NAMES[-1] else "ready for handoff")
        return outputs[-1]

    def request_security_review(self, project: str, build_bot: str) -> Path:
        """Every build gets an independent security review before release."""
        reviewers = [b for b in self.bots.values() if b.role == "security-review"]
        if not reviewers:
            raise RuntimeError("no security-review bot configured")
        reviewer = reviewers[0]
        if reviewer.name == build_bot:
            raise RuntimeError("a build cannot review itself")
        self.workspace.create_bot_folder(project, reviewer.name)
        report = self.workspace.step_dir(project, reviewer.name, "step-three") / f"review-{build_bot}.md"
        report.write_text(
            f"# Security review of {build_bot} ({project})\n\n"
            "Reviewer: " + reviewer.name + "\n\nResult: PENDING\n"
        )
        ProjectLedger(self.workspace.ledger_path(project)).log(
            reviewer.name, "step-three", f"opened review of {build_bot}", "review pending"
        )
        return report

    def prepare_release(self, project: str, bot_name: str, summary: str):
        """Queue a release for sign-off. Nothing is released until a human approves it."""
        gate = ApprovalGate(self.workspace.queue_path(project))
        action = gate.prepare("release", summary, prepared_by=bot_name, project=project)
        ProjectLedger(self.workspace.ledger_path(project)).log(
            bot_name, "gate", f"prepared {action.kind} {action.id}: {summary}", "waiting for human sign-off"
        )
        return action
