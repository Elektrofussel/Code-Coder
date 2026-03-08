# Release Checklist (v0.1.0)

- [x] Python modules compile (`python3 -m py_compile coder/*.py`)
- [x] CLI help renders
- [x] status command runs
- [x] doctor command runs
- [x] version command runs
- [x] dashboard command runs
- [x] installer script present and executable
- [x] TUI command registered
- [x] README updated for install/update/TUI/wizard/doctor

## Notes
- Some agent-specific commands depend on installed external CLIs and valid OAuth sessions.
- `coder tui` is interactive and not part of non-interactive CI smoke tests.
