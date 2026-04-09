# Release Checklist (v2.7.0-alpha)

- [x] Python modules compile (`python3 -m py_compile coder/*.py`)
- [x] Full unittest suite passes (`python3 -m unittest discover -s tests`)
- [x] `scripts/e2e_matrix.sh` produces standardized result artifacts
- [x] CLI help renders
- [x] status command runs
- [x] doctor command runs
- [x] version command renders SemVer plus commit
- [x] dashboard command runs
- [x] installer script present and executable
- [x] TUI command registered
- [x] README + Wiki + Referenzdoku updated
- [x] Support-Matrix dokumentiert
- [x] Config-/State-Migration dokumentiert
- [x] Append-only `Projekt-Plan.md` Rotation aktiv
- [x] Supervisor / Recovery / Pause / Resume / Retry / Restart in CLI und TUI vorhanden
- [x] WebUI und Code-Coder Version-Pins synchronisiert
- [x] WebUI Appearance-/Settings-Hooks funktional
- [x] WebUI Update-Tab Versionen konsistent

## Notes

- Einige agentenspezifische Kommandos haengen weiterhin von installierten externen CLIs und gueltigen OAuth- oder API-Zugaengen ab.
- `coder tui` bleibt interaktiv; die Release-Matrix validiert deshalb die nicht-interaktive Kernlogik ueber Unit- und E2E-Skripte.
- Experimentelle Provider (`openrouter`, `kimi`, `grok`, `gemini`) sind capability-seitig integriert, aber bewusst nicht als `Stable Path` eingestuft.
