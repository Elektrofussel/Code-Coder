# Changelog

## v1.1.0
- Complete parallel coder implementation with full test coverage
- Fix missing `parallel_dir` import in orchestrator (bug: NameError at runtime when parallel mode writes coder/verifier task artifacts)
- Add comprehensive tests for workspace isolation: `ensure_worker_workspace`, `collect_workspace_changes`, `apply_parallel_changes`
- Add tests for `run_parallel_tasks` including worker exception handling and empty-task edge case
- Add orchestrator-level parallel tests: `parallel_runtime_settings`, `_parallel_task_dispatch`, `_parallel_state_payload`, `run_parallel_coder_loop`, `run_parallel_verifier_queue`
- Test suite expanded from 159 to 191 tests (32 new parallel tests, all passing)

## v1.0.0
- Formal first release with semantic versioning and release checklist
- Setup, init, code, config, update, uninstall, doctor and TUI are aligned on the same supervisor and support-path model
- Wizard can configure `z.ai` / `GLM` models as optional coder or fallback
- Capability-based role validation and support matrix now distinguish `Stable Path`, `Advanced Path` and `Experimental Path`
- Experimental OpenAI-compatible providers `openrouter`, `kimi`, `grok` and `gemini` are integrated via wizard, doctor and TUI
- Config and runtime state migrate automatically via `configVersion`, `stateVersion` and `appVersion`
- `coder init` uses the directory of `Projekt.md` as workspace root
- `coder run` / `coder code` execute a real Boss Dispatch -> Coder -> Verifier -> Boss Review loop with warm-up, retry and recovery
- Loop artifacts are persisted per role, per loop and per run
- MiniMax provider env/model settings are injected when the verifier runs
- Claude remains the recommended Boss and is pinned to `claude-opus-4-6`
- `coder --help`, completion and TUI help now cover the full control surface
- Release E2E matrix is standardized via `scripts/e2e_matrix.sh`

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
