"""Agent roles, their prompts, and parsing of model output."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .llm import LLMBackend
from .tools import describe_tools

ROLES = ("planner", "researcher", "builder", "reviewer")

_SYSTEM = {
    "planner": (
        "You are the planner in a small team of AI agents. Split the goal into at most 5 steps. "
        "Each step goes to one agent: researcher, builder or reviewer. End with a reviewer step. "
        'Reply with JSON only: {"steps": [{"agent": "...", "task": "..."}]}'
    ),
    "researcher": (
        "You are the researcher. Gather what the builder needs and write notes. Prefer safe tools.\n"
        "Tools:\n{tools}\n"
        'Reply with JSON only: {{"actions": [{{"tool": "...", "args": {{...}}, "reason": "..."}}]}}'
    ),
    "builder": (
        "You are the builder. Produce the deliverable using the tools. Gated tools pause for a human; "
        "give a clear reason for each.\nTools:\n{tools}\n"
        'Reply with JSON only: {{"actions": [{{"tool": "...", "args": {{...}}, "reason": "..."}}]}}'
    ),
    "reviewer": (
        "You are the reviewer. Check the results of the run and decide if the work is acceptable. "
        'Reply with JSON only: {"verdict": "pass" or "changes_requested", "summary": "..."}'
    ),
}


class AgentOutputError(ValueError):
    """The model returned something that is not the JSON we asked for."""


def parse_json(text: str) -> dict:
    """Parse the first JSON object in a model reply (tolerates code fences and chatter)."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    if start < 0:
        raise AgentOutputError(f"no JSON object in reply: {text[:120]!r}")
    try:
        obj, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError as exc:
        raise AgentOutputError(f"invalid JSON in reply: {exc}") from exc
    if not isinstance(obj, dict):
        raise AgentOutputError("reply JSON is not an object")
    return obj


@dataclass
class Step:
    agent: str
    task: str


@dataclass
class ProposedAction:
    tool: str
    args: dict = field(default_factory=dict)
    reason: str = ""


class Agent:
    def __init__(self, role: str, backend: LLMBackend):
        if role not in ROLES:
            raise ValueError(f"unknown role {role!r}")
        self.role = role
        self.backend = backend

    @property
    def system(self) -> str:
        template = _SYSTEM[self.role]
        return template.format(tools=describe_tools()) if "{tools}" in template else template

    def ask(self, prompt: str) -> dict:
        return parse_json(self.backend.complete(self.role, self.system, prompt))


def plan(agent: Agent, goal: str) -> list[Step]:
    data = agent.ask(f"GOAL: {goal}")
    steps = []
    for raw in data.get("steps", [])[:5]:
        if isinstance(raw, dict) and raw.get("agent") in ("researcher", "builder", "reviewer"):
            steps.append(Step(raw["agent"], str(raw.get("task", ""))))
    if not steps:
        raise AgentOutputError("planner returned no usable steps")
    if steps[-1].agent != "reviewer":
        steps.append(Step("reviewer", "Review the results before anything is final"))
    return steps


def propose(agent: Agent, goal: str, task: str, context: str) -> list[ProposedAction]:
    data = agent.ask(f"GOAL: {goal}\nTASK: {task}\nCONTEXT: {context or '(none yet)'}")
    actions = []
    for raw in data.get("actions", [])[:10]:
        if isinstance(raw, dict) and isinstance(raw.get("tool"), str):
            args = raw.get("args") if isinstance(raw.get("args"), dict) else {}
            actions.append(ProposedAction(raw["tool"], args, str(raw.get("reason", ""))))
    return actions
