# Komplettanleitung: Frisches Linux-System bis zum ersten `coder code`

Dieses Handbuch ist der direkte Weg von einem frischen Debian- oder Ubuntu-System zu einem benutzbaren Code-Coder-Setup.
Es ist absichtlich praktisch gehalten: wenig Theorie, klare Entscheidungen, reproduzierbare Kommandos.

Wenn du nur schnell starten willst, lies die Abschnitte `Kurzfassung`, `Installer`, `Control Center` und `Erster Lauf`.

---

## Kurzfassung

Auf einem frischen System ist der schnellste sinnvolle Ablauf:

```bash
sudo apt-get update
sudo apt-get install -y curl git python3 ca-certificates

curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash

exec bash
coder admin
coder doctor

mkdir -p ~/projekte/demo
cd ~/projekte/demo
cat > Projekt.md <<'EOF'
# Demo

Baue eine kleine lokale CLI oder Web-App.
EOF

coder init Projekt.md --no-live
coder code --max-loops 2 --no-live
```

Der kritische Punkt ist nicht die Installation, sondern das erste saubere Einrichten des AI Control Centers mit `coder admin`.

---

## Zielbild

Am Ende dieser Anleitung hast du:

- `coder` und `code-coder-control` im `PATH`
- mindestens einen funktionierenden Boss-Agenten
- mindestens einen funktionierenden Coder-Agenten
- mindestens einen funktionierenden Verifier-Agenten
- ein initialisiertes AI Control Center
- einen ersten Workspace mit `Projekt.md`
- einen ersten erfolgreichen `coder code`-Lauf

---

## 1. Voraussetzungen

Empfohlen:

- Debian 12, Ubuntu 22.04 oder neuer
- ausgehender HTTPS-Zugriff
- ein normaler Benutzer mit `sudo`
- ein Terminal mit TTY

Code-Coder laeuft auch unter `root`, aber fuer den Alltag ist ein normaler Benutzer sauberer.

Minimale Systempakete vor dem Installer:

```bash
sudo apt-get update
sudo apt-get install -y curl git python3 ca-certificates
```

Wenn du `sudo` noch nicht eingerichtet hast, kannst du die Kommandos auch direkt als `root` ausfuehren.

---

## 2. Optional: Arbeitsbenutzer anlegen

Wenn das System frisch ist, lohnt sich ein eigener Benutzer:

```bash
adduser coder
usermod -aG sudo coder
su - coder
```

Danach arbeitest du als `coder` weiter.

---

## 3. Installer benutzen

Der Installer kann jetzt zwei Dinge:

- nicht-interaktiv direkt ausfuehren
- interaktiv als Assistent laufen

### Empfohlener Start auf einem frischen System

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash
```

Wenn ein Terminal verfuegbar ist und du keine Flags uebergibst, startet automatisch der interaktive Installer-Wizard.

### Was der Installer macht

Im Standardfall:

- klont oder aktualisiert Code-Coder nach `/opt/code-coder`
- legt `/usr/local/bin/coder` an
- legt `/usr/local/bin/code-coder-control` an
- installiert oder aktualisiert standardmaessig Claude Code fuer einen dedizierten Runner-User `claude-code`
- legt einen globalen Wrapper `/usr/local/bin/claude` an, damit `claude` fuer alle Benutzer gleich aufrufbar bleibt
- hinterlegt fuer diesen Runner-User ein sudoers-Fragment, damit Claude mit Root-Rechten arbeiten kann, ohne als Root-Benutzer installiert zu sein
- installiert Runtime-Abhaengigkeiten wie `tmux`, `python3-rich`, `python3-cryptography`, `bash-completion`
- richtet Bash-Completion ein

Optional kann er zusaetzlich die Codex-CLI installieren oder aktualisieren.

### Nuetzliche Aufrufe

Hilfe:

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash -s -- --help
```

Wizard explizit erzwingen:

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --interactive
```

Nicht-interaktiv ausfuehren:

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --non-interactive
```

Dry-Run inklusive Codex:

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --non-interactive --dry-run --with-codex
```

Nur Agent-CLIs aktualisieren:

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --non-interactive --agents-only --with-codex
```

Wichtig zum aktuellen Installer-Verhalten:

