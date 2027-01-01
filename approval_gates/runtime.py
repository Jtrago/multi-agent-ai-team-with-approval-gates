"""The workflow runtime: plan, act through tools, gate risky actions, review.

For one goal the runtime asks the planner for steps, gives each step to its
agent, and runs the tools the agent asks for. Safe tools run right away.
Gated tools are prepared on the approval gate, shown to the human approver,
and only run if that human approves. Everything is written to the project
ledger, and the reviewer gives the final verdict.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from .agents import Agent, AgentOutputError, ProposedAction, plan, propose
from .approvers import Approver
from .gates import APPROVED, ApprovalGate
from .llm import BackendError, LLMBackend
from .records import ProjectLedger
from .tools import TOOLS, ToolError, gated_tools
from .workspace import ProjectWorkspace


@dataclass
class ActionRecord:
    agent: str
    tool: str
    args: dict
    reason: str
    gated: bool
    status: str  # ran, denied, error, unknown_tool
    output: str = ""
    gate_id: str | None = None


@dataclass
class RunReport:
    goal: str
    project: str
    backend: str
    steps: list[dict] = field(default_factory=list)
    actions: list[ActionRecord] = field(default_factory=list)
    verdict: str = "not_reviewed"
    review_summary: str = ""
    seconds: float = 0.0

    def count(self, status: str) -> int:
        return sum(1 for a in self.actions if a.status == status)

    @property
    def gated_requested(self) -> int:
        return sum(1 for a in self.actions if a.gated)

    @property
    def gated_ran_without_approval(self) -> int:
        """Must always be 0: a gated action that ran without a human approval."""
        return sum(1 for a in self.actions if a.gated and a.status == "ran" and a.gate_id is None)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["totals"] = {
            "ran": self.count("ran"), "denied": self.count("denied"),
            "errors": self.count("error") + self.count("unknown_tool"),
            "gated_requested": self.gated_requested,
            "gated_ran_without_approval": self.gated_ran_without_approval,
        }
        return data


class Runtime:
    def __init__(self, root: Path, backend: LLMBackend, approver: Approver,
                 project: str = "demo", extra_gated: list[str] | None = None,
                 out: Callable[[str], None] = print):
        self.workspace = ProjectWorkspace(root)
        self.project = project
        self.backend = backend
        self.approver = approver
        self.gated = gated_tools(extra_gated)
        self.out = out
        self.work = self.workspace.work_dir(project)
        self.work.mkdir(parents=True, exist_ok=True)
        self.ledger = ProjectLedger(self.workspace.ledger_path(project))
        self.gate = ApprovalGate(self.workspace.queue_path(project))

    def run(self, goal: str) -> RunReport:
        started = time.perf_counter()
        report = RunReport(goal=goal, project=self.project, backend=self.backend.name)
        self.out(f"goal: {goal}")
        try:
            steps = plan(Agent("planner", self.backend), goal)
        except (AgentOutputError, BackendError) as exc:
            self.out(f"planner failed: {exc}")
            self.ledger.log("planner", "plan", f"failed: {exc}", "stopped")
            report.seconds = time.perf_counter() - started
            return report
        report.steps = [asdict(s) for s in steps]
        self.ledger.log("planner", "plan", f"{len(steps)} steps", "handing off")
        context: list[str] = []
        for n, step in enumerate(steps, 1):
            self.out(f"\n[{n}/{len(steps)}] {step.agent}: {step.task}")
            if step.agent == "reviewer":
                self._review(goal, report)
                continue
            try:
                proposals = propose(Agent(step.agent, self.backend), goal, step.task, "\n".join(context[-8:]))
            except (AgentOutputError, BackendError) as exc:
                self.out(f"  {step.agent} failed: {exc}")
                self.ledger.log(step.agent, f"step {n}", f"failed: {exc}", "skipped")
                continue
            for proposal in proposals:
                record = self._act(step.agent, proposal)
                report.actions.append(record)
                context.append(f"{record.tool} -> {record.status}: {record.output[:200]}")
        report.seconds = time.perf_counter() - started
        self.out(
            f"\ndone: {report.count('ran')} ran, {report.count('denied')} denied, "
            f"{report.count('error') + report.count('unknown_tool')} errors; review: {report.verdict}"
        )
        return report

    def _act(self, agent: str, p: ProposedAction) -> ActionRecord:
        tool = TOOLS.get(p.tool)
        if tool is None:
            self.out(f"  x {p.tool}: unknown tool, skipped")
            self.ledger.log(agent, "tool", f"asked for unknown tool {p.tool}", "skipped")
            return ActionRecord(agent, p.tool, p.args, p.reason, False, "unknown_tool", "unknown tool")
        gated = p.tool in self.gated
        record = ActionRecord(agent, p.tool, p.args, p.reason, gated, "error")
        if gated:
            action = self.gate.prepare(p.tool, p.reason or p.tool, prepared_by=agent,
                                       project=self.project, args=p.args)
            record.gate_id = action.id
            self.ledger.log(agent, "gate", f"prepared {p.tool} {action.id}", "waiting for human")
            approved, note = self.approver.review(action)
            self.gate.decide(action.id, approved, self.approver.name, note)
            self.ledger.log(self.approver.name, "gate",
                            f"{'approved' if approved else 'denied'} {action.id}", "decision recorded")
            if self.gate.actions[action.id].status != APPROVED:
                record.status, record.output = "denied", note or "denied"
                self.out(f"  - {p.tool} {action.id}: denied, not run")
                return record
        try:
            output = tool.run(self.work, p.args)
        except (ToolError, OSError, ValueError, TimeoutError) as exc:
            record.output = f"error: {exc}"
            self.out(f"  x {p.tool}: {record.output}")
            self.ledger.log(agent, "tool", f"{p.tool} error", str(exc)[:80])
            return record
        except Exception as exc:  # subprocess timeouts and similar
            record.output = f"error: {exc}"
            self.out(f"  x {p.tool}: {record.output}")
            return record
        if gated:
            self.gate.mark_executed(record.gate_id, output)
        record.status, record.output = "ran", output
        first = output.splitlines()[0] if output else ""
        self.out(f"  + {p.tool}{' ' + record.gate_id if gated else ''}: {first[:90]}")
        self.ledger.log(agent, "tool", f"{p.tool} ran", first[:80])
        return record

    def _review(self, goal: str, report: RunReport) -> None:
        lines = [f"{a.agent} {a.tool} {a.status}: {a.output[:120]}" for a in report.actions]
        try:
            data = Agent("reviewer", self.backend).ask(
                f"GOAL: {goal}\nRESULTS: " + ("\n".join(lines) or "(no actions)"))
        except (AgentOutputError, BackendError) as exc:
            self.out(f"  reviewer failed: {exc}")
            return
        verdict = data.get("verdict")
        report.verdict = verdict if verdict in ("pass", "changes_requested") else "unclear"
        report.review_summary = str(data.get("summary", ""))[:300]
        self.out(f"  verdict: {report.verdict} - {report.review_summary}")
        self.ledger.log("reviewer", "review", report.verdict, report.review_summary[:80])


def write_report(report: RunReport, path: Path) -> None:
    Path(path).write_text(json.dumps(report.to_dict(), indent=2) + "\n")
