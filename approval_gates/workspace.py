"""Project folders with staged steps, so a broken step can be isolated."""

from __future__ import annotations

import re
from pathlib import Path

STEP_NAMES = ("step-one", "step-two", "step-three")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _check_slug(value: str) -> str:
    if not _SLUG.match(value):
        raise ValueError(f"names must be lowercase kebab-case: {value!r}")
    return value


class ProjectWorkspace:
    """projects/<project>/<bot>/step-one|step-two|step-three plus a shared ledger."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def bot_dir(self, project: str, bot: str) -> Path:
        return self.root / "projects" / _check_slug(project) / _check_slug(bot)

    def create_bot_folder(self, project: str, bot: str) -> list[Path]:
        made = []
        for step in STEP_NAMES:
            path = self.bot_dir(project, bot) / step
            path.mkdir(parents=True, exist_ok=True)
            made.append(path)
        return made

    def step_dir(self, project: str, bot: str, step: str) -> Path:
        if step not in STEP_NAMES:
            raise ValueError(f"step must be one of {STEP_NAMES}")
        return self.bot_dir(project, bot) / step

    def ledger_path(self, project: str) -> Path:
        return self.root / "projects" / _check_slug(project) / "LEDGER.md"

    def work_dir(self, project: str) -> Path:
        """Folder the agents' file tools are confined to."""
        return self.root / "projects" / _check_slug(project) / "work"

    def queue_path(self, project: str) -> Path:
        return self.root / "projects" / _check_slug(project) / "approval-queue.json"
