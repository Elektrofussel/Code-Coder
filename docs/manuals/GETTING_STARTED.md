# Benutzerhandbuch: Erste Schritte

Dieses Handbuch ist fuer den normalen Einstieg nach der Installation.
Es zeigt den kuerzesten sinnvollen Weg von `coder ist installiert` bis zum ersten brauchbaren `coder code`-Lauf.

Wenn du bei Null auf einem frischen System startest, lies zuerst die [Komplettanleitung](COMPLETE_SETUP.md).

---

## Kurzablauf

Wenn das System schon vorbereitet ist, ist das hier der praktische Standardablauf:

```bash
coder admin
coder doctor

mkdir -p ~/projekte/demo
cd ~/projekte/demo
nano Projekt.md

coder init Projekt.md --no-live
coder code --max-loops 2 --no-live
coder tui
```

Die drei wichtigsten Punkte sind:

- erst das AI Control Center sauber einrichten
- dann eine brauchbare `Projekt.md` schreiben
- den ersten Run klein und kontrolliert starten

---

## 1. Was du vor dem ersten Projekt brauchst

Bevor du mit einem echten Projekt startest, solltest du Folgendes haben:

- `coder` ist installiert und im `PATH`
- mindestens ein Boss-Agent ist eingerichtet
- mindestens ein Coder-Agent ist eingerichtet
- mindestens ein Verifier-Agent ist eingerichtet
- `coder doctor` meldet keinen offensichtlichen Setup-Bruch

Schnell pruefen:

```bash
coder --help
coder version
coder control --status
coder doctor
```

Wenn `coder` noch nicht installiert ist oder du noch keine funktionierenden Agenten hast:

- [Komplettanleitung](COMPLETE_SETUP.md)

---

## 2. Das AI Control Center zuerst sauber machen

Der haeufigste Fehler beim Einstieg ist: direkt `coder code` starten, obwohl das Control Center noch nicht fertig eingerichtet ist.

Der richtige Einstieg ist:

```bash
coder admin
```

oder direkter:

```bash
coder admin --setup
```

### Was du dort erledigen musst

Mindestens:

- einen Provider anmelden oder per API-Key hinterlegen
- eine Subscription anlegen
- einen Agenten mit Rolle `boss`
- einen Agenten mit Rolle `coder`
- einen Agenten mit Rolle `verifier`

### Sinnvolle erste Rollen

Einfach und robust:

- Boss: `claude`
- Coder: `claude`
- Verifier: `claude`

Praxisnah fuer viele Setups:

- Boss: `claude`
- Coder: `codex`
- Verifier: `claude`

Erst spaeter sinnvoll:

- zusaetzlicher Fallback-Coder
- dedizierter MiniMax-Verifier
- Parallel-Coder

### Wann das Setup gut genug ist

Nach `coder admin --setup` direkt pruefen:

```bash
coder control --status
coder doctor
```

Du willst im Idealfall:

- sinnvolle Agentenzuordnung
- keinen offensichtlichen Login-Fehler
- moeglichst `READY`

`DEGRADED` ist fuer Tests manchmal akzeptabel, fuer echte Arbeit aber nicht der Zielzustand.

---

## 3. Dein erstes Projektverzeichnis

Lege fuer jedes Projekt einen eigenen Ordner an.

```bash
mkdir -p ~/projekte/todo-demo
cd ~/projekte/todo-demo
```

In diesen Ordner kommt deine `Projekt.md`.

Wichtig:

- nicht mehrere Projekte in denselben Workspace mischen
- nicht im Code-Coder-Repo selbst entwickeln, wenn du ein anderes Projekt bauen willst
- fuer jedes echte Projekt einen sauberen Ordner verwenden

---

## 4. Eine gute `Projekt.md` schreiben

Code-Coder steht und faellt mit der Qualitaet der `Projekt.md`.

Eine schlechte `Projekt.md` fuehrt fast immer zu:

- unscharfen Plaenen
- falschen Implementierungen
- unnoetigen Loops
- vermeidbaren Verifier-Findings

Eine gute `Projekt.md` beantwortet knapp:

- Was soll gebaut werden?
- Was muss auf jeden Fall funktionieren?
- Woran erkenne ich, dass es fertig ist?
- Welche Technik oder Randbedingungen sind wichtig?

### Einfaches Beispiel

```md
# Todo Demo

Baue eine kleine lokale Todo-App in Python.

## Ziel

Die App soll Aufgaben anlegen, anzeigen und loeschen koennen.

## Anforderungen

- lokal startbar
- persistente Speicherung
- README mit Startanleitung

## Struktur

- app.py
- README.md
- requirements.txt

## Definition of Done

- App startet ohne Fehler
- Aufgaben lassen sich anlegen und loeschen
- README beschreibt den Start
```

### Was du besser direkt reinschreibst

Wenn etwas wichtig ist, schreibe es explizit hin:

- Programmiersprache
- Framework
- Datenbank
- Startkommando
- Testkommando
- Ordnerstruktur
- Nicht-Ziele

Schlechte Formulierung:

`Baue eine moderne App.`

Bessere Formulierung:

`Baue eine lokale Flask-App mit SQLite. Start per python3 app.py.`

---

## 5. Vom Konzept zum Workspace

Sobald die `Projekt.md` steht, initialisierst du den Workspace:

```bash
coder init Projekt.md
```

Fuer den Einstieg empfehle ich:

```bash
coder init Projekt.md --no-live
```

Oder gefuehrt:

```bash
coder init --wizard
```

### Was `coder init` macht

`coder init` verwendet den Ordner deiner `Projekt.md` als Workspace und legt die Steuerdateien fuer den Loop an.

