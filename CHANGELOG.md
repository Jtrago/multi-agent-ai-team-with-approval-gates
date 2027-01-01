# Changelog

All notable changes to this project are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.1.0] - Unreleased

### Added
- `approval-gates` CLI with `run`, `demo`, `queue` and `tools` commands; installable with `pip install .`.
- Plan, act, review runtime: planner, researcher, builder and reviewer agents.
- Pluggable LLM backends: offline deterministic `MockBackend` and local `OllamaBackend`.
- Tool layer with risk levels. `run_shell`, `delete_file`, `publish` and `send` are always gated; config can add gates but not remove them.
- Terminal approvals (deny by default), a deny-all policy for non-interactive runs, and execute-once approval records.
- File tools confined to the project work folder; publish and send write to an outbox instead of the network.
- Test suite (32 tests), live Ollama run reports, and a 35-second terminal demo GIF.

### Changed
- The repository is now a complete working tool instead of a preview with stub workers.

## Preview - 2026-12-30 to 2026-12-31

- First public preview of the team layout: staged step folders, shared ledger, approval queue, independent security review.
- Added architecture diagram and terminal capture.
