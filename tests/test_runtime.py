import http.server
import json
import threading
from pathlib import Path

import pytest

from approval_gates.agents import AgentOutputError, parse_json
from approval_gates.approvers import DenyAllApprover, ScriptedApprover, TerminalApprover
from approval_gates.cli import main
from approval_gates.gates import APPROVED, REJECTED, ApprovalGate
from approval_gates.llm import BackendError, MockBackend, OllamaBackend, make_backend
from approval_gates.runtime import Runtime
from approval_gates.tools import TOOLS, ToolError, gated_tools

GOAL = "Write release notes for version 0.1 and publish them"


def run(tmp_path, decisions, backend=None, **kw):
    approver = ScriptedApprover(decisions)
    rt = Runtime(tmp_path, backend or MockBackend(), approver, out=lambda s: None, **kw)
    return rt, approver, rt.run(GOAL)


def test_approved_actions_run_and_are_recorded(tmp_path):
    rt, approver, report = run(tmp_path, [True, True])
    assert [a.kind for a in approver.seen] == ["run_shell", "publish"]
    assert report.count("denied") == 0 and report.count("error") == 0
    assert report.verdict == "pass"
    assert list((rt.work / "outbox").glob("*-publish.json"))
    assert all(a.status == APPROVED and a.executed for a in rt.gate.actions.values())


def test_denied_actions_never_run(tmp_path):
    rt, _, report = run(tmp_path, [False, False])
    assert report.count("denied") == 2
    assert not (rt.work / "outbox").exists()
    assert all(a.status == REJECTED and not a.executed for a in rt.gate.actions.values())


def test_mixed_decision(tmp_path):
    rt, _, report = run(tmp_path, [True, False])
    statuses = {a.tool: a.status for a in report.actions if a.gated}
    assert statuses == {"run_shell": "ran", "publish": "denied"}


def test_safe_tools_do_not_ask(tmp_path):
    _, approver, report = run(tmp_path, [True, True])
    safe = [a for a in report.actions if not a.gated]
    assert safe and all(a.status == "ran" for a in safe)
    assert len(approver.seen) == 2


def test_no_gated_action_runs_without_approval(tmp_path):
    for decisions in ([True, True], [False, False], [True, False], []):
        sub = tmp_path / str(len(list(tmp_path.iterdir())))
        _, _, report = run(sub, decisions)
        assert report.gated_ran_without_approval == 0


def test_config_can_add_gates_but_not_remove(tmp_path):
    _, approver, _ = run(tmp_path, [True] * 5, extra_gated=["write_file"])
    assert "write_file" in [a.kind for a in approver.seen]
    assert {"run_shell", "publish", "send", "delete_file"} <= gated_tools([])
    with pytest.raises(ValueError):
        gated_tools(["not_a_tool"])


def test_ledger_records_decisions(tmp_path):
    rt, _, _ = run(tmp_path, [True, False])
    text = rt.ledger.path.read_text()
    assert "human:test" in text and "approved A001" in text and "denied A002" in text


def test_bot_cannot_decide_or_prepare_as_human(tmp_path):
    gate = ApprovalGate(tmp_path / "q.json")
    a = gate.prepare("run_shell", "check", "builder", "p", args={"command": "ls"})
    with pytest.raises(PermissionError):
        gate.decide(a.id, True, "builder")
    with pytest.raises(ValueError):
        gate.prepare("publish", "x", "human:sneaky", "p")
    with pytest.raises(PermissionError):
        gate.mark_executed(a.id, "ran")


def test_approved_action_executes_once(tmp_path):
    gate = ApprovalGate(tmp_path / "q.json")
    a = gate.prepare("send", "hi", "builder", "p")
    gate.decide(a.id, True, "human:me")
    gate.mark_executed(a.id, "ok")
    assert not gate.can_execute(a.id)
    with pytest.raises(PermissionError):
        gate.mark_executed(a.id, "again")


def test_file_tools_stay_inside_project(tmp_path):
    for tool, args in (("write_file", {"path": "../x.txt", "content": "x"}),
                       ("read_file", {"path": "/etc/passwd"}),
                       ("delete_file", {"path": "../../y"})):
        with pytest.raises(ToolError):
            TOOLS[tool].run(tmp_path, args)