- Automatische System-Dependencies laufen auf unterstuetzten Systemen ueber `apt-get`, `dnf` oder `pacman`
- wenn kein unterstuetzter Paketmanager gefunden wird, musst du die benoetigten Pakete selbst installieren
- fuer Agent-CLIs schreibt der Installer auf Wunsch auch einen PATH-Hook fuer `~/.local/bin` in die `.bashrc`
- Claude wird bewusst nicht per `npm` installiert oder aktualisiert
- `coder admin` und `coder update --wizard` finden und nutzen denselben globalen `claude`-Wrapper
- fehlgeschlagene Agent-Installationen brechen den Lauf jetzt hart ab
- am Ende prueft der Installer verbindlich `git`, `python3`, `coder` sowie optional `claude` und `codex`

### Wichtigste Installer-Optionen

- `--interactive`: Wizard explizit starten
- `--non-interactive`: keine Rueckfragen, direkte Ausfuehrung
- `--dry-run`: nur Plan ausgeben
- `--with-codex`: Codex-CLI per `npm -g` installieren oder aktualisieren
- `--agents-only`: nur Agent-CLIs aktualisieren
- `--code-coder-only`: nur Code-Coder-Repo aktualisieren
- `--skip-system-deps`: automatische Paketinstallation ueberspringen
- `--no-hard-reset`: bei lokal veraendertem Install-Checkout abbrechen statt ueberschreiben

---

## 4. Wie du den Installer sinnvoll bedienst

Im Wizard triffst du zuerst eine Profilauswahl per Pfeiltasten und Enter.

Die Profile bedeuten:

- `Standard`: Code-Coder + Claude Code
- `Voll`: Code-Coder + Claude Code + Codex
- `Nur Code-Coder`: Repo, Symlinks, Shell-Hook
- `Nur Agenten`: nur Claude Code und/oder Codex
- `Benutzerdefiniert`: alles einzeln fragen

### Empfehlung fuer typische Faelle

Frisches System, du willst erstmal nur stabil starten:

- Profil: `Standard`

Frisches System, du willst direkt `claude + codex` nutzen:

- Profil: `Voll`

Du willst nur Codex nachinstallieren:

- Profil: `Nur Agenten`
- dort `Codex = ja`, `Claude = nein`

### Weitere Wizard-Fragen

Der Installer fragt danach typischerweise:

- Zieluser fuer Shell-Hook und Completion
- System-Abhaengigkeiten automatisch installieren?
- Bash-Completion einrichten?
- lokale Aenderungen im Install-Checkout automatisch ueberschreiben oder abbrechen?
- optional Dry-Run statt echter Ausfuehrung

Auf einem frischen System sind diese Antworten meist sinnvoll:

- Zieluser: dein normaler Benutzer
- System-Abhaengigkeiten: `ja`
- Shell-Hook: `ja`
- Overwrite-Verhalten: `automatisch ueberschreiben`
- Dry-Run: `nein`

---

## 5. Installation pruefen

Nach dem Installer:

```bash
exec bash
coder --help
coder version
```

Wenn du Claude ausgewaehlt hast:

```bash
claude --version
which claude
getent passwd claude-code
```

Erwartung:

- `which claude` zeigt auf `/usr/local/bin/claude`
- `getent passwd claude-code` zeigt den dedizierten Runner-User
- `claude` ist global aufrufbar, obwohl die eigentliche Claude-Installation beim Runner-User liegt

Wenn du Codex ausgewaehlt hast:

```bash
codex --version
```

Wenn `coder` noch nicht gefunden wird:

```bash
source ~/.bashrc
hash -r
```

Wenn `codex` fehlt, installiere es gezielt nach:

```bash
bash /opt/code-coder/install-coder.sh --interactive
```

oder direkt:

```bash
bash /opt/code-coder/install-coder.sh --non-interactive --with-codex
```

Wenn `coder admin` spaeter `claude` nicht finden sollte, ist fast immer eines dieser Dinge kaputt:

- der globale Wrapper `/usr/local/bin/claude` fehlt
- der Runner-User `claude-code` wurde manuell veraendert oder geloescht
- der Installer lief unvollstaendig durch

Dann nicht manuell mit `npm` herumprobieren, sondern den Installer erneut ausfuehren:

```bash
bash /opt/code-coder/install-coder.sh --interactive
```

---

## 6. Das AI Control Center einrichten

Ab hier ist der Installer fertig. Jetzt kommt der eigentliche Produkt-Setup-Schritt:

```bash
coder admin
```

oder direkt in den Setup-Wizard:

