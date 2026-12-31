# Multi-Agent AI Team with Approval Gates

A public preview of the pattern behind a multi-agent AI team: an orchestrator delegates work to purpose-built bots, each bot works in its own project folder with staged steps, bots hand off through shared project records, and every consequential action waits at an approval gate for human sign-off.

![Architecture diagram: the orchestrator delegates to builder, research and feeds bots, each working in staged step folders and logging to a shared LEDGER.md; an independent security review bot reviews builds; actions the builder prepares wait at an approval gate for human sign-off, which approves or rejects them](docs/images/architecture.png)

![Terminal capture of the demo: bots finish in their staged folders, a security review opens, a release waits at the approval gate, a bot is refused when it tries to approve its own work, a human signs off, and the shared project ledger is printed](docs/images/demo-terminal.png)

> **Preview edition.** This repository shows the structure and the approval flow with stub workers and sample data. The production bots, their prompts, routing rules, and task logic are not included.

## What it does

- **Orchestrator and purpose-built bots.** The orchestrator delegates tasks to bots for building, research, feeds, and security review, defined in a team config file.
- **Isolated, staged project folders.** Each bot gets its own folder inside the project, split into `step-one`, `step-two`, and `step-three`, so a broken step can be isolated without touching the others.
- **Shared project records.** Each project has a ledger (`LEDGER.md`) where every bot logs who did what, at which step, and where it left off, so handoffs stay clean.
- **Approval gates.** Bots prepare actions such as publishing, sending, installing, running unattended, or releasing, and place them in an approval queue. Nothing in that list proceeds until a human records a decision for that exact action. Bots cannot approve their own work, there is no auto-approval, and a recorded decision is final.
- **Independent security review.** Every build gets a security review from a separate security-review bot before release.

## Architecture

```mermaid
flowchart LR
    O[Orchestrator] --> B[Builder bot]
    O --> R[Research bot]
    O --> F[Feeds bot]
    O --> S[Security review bot]
    B --> W[projects/<project>/<bot>/step-one..step-three]
    R --> W
    F --> W
    B --> L[(LEDGER.md<br/>shared project record)]
    R --> L
    S --> L
    S -- reviews build --> B
    B -- prepares publish / send / install / release --> G{Approval gate}
    G -- pending --> H[Human sign-off]
    H -- approved --> X[Action may proceed]
    H -- rejected --> N[Action stopped]
```

Folder layout:

```text
projects/
  <project>/
    LEDGER.md
    approval-queue.json
    builder-bot/
      step-one/
      step-two/
      step-three/
    security-review-bot/
      step-one/
      step-two/
      step-three/
```

## Tech stack

- Python 3.9 or newer, standard library only (no third-party packages)
- JSON for team configuration and the approval queue
- Markdown tables for the shared project ledger
- `unittest` for the test suite

## Run the demo

```bash
git clone https://github.com/Jtrago/multi-agent-ai-team-with-approval-gates.git
cd multi-agent-ai-team-with-approval-gates
python3 -m approval_gates.demo
```

The demo delegates a sample task to two bots, opens a security review, queues a release, shows that a bot cannot approve its own work, records a human sign-off, and prints the shared ledger. It writes only to a temporary folder and makes no network requests.

## Run the tests

```bash
python3 -m unittest discover -s tests -v
```

## Configuration

`config/team.example.json` lists the orchestrator, the bots and their roles, the gated action kinds, and the approval settings. All values are placeholders; `auto_approve` is `false`.

## Repository layout

| Path | Purpose |
|---|---|
| `approval_gates/orchestrator.py` | Delegates tasks, opens security reviews, queues releases |
| `approval_gates/gates.py` | Approval queue and human sign-off rules |
| `approval_gates/workspace.py` | Project folders with staged steps |
| `approval_gates/records.py` | Shared project ledger |
| `approval_gates/demo.py` | End-to-end demo with sample data |
| `config/team.example.json` | Sample team configuration |
| `tests/` | Test suite |

## License

[MIT](LICENSE) © 2026 UnrealzFeelz
