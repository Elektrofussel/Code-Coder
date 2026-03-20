# Support-Matrix

Diese Matrix definiert, welche Rollen-Kombinationen fuer `Code-Coder v2.0.0` offiziell gestuetzt sind.

## Status-Stufen

- `Stable Path`
  Offiziell bevorzugter und durchgaengig getesteter Release-Pfad.
- `Advanced Path`
  Produktiv nutzbar, aber nicht der primaere Standardpfad.
- `Experimental Path`
  Technisch erlaubt, aber nicht als gleich stabil vermarktet. Nutze diese Pfade bewusst.

## Offizielle Release-Pfade

### Stable Path

- `Boss=claude`, `Coder=codex`, `Verifier=minimax`, optional `Fallback=zai`
- `Boss=claude`, `Coder=zai`, `Verifier=minimax`, optional `Fallback=codex`

### Advanced Path

- `Boss=claude`, `Coder=claude`, `Verifier=minimax`, optionale Fallbacks `codex` oder `zai`

### Experimental Path

- `Boss=codex`, `Coder=codex`, `Verifier=minimax`
- `Boss=codex`, `Coder=zai`, `Verifier=minimax`
- `Boss=claude`, `Coder=codex`, `Verifier=claude`
- alle capability-seitig erlaubten Kombinationen mit `openrouter`, `kimi`, `grok` oder `gemini`

## Capability-Regeln

Die Rollenvalidierung haengt nicht mehr an festen Agent-Namen, sondern an Capabilities:

- `boss-capable`
- `coder-capable`
- `verifier-capable`

Aktueller Stand:

- `claude`: Boss, Coder, Verifier
- `codex`: Boss, Coder
- `minimax`: Verifier
- `z.ai`: Coder
- `openrouter`: Coder, Verifier
- `kimi`: Coder, Verifier
- `grok`: Coder, Verifier
- `gemini`: Coder, Verifier

## Hinweise zu experimentellen Providern

`openrouter`, `kimi`, `grok` und `gemini` laufen in `v2.0.0` ueber den generischen OpenAI-kompatiblen Providerpfad:

- Base URL wird im Wizard gesetzt
- API-Key liegt in `~/.coder/control_center/secrets.json`
- Modell wird im Wizard gesetzt
- Health-Probe laeuft ueber den gleichen `/chat/completions`-Probeweg wie andere API-Provider

Diese Provider sind bewusst als `Experimental Path` markiert, bis echte Live-E2E-Laeufe dauerhaft dokumentiert vorliegen.
