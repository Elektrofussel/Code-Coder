# Changelog

## Unreleased
- Wizard can now configure `z.ai` / `GLM-5` as an optional fallback coder via the Codex CLI
- Codex provider profiles for fallback coders are written into `~/.codex/config.toml`
- Orchestrator retries coder execution with configured fallback agent `zai` after primary coder failure
- `coder init` uses the directory of `Projekt.md` as the workspace root instead of creating `/root/<slug>`
- `coder run` now executes a real Boss Dispatch -> Coder -> Verifier -> Boss Review loop
- Loop artifacts are persisted separately for boss dispatch/review, coder, and verifier
- MiniMax provider env/model settings are now injected when the verifier runs
- Wizard recommends and defaults to `claude` as Boss/Planner again
- Claude invocations now pin the model to `claude-opus-4-6` by default, with runtime fallback for older configs
- Removed the misleading claim that Claude Code cannot act as Boss
- Orchestrator prompts/logs now reflect the actually configured Boss/Coder/Verifier roles
- `coder --help` and subcommand help now include short built-in command explanations
- Added `coder completion bash` plus best-effort Bash completion installation in installer/setup flows
- Completion install now also writes a managed `~/.bashrc` hook so new interactive shells auto-load `coder` completion
- Claude Boss/root execution now uses the maximum root-compatible automation path: `acceptEdits` plus broad `allowedTools`, appends a project-specific boss system prompt file, and avoids `dangerously-skip-permissions` because current Claude Code blocks it under root

## v0.1.0
- Initial release of Code-Coder
- Role-based orchestration (Boss/Coder/Verifier)
- Setup wizard with per-agent OAuth/device flow and probe checks
- Strict mode by default (`--no-strict` override)
- Doctor suite (`doctor`, `--fix`, `--repair`, `--repair --dry-run`)
- Installer/updater (`install-coder.sh`) and `coder` command symlink support
- Rich terminal UI and interactive TUI (`coder tui`)
- Live boss session control (`boss`, `attach`, `stop`)
- Append-only project protocol (`Projekt-Plan.md`)
