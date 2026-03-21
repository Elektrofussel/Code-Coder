# Benutzerhandbuch: Erste Schritte

Dieses Handbuch erklaert den praktischen Weg von einer Idee bis zu einem lauffaehigen Workspace.

> **Frischer Server ohne curl/git?** Siehe die [Komplettanleitung](COMPLETE_SETUP.md) fuer den Weg von einem leeren Debian-System bis hierher.

## Voraussetzungen

Du brauchst:
- ein Linux-System oder eine VM/LXC
- Netzwerkzugriff fuer Installation und Provider
- eingerichtete Agenten oder Provider im Wizard
- einen eigenen Projektordner mit einer `Projekt.md`

## 1. Installation

Empfohlene Installation:

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash
```

Mit Terminal startet dieser Aufruf standardmaessig den interaktiven Installer-Wizard.
Die Profil-Auswahl laeuft mit Pfeiltasten und Enter.

Optionen ansehen oder den Lauf vorab pruefen:

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash -s -- --help
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash -s -- --interactive
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash -s -- --non-interactive
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash -s -- --dry-run --with-codex
```

Wenn du auf dem System auch direkt die Codex CLI mitpflegen willst:

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --with-codex
```

Danach pruefen:

```bash
coder --help
coder version
```

## 2. AI Control Center initialisieren (2.0 – Pflicht)

Code-Coder 2.0 benötigt ein initialisiertes AI Control Center. Beim ersten Start von `coder code` oder `coder run` wird automatisch ein Setup-Wizard ausgelöst, wenn das Control Center noch nicht eingerichtet ist.

Du kannst das Control Center auch manuell öffnen:

```bash
coder admin
# oder nach Installation:
code-coder-control
```

Der Setup-Wizard führt durch die Einrichtung von:
- Provider (z. B. Anthropic/Claude, MiniMax, z.ai)
- Subscription (Zugangsdaten)
- Agent (Rolle, Modell)

Danach ist das Control Center einsatzbereit. Die TUI zeigt Dashboard, Provider, Subscriptions, Agenten, Quota-Status, Policies und Audit-Log.

---

## 4. Provider-Setup ueber das AI Control Center (Pflicht)

Alle Provider werden ausschliesslich ueber das AI Control Center eingerichtet:

```bash
coder admin              # CC TUI oeffnen
coder admin --setup      # Setup-Wizard direkt starten
```

Der Wizard fuehrt durch:
- Provider waehlen (Anthropic/Claude, OpenAI/ChatGPT, MiniMax, z.ai, ...)
- OAuth-Login (Claude Pro, ChatGPT Plus) oder API-Key eingeben
- Agent-Rolle und Modell festlegen
- Weitere Provider hinzufuegen

Das Control Center ist die einzige Schicht fuer Provider-Verwaltung.
Ohne eingerichtetes Control Center koennen `coder code` und `coder run` nicht starten.

Wenn du spaeter Provider aendern oder hinzufuegen willst:

```bash
coder admin --setup
```

## 5. Projekt vorbereiten

Lege fuer jedes Projekt einen eigenen Ordner an und speichere dort eine `Projekt.md`.

Beispiel:

```bash
mkdir -p ~/projekte/todo-app
cd ~/projekte/todo-app
nano Projekt.md
```

Die `Projekt.md` ist kein Nebendetail, sondern die zentrale Vorgabe fuer den Boss.
Je klarer diese Datei ist, desto besser funktioniert der gesamte Loop.

## 6. Gute Projekt.md schreiben

Eine gute `Projekt.md` beschreibt:
- das Ziel
- Muss-Anforderungen
- erwartete Struktur
- Technik oder Framework
- Randbedingungen
- Definition of Done
- ausdrueckliche Nicht-Ziele

Ein minimales Beispiel:

```md
# Projekt

Baue eine kleine lokale ToDo-Web-App mit Python und Flask.

## Ziel
Die App soll Aufgaben anlegen, abhaken und loeschen koennen.

## Anforderungen
- Startbar mit `python app.py`
- Daten lokal in SQLite speichern
- einfache HTML-Oberflaeche
- Aufgaben haben Titel und Status

## Struktur
- `app.py`
- `templates/`
- `static/`
- `requirements.txt`

## Definition of Done
- App startet lokal ohne Fehler
- Aufgaben koennen erstellt, erledigt und geloescht werden
- Daten bleiben nach Neustart erhalten
```

## 7. Vom Konzept zum Workspace

Initialisiere das Projekt direkt im Verzeichnis deiner `Projekt.md`:

```bash
coder init Projekt.md
```

Oder gefuehrt:

```bash
coder init --wizard
```

Was `init` macht:
- liest die `Projekt.md`
- verwendet das Verzeichnis der Datei als Workspace
- erzeugt Steuerdateien und den ersten Projektkontext
- legt `.coder/`, `Coder/` und `Verifier/` an

Wichtige erzeugte Dateien:
- `Projekt-Plan.md`
- `.coder/boss_init.json`
- `Coder/BOSS_ASSIGNMENT.md`
- `Coder/BOSS_PLAN.md`
- `Verifier/MiniMax.md`

## 8. Ersten Coding-Lauf starten

Danach startest du den eigentlichen Arbeitslauf:

```bash
coder code
```

Oder kontrollierter:

```bash
coder code --max-loops 3 --no-live
```

Ein Loop bedeutet:
1. Der Boss waehlt das naechste Arbeitspaket.
2. Der Coder setzt es im Workspace um.
3. Der Verifier prueft die Umsetzung.
4. Der Boss entscheidet ueber `continue`, `blocked` oder `done`.

## 9. Was waehrend eines Laufs wichtig ist

Die wichtigsten Beobachtungspunkte:
- `Projekt-Plan.md`
- `.coder/loop_state.json`
- `.coder/boss_dispatch_<n>.json`
- `.coder/coder_loop_<n>.json`
- `.coder/verifier_loop_<n>.json`
- `.coder/boss_review_<n>.json`

Nutzliche Kommandos:

```bash
coder status
coder doctor
coder logs -n 120
coder tui
```

## 10. Live oder no-live

`--no-live` ist sinnvoll, wenn du:
- einen reproduzierbaren nicht-interaktiven Lauf willst
- auf einem Server arbeitest
- gezielt kurze Testlaeufe machen willst

Ohne `--no-live` kann zusaetzlich eine Boss-Live-Session ueber `tmux` genutzt werden.

## 11. Empfohlener sicherer Erstlauf

```bash
coder admin              # Control Center einrichten (Provider, Credentials)
coder init Projekt.md --no-live
coder code --max-loops 2 --no-live
coder doctor
```

Danach:
- Workspace pruefen
- `Projekt-Plan.md` lesen
- bei Bedarf `Projekt.md` verschaerfen
- erneut `coder code` starten

## 10. Naechste Handbuecher

- [TUI-Handbuch](TUI.md)
- [Wizard-Kommandos](WIZARDS.md)
- [Betrieb und Alltag](OPERATIONS.md)
- [Troubleshooting](TROUBLESHOOTING.md)
