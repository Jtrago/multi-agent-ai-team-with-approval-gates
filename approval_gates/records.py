"""Shared project records: one ledger per project so bots can hand off cleanly."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

HEADER = "| When (UTC) | Who | Step | What was done | Left off at |\n|---|---|---|---|---|\n"


class ProjectLedger:
    def __init__(self, path: Path):
        self.path = Path(path)
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text("# Project ledger\n\n" + HEADER)

    def log(self, who: str, step: str, what: str, left_off: str) -> None:
        when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        cells = [when, who, step, what, left_off]
        line = "| " + " | ".join(c.replace("|", "/").replace("\n", " ") for c in cells) + " |\n"
        with self.path.open("a") as fh:
            fh.write(line)

    def entries(self) -> list[str]:
        lines = self.path.read_text().splitlines()
        return [l for l in lines if l.startswith("|") and not l.startswith("| When") and not l.startswith("|---")]