```bash
coder admin --setup
```

Ohne eingerichtetes AI Control Center starten `coder code` und `coder run` nicht sinnvoll.

### Was im Setup-Wizard passiert

Pro Durchlauf:

1. Provider auswaehlen
2. Authentifizieren
3. Subscription benennen
4. Agent benennen
5. Rolle festlegen
6. Modell waehlen
7. Setup bestaetigen
8. Optional weiteren Provider oder weiteren Agenten anlegen

Wichtig:

- Im ersten Prompt waehlt der Wizard genau einen Provider pro Durchlauf.
- Wenn du mehrere Provider willst, richte zuerst einen sauber ein und nutze danach `Weiteren Provider einrichten?`.
- Du kannst denselben Provider mehrfach verwenden.
- Fuer denselben Provider kannst du dieselbe Subscription weiterverwenden.
- Agentennamen sollten eindeutig sein.

Das ist praktisch, wenn du z. B. `claude` sowohl fuer Boss als auch fuer Verifier nutzen willst.

---

## 7. Sinnvolle erste Agent-Konfigurationen

### Pfad A: Minimal und unkompliziert

Wenn du erstmal moeglichst wenig bewegliche Teile willst:

- Boss: `claude`
- Coder: `claude`
- Verifier: `claude`

Das ist nicht maximal guenstig oder schnell, aber sehr einfach zu verstehen und einzurichten.

### Pfad B: Guter Start mit Codex

Wenn du Claude plus Codex verwenden willst:

- Boss: `claude`
- Coder: `codex`
- Verifier: `claude`

Dieser Pfad ist fuer einen frischen Start oft sinnvoller als direkt noch weitere Provider wie MiniMax oder z.ai hineinzuziehen.

### Pfad C: Spaeter erweitern

Wenn der Grundpfad steht, kannst du spaeter ergaenzen:

- `z.ai` als Fallback-Coder
- `MiniMax` als dedizierten Verifier
- Parallel-Coder-Pool

Fuer den ersten Systemstart wuerde ich das nicht alles gleichzeitig machen.

---

## 8. Konkreter Setup-Ablauf fuer `claude + codex + claude`

Das ist aktuell der pragmatischste Erstaufbau auf einem frischen System.

### Schritt 1: Boss auf Claude

Im Wizard:

- Provider: `anthropic`
- Auth: OAuth
- Subscription-Name: `default`
- Agent-Name: `claude-boss`
- Rolle: `boss`
- Modell: vorgeschlagenes Claude-Modell uebernehmen

### Schritt 2: Coder auf Codex

Danach weiteren Agenten anlegen:

- Provider: `openai`
- Auth: OAuth oder vorhandene Codex-CLI-Session
- Subscription-Name: `default`
- Agent-Name: `codex-coder`
- Rolle: `coder`
- Modell: vorgeschlagenes Codex-Modell uebernehmen

### Schritt 3: Verifier auf Claude

Noch einen weiteren Agenten anlegen:

- Provider: `anthropic`
- Subscription-Name: wieder `default`
- Agent-Name: `claude-verifier`
- Rolle: `verifier`
- Modell: Claude-Modell uebernehmen

Damit hast du:

- einen Boss
- einen Coder
- einen Verifier

ohne gleich drei verschiedene externe Provider gleichzeitig debuggen zu muessen.

---

## 9. Nach dem Control-Center-Setup pruefen

Diese drei Kommandos sollten direkt danach laufen:

```bash
coder control --status
coder doctor
coder status
```

### SystemMode richtig lesen

`coder control --status` zeigt u. a. den SystemMode.

- `READY`: sauber eingerichtet
- `DEGRADED`: Ausfuehrung ist grundsaetzlich moeglich, aber Credentials oder Validierung sind noch nicht sauber
- `BLOCKED`: Setup ist nicht vollstaendig

Fuer ernsthafte Arbeit solltest du `READY` anstreben.

Wenn du auf `DEGRADED` landest:

- `coder admin --setup` erneut laufen lassen
- Login oder API-Key pruefen
- danach erneut `coder doctor`

---

## 10. Erstes Projekt anlegen

Lege fuer jedes Projekt einen eigenen Ordner an.

```bash
mkdir -p ~/projekte/todo-demo
cd ~/projekte/todo-demo
```

Dann eine minimale `Projekt.md`:

