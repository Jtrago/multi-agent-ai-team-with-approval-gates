"""Command line interface: `approval-gates run|demo|queue|tools`."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from . import __version__
from .approvers import DenyAllApprover, TerminalApprover, default_approver
from .gates import ApprovalGate
from .llm import make_backend
from .runtime import Runtime, write_report
from .tools import TOOLS, gated_tools
from .workspace import ProjectWorkspace

DEMO_GOAL = "Publish release notes for v0.1"


def _load_config(path: str | None) -> dict:
    if not path:
        return {}
    return json.loads(Path(path).read_text())


def _approver(args):
    if args.deny_all:
        return DenyAllApprover()
    if args.interactive:
        return TerminalApprover(args.approver)
    return default_approver(args.approver)


def cmd_run(args) -> int:
    cfg = _load_config(args.config)
    extra = cfg.get("approval", {}).get("extra_gated_tools", [])
    try:
        backend = make_backend(args.backend, args.model, args.host, base_url=args.base_url,
                               key_env=args.api_key_env, json_mode=args.json_mode)
    except ValueError as exc:
        print(f"Backend configuration: {exc}", file=sys.stderr)
        return 2
    runtime = Runtime(Path(args.workdir), backend, _approver(args), project=args.project, extra_gated=extra)
    report = runtime.run(args.goal)
    if args.report:
        write_report(report, Path(args.report))
    print(f"project folder: {runtime.work}")
    return 0 if report.verdict == "pass" else 1


def cmd_demo(args) -> int:
    with tempfile.TemporaryDirectory(prefix="approval-gates-demo-") as tmp:
        print("demo: mock backend, nothing leaves this machine, files go to a temp folder")
        runtime = Runtime(Path(tmp), make_backend("mock"), _approver(args), project="demo")
        report = runtime.run(args.goal or DEMO_GOAL)
        print("\nproject files:")
        for p in sorted(runtime.work.rglob("*")):
            if p.is_file():
                print(f"  {p.relative_to(runtime.work)}")
        print("\nledger:")
        print("\n".join("  " + line for line in runtime.ledger.entries()))
    return 0 if report.verdict == "pass" else 1


def cmd_queue(args) -> int:
    gate = ApprovalGate(ProjectWorkspace(Path(args.workdir)).queue_path(args.project))
    if not gate.actions:
        print("no actions recorded")
        return 0
    for a in gate.actions.values():
        ran = "executed" if a.executed else "not executed"
        print(f"{a.id}  {a.kind:<12} {a.status:<17} {ran:<13} by {a.prepared_by}; decided by {a.decided_by}")
    return 0


def cmd_tools(args) -> int:
    gated = gated_tools()
    for t in TOOLS.values():
        print(f"{t.name:<12} {'GATED' if t.name in gated else 'safe ':<6} {t.description}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="approval-gates",
                                description="Multi-agent workflow where risky actions wait for human approval.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def approver_opts(sp):
        sp.add_argument("--approver", default="human:operator", help="name recorded for decisions (human:<name>)")
        g = sp.add_mutually_exclusive_group()
        g.add_argument("--deny-all", action="store_true", help="deny every gated action without asking")
        g.add_argument("--interactive", action="store_true", help="always ask in the terminal, even without a TTY")

    run = sub.add_parser("run", help="run a goal through the agent team")
    run.add_argument("goal")
    run.add_argument("--backend", choices=["mock", "ollama", "openai-compat"], default="mock")
    run.add_argument("--model", help="model ID (required for openai-compat, Ollama defaults to llama3.2)")
    run.add_argument("--base-url", help="Chat Completions API base, e.g. http://127.0.0.1:8080/v1")
    run.add_argument("--api-key-env", help="name of the environment variable holding the optional key")
    run.add_argument("--json-mode", action="store_true", help="request response_format=json_object")
    run.add_argument("--host", help="Ollama URL (default $OLLAMA_HOST or http://localhost:11434)")
    run.add_argument("--workdir", default=".", help="where projects/<project>/ is created")
    run.add_argument("--project", default="demo")
    run.add_argument("--config", help="team config JSON (see config/team.example.json)")
    run.add_argument("--report", help="write a JSON run report here")
    approver_opts(run)
    run.set_defaults(func=cmd_run)

    demo = sub.add_parser("demo", help="offline demo with the mock backend in a temp folder")
    demo.add_argument("--goal")
    approver_opts(demo)
    demo.set_defaults(func=cmd_demo)

    queue = sub.add_parser("queue", help="show the approval queue for a project")
    queue.add_argument("--workdir", default=".")
    queue.add_argument("--project", default="demo")
    queue.set_defaults(func=cmd_queue)

    tools = sub.add_parser("tools", help="list tools and which ones are gated")
    tools.set_defaults(func=cmd_tools)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
