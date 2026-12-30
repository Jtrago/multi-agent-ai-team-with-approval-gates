import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from approval_gates.gates import APPROVED, PENDING, REJECTED, ApprovalGate  # noqa: E402
from approval_gates.orchestrator import Orchestrator  # noqa: E402
from approval_gates.workspace import STEP_NAMES, ProjectWorkspace  # noqa: E402

CONFIG = ROOT / "config" / "team.example.json"


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.gate = ApprovalGate(Path(self.tmp.name) / "queue.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_prepared_action_waits(self):
        a = self.gate.prepare("publish", "publish draft", "builder-bot", "p")
        self.assertEqual(a.status, PENDING)
        self.assertFalse(self.gate.can_execute(a.id))

    def test_bot_cannot_approve(self):
        a = self.gate.prepare("send", "send message", "builder-bot", "p")
        with self.assertRaises(PermissionError):
            self.gate.decide(a.id, True, "builder-bot")
        self.assertFalse(self.gate.can_execute(a.id))

    def test_human_approval_and_rejection(self):
        a = self.gate.prepare("install", "install tool", "builder-bot", "p")
        b = self.gate.prepare("run_unattended", "schedule job", "builder-bot", "p")
        self.gate.decide(a.id, True, "human:reviewer")
        self.gate.decide(b.id, False, "human:reviewer")
        self.assertEqual(self.gate.actions[a.id].status, APPROVED)
        self.assertEqual(self.gate.actions[b.id].status, REJECTED)
        self.assertFalse(self.gate.can_execute(b.id))

    def test_decision_is_final(self):
        a = self.gate.prepare("release", "release", "builder-bot", "p")
        self.gate.decide(a.id, False, "human:reviewer")
        with self.assertRaises(RuntimeError):
            self.gate.decide(a.id, True, "human:reviewer")

    def test_unknown_kind_rejected(self):
        with self.assertRaises(ValueError):
            self.gate.prepare("read", "read file", "builder-bot", "p")

    def test_queue_persists(self):
        a = self.gate.prepare("publish", "publish", "builder-bot", "p")
        again = ApprovalGate(self.gate.queue_path)
        self.assertEqual(again.actions[a.id].status, PENDING)


class WorkspaceTests(unittest.TestCase):
    def test_staged_steps_created_per_bot(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = ProjectWorkspace(Path(tmp))
            ws.create_bot_folder("proj", "builder-bot")
            for step in STEP_NAMES:
                self.assertTrue(ws.step_dir("proj", "builder-bot", step).is_dir())

    def test_names_cannot_escape_project_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = ProjectWorkspace(Path(tmp))
            with self.assertRaises(ValueError):
                ws.create_bot_folder("../outside", "builder-bot")


class OrchestratorTests(unittest.TestCase):
    def test_delegate_writes_steps_and_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            orch = Orchestrator(Path(tmp), CONFIG)
            orch.delegate("proj", "builder-bot", "build it")
            ledger = orch.workspace.ledger_path("proj").read_text()
            self.assertEqual(ledger.count("| builder-bot |"), 3)

    def test_review_is_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            orch = Orchestrator(Path(tmp), CONFIG)
            report = orch.request_security_review("proj", "builder-bot")
            self.assertIn("security-review-bot", str(report))

    def test_release_waits_for_signoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            orch = Orchestrator(Path(tmp), CONFIG)
            action = orch.prepare_release("proj", "builder-bot", "publish proj")
            queue = json.loads(orch.workspace.queue_path("proj").read_text())
            self.assertEqual(queue[0]["status"], PENDING)
            self.assertEqual(action.kind, "release")

    def test_example_config_has_no_auto_approve(self):
        cfg = json.loads(CONFIG.read_text())
        self.assertFalse(cfg["approval"]["auto_approve"])


if __name__ == "__main__":
    unittest.main()