Typische Artefakte danach:

- `Projekt-Plan.md`
- `.coder/`
- `Coder/`
- `Verifier/`

Wichtig:

- `init` ist kein "alles bauen"-Schritt
- `init` richtet den Arbeitsraum ein
- der eigentliche Bau startet erst mit `coder code`

---

## 6. Den ersten Run richtig starten

Fuer den ersten Lauf gilt:

- klein starten
- nicht gleich parallel
- nicht gleich live
- erst Verhalten verstehen, dann optimieren

Empfehlung:

```bash
coder code --max-loops 2 --no-live
```

Warum genau so:

- `--max-loops 2` begrenzt die erste Runde
- `--no-live` vermeidet zusaetzliche tmux-/Live-Komplexitaet
- du bekommst schnell Rueckmeldung, ohne gleich einen langen Lauf zu erzeugen

### Was ein Loop ist

Ein Loop besteht grob aus:

1. Boss plant den naechsten Schritt.
2. Coder setzt ihn um.
3. Verifier prueft das Ergebnis.
4. Boss entscheidet ueber weiter, fertig oder nachbessern.

Wenn du das beim ersten Mal verstehst, wird der Rest des Tools deutlich einfacher.

---

## 7. Was du waehrend des Runs beobachten solltest

Die wichtigsten Kommandos:

```bash
coder status
coder logs -n 120
coder tui
```

Die wichtigsten Dateien:

- `Projekt-Plan.md`
- `.coder/`
- Boss-/Coder-/Verifier-Artefakte im Projekt

Praktisch heisst das:

- `coder status` fuer den groben Zustand
- `coder logs` fuer schnelle Diagnose
- `coder tui` fuer den Gesamtueberblick
- `Projekt-Plan.md` fuer die fachliche Entwicklung des Projekts

---

## 8. Wann `--no-live` sinnvoll ist

`--no-live` ist fuer den Einstieg fast immer die bessere Wahl.

Nutze `--no-live`, wenn du:

- gerade erst verstehst, wie der Loop arbeitet
- auf einem Server arbeitest
- kurze Testlaeufe willst
- einen reproduzierbaren Start bevorzugst

Ohne `--no-live` kommt zusaetzlich Live-Verhalten ueber `tmux` dazu.
Das ist spaeter nuetzlich, aber fuer den ersten produktiven Kontakt oft eher Ablenkung.

---

## 9. Der erste sichere Praxisablauf

Wenn du moeglichst wenig Risiko willst, nimm genau diesen Ablauf:

```bash
coder admin
coder doctor

mkdir -p ~/projekte/demo
cd ~/projekte/demo
nano Projekt.md

coder init Projekt.md --no-live
coder code --max-loops 2 --no-live
coder doctor
```

Danach:

- `Projekt-Plan.md` lesen
- Ergebnisse kritisch pruefen
- `Projekt.md` verschaerfen, wenn der Boss zu unklar geplant hat
- erst dann den naechsten Lauf starten

---

## 10. Typische Anfaengerfehler

### Fehler 1: Zu frueh mit `coder code` anfangen

Wenn das Control Center noch nicht sauber eingerichtet ist, arbeitest du gegen das System.

Dann zuerst:

```bash
coder admin --setup
coder control --status
coder doctor
```

### Fehler 2: Schlechte `Projekt.md`

Wenn die Anforderungen zu vage sind, ist nicht der Coder "dumm", sondern die Vorgabe zu weich.

Dann:

- Ziel scharf machen
- Startkommando nennen
- Definition of Done konkretisieren
- Struktur benennen

### Fehler 3: Gleich mit Parallelmodus starten

Mach das am Anfang nicht.

Zuerst:

- Single-Coder
- `--no-live`
- wenige Loops

Dann erst:

- Fallback-Coder
- Parallelmodus
- groessere Workerpools

### Fehler 4: Logs nicht ansehen

Wenn ein Lauf komisch wirkt:

```bash
coder status
coder logs -n 120
coder doctor
```

---

## 11. Was du tun solltest, wenn der erste Lauf nicht gut war

Nicht sofort alles gleichzeitig aendern.

Sauberer Ablauf:

1. `coder doctor`
2. `coder logs -n 120`
3. `Projekt-Plan.md` lesen
4. `Projekt.md` verbessern
5. Run erneut klein starten

Wenn das Problem am Setup liegt:

```bash
coder admin --setup
```

Wenn das Problem an der Projektvorgabe liegt:

- `Projekt.md` ueberarbeiten
- danach erneut `coder init` nur wenn dein Grundsetup im Projekt wirklich neu aufgesetzt werden soll
- sonst direkt den naechsten `coder code`-Lauf starten

---

## 12. Was du als Naechstes lesen solltest

Wenn der erste Lauf grundsaetzlich funktioniert:

- [CLI-Referenz](../reference/CLI.md) fuer konkrete Kommandos
- [TUI-Handbuch](TUI.md) fuer die Oberflaechen
- [Wizard-Kommandos](WIZARDS.md) fuer Setup, Config, Update und Uninstall
- [Betrieb und Alltag](OPERATIONS.md) fuer den normalen Arbeitsmodus
- [Troubleshooting](TROUBLESHOOTING.md) fuer konkrete Fehlerbilder

---

## Empfehlung zum Schluss

Halte den Einstieg absichtlich klein.

Der beste erste Erfolgspfad ist nicht der maximale, sondern der stabilste:

1. Control Center sauber
2. kleine `Projekt.md`
3. `coder init --no-live`
4. kurzer `coder code --no-live`
5. Ergebnisse lesen
6. dann erst ausbauen

So verstehst du das System schnell und vermeidest die meisten typischen Startprobleme.
