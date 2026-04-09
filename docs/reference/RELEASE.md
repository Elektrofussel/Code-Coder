# Release und E2E-Matrix

## Ziel

`Code-Coder v2.7.0-alpha` soll reproduzierbar auf frischen LXCs/VMs pruefbar sein.

## Schneller Release-Smoketest

```bash
python3 -m py_compile coder/*.py
python3 -m unittest discover -s tests
bash scripts/e2e_matrix.sh
```

## E2E-Matrix

Das Repo enthaelt zwei relevante Skripte:

- `scripts/e2e_suite.sh`
  Kleiner lokaler Schnelltest.
- `scripts/e2e_matrix.sh`
  Reproduzierbare Release-Matrix mit standardisierten Ergebnisartefakten.

Die Matrix schreibt nach:

- `.artifacts/e2e-matrix/<timestamp>/`
- `.artifacts/e2e-matrix/latest`

Beispielinhalt:

- `syntax.log`
- `unit.log`
- `e2e_handoffs.log`
- `e2e_recover.log`
- `e2e_pause.log`
- `summary.json`

## Release-Checkliste

Siehe auch:

- [RELEASE_CHECKLIST.md](../../RELEASE_CHECKLIST.md)

## Empfohlene Freigabereihenfolge

1. `git fetch` und `git merge --ff-only`
2. `coder doctor`
3. `python3 -m unittest discover -s tests`
4. `bash scripts/e2e_matrix.sh`
5. README / Docs / Changelog pruefen
6. Tag oder Release-Commit setzen