```bash
cat > Projekt.md <<'EOF'
# Todo Demo

Baue eine kleine lokale Todo-Anwendung in Python.

## Ziel

Eine einfache App, die Aufgaben anlegt, anzeigt und loescht.

## Anforderungen

- lokal startbar
- Daten persistent speichern
- README mit Startanleitung

## Definition of Done

- App startet ohne Fehler
- Aufgaben lassen sich anlegen und loeschen
- README beschreibt den Start
EOF
```

Je klarer die `Projekt.md`, desto besser arbeitet der Boss.

---

## 11. Workspace initialisieren

Jetzt das Projekt in einen Code-Coder-Workspace ueberfuehren:

```bash
coder init Projekt.md --no-live
```

Wenn du lieber gefuehrt arbeitest:

```bash
coder init --wizard
```

Nach `init` solltest du u. a. sehen:

- `Projekt-Plan.md`
- `.coder/`
- `Coder/`
- `Verifier/`

---

## 12. Ersten Lauf starten

Fuer den ersten Testlauf empfehle ich kontrolliert und ohne Live-Session:

```bash
coder code --max-loops 2 --no-live
```

Wenn du den Run beobachten willst:

```bash
coder tui
```

oder:

```bash
coder status
coder logs -n 120
```

### Was du nach dem ersten Lauf pruefen solltest

- `Projekt-Plan.md`
- erzeugte oder geaenderte Dateien
- eventuelle Verifier-Findings
- `coder doctor`

Wenn der erste Lauf zu ungenau war, verbessere nicht blind den Code, sondern zuerst die `Projekt.md`.

---

## 13. Gute Reihenfolge fuer den ersten echten Arbeitstag

Ich wuerde auf einem frischen System genau diese Reihenfolge nehmen:

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash
exec bash

coder admin
coder control --status
coder doctor

mkdir -p ~/projekte/demo
cd ~/projekte/demo
nano Projekt.md

coder init Projekt.md --no-live
coder code --max-loops 2 --no-live
coder tui
```

Erst wenn das sauber laeuft, wuerde ich danach anfangen mit:

- Fallback-Coder
- zusaetzlichem Verifier-Provider
- Parallel-Coder
- Live-Boss-Session

---

## 14. Typische Fehler und direkte Loesungen

### `coder: command not found`

```bash
source ~/.bashrc
hash -r
which coder
```

Wenn das nicht reicht:

```bash
ls -l /usr/local/bin/coder
bash /opt/code-coder/install-coder.sh --interactive
```

### `claude: command not found`

Installer erneut laufen lassen und Claude aktiviert lassen:

```bash
bash /opt/code-coder/install-coder.sh --interactive
```

### `codex: command not found`

Codex gezielt nachinstallieren:

```bash
bash /opt/code-coder/install-coder.sh --non-interactive --with-codex
```

oder interaktiv:

```bash
bash /opt/code-coder/install-coder.sh --interactive
```

### `coder code` blockiert wegen Control Center

Dann ist das Setup noch nicht fertig:

```bash
coder admin --setup
coder control --status
coder doctor
```

### SystemMode ist `DEGRADED`

Das heisst meistens:

- Login fehlt
- Login ist ungueltig
- API-Key fehlt
- Credential wurde noch nicht sauber getestet

Dann:

```bash
coder admin --setup
```

und anschliessend:

```bash
coder control --status
coder doctor
```

---

## 15. Wann du welche Doku als Naechstes lesen solltest

Wenn der Grundpfad steht:

- [Erste Schritte](GETTING_STARTED.md) fuer den taeglichen Ablauf
- [CLI-Referenz](../reference/CLI.md) zum Nachschlagen einzelner Kommandos
- [TUI-Handbuch](TUI.md) fuer die Bedienung der Oberflaechen
- [Troubleshooting](TROUBLESHOOTING.md) fuer konkrete Fehlerbilder
- [Wizard-Handbuch](WIZARDS.md) fuer Setup-, Config-, Update- und Uninstall-Wizards

---

## Empfehlung zum Schluss

Versuche auf dem frischen System nicht sofort alles gleichzeitig:

- nicht gleich Parallel-Coder
- nicht gleich drei zusaetzliche Provider
- nicht gleich exotische Modelle

Mach zuerst diesen Pfad stabil:

1. Installer sauber
2. `coder admin` sauber
3. `coder doctor` sauber
4. kleines Projekt mit `coder init`
5. kurzer `coder code --no-live`

Erst danach ausbauen.