def test_unknown_tool_is_skipped(tmp_path):
    class Rogue(MockBackend):
        def complete(self, role, system, prompt):
            if role == "builder":
                return json.dumps({"actions": [{"tool": "rm_rf", "args": {}, "reason": "oops"}]})
            return super().complete(role, system, prompt)

    _, approver, report = run(tmp_path, [], backend=Rogue())
    assert [a.status for a in report.actions if a.agent == "builder"] == ["unknown_tool"]
    assert approver.seen == []


def test_bad_model_output_does_not_crash(tmp_path):
    class Garbage(MockBackend):
        def complete(self, role, system, prompt):
            return "I cannot help with that" if role == "builder" else super().complete(role, system, prompt)

    _, _, report = run(tmp_path, [])
    assert report.verdict == "pass"
    _, _, report = run(tmp_path / "g", [], backend=Garbage())
    assert not [a for a in report.actions if a.agent == "builder"]


def test_parse_json_variants():
    assert parse_json('sure! ```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('prefix {"a": {"b": 2}} suffix') == {"a": {"b": 2}}
    with pytest.raises(AgentOutputError):
        parse_json("no json here")


def test_terminal_approver_defaults_to_deny(tmp_path):
    gate = ApprovalGate(tmp_path / "q.json")
    a = gate.prepare("publish", "share", "builder", "p")
    answers = iter(["", "yes", "nope"])
    t = TerminalApprover("human:me", input_fn=lambda _: next(answers), output=lambda s: None)
    assert t.review(a)[0] is False
    assert t.review(a)[0] is True
    assert t.review(a)[0] is False
    with pytest.raises(ValueError):
        TerminalApprover("bot")
    assert DenyAllApprover().review(a)[0] is False


def test_deny_policy_can_only_reject(tmp_path):
    gate = ApprovalGate(tmp_path / "q.json")
    a = gate.prepare("publish", "share", "builder", "p")
    b = gate.prepare("send", "msg", "builder", "p")
    with pytest.raises(PermissionError):
        gate.decide(a.id, True, "policy:deny-all")
    assert gate.decide(b.id, False, "policy:deny-all").status == REJECTED


class _FakeOllama(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen = body
        reply = {"message": {"role": "assistant", "content": '{"steps": []}'}}
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def test_ollama_backend_speaks_chat_api():
    server = http.server.HTTPServer(("127.0.0.1", 0), _FakeOllama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        backend = OllamaBackend(model="tiny", host=f"127.0.0.1:{server.server_port}")
        assert backend.complete("planner", "sys", "GOAL: x") == '{"steps": []}'
        seen = _FakeOllama.seen
        assert seen["model"] == "tiny" and seen["format"] == "json" and seen["stream"] is False
        assert seen["messages"][0] == {"role": "system", "content": "sys"}
    finally:
        server.shutdown()


def test_ollama_unreachable_raises_backend_error():
    backend = OllamaBackend(host="http://127.0.0.1:9", timeout=2)
    with pytest.raises(BackendError):
        backend.complete("planner", "s", "p")


def test_make_backend():
    assert make_backend("mock").name == "mock"
    assert make_backend("ollama", model="m").model == "m"
    with pytest.raises(ValueError):
        make_backend("cloud")


def test_cli_run_without_tty_denies_everything(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", open("/dev/null"))
    report = tmp_path / "report.json"
    code = main(["run", GOAL, "--workdir", str(tmp_path), "--report", str(report)])
    assert code == 0
    data = json.loads(report.read_text())
    assert data["totals"]["denied"] == 2 and data["totals"]["gated_ran_without_approval"] == 0
    main(["queue", "--workdir", str(tmp_path)])
    assert "rejected" in capsys.readouterr().out


def test_cli_demo_and_tools(capsys):
    assert main(["demo", "--deny-all"]) == 0
    assert main(["tools"]) == 0
    out = capsys.readouterr().out
    assert "ledger:" in out and "GATED" in out
