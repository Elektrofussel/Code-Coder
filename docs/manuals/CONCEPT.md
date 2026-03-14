# Concept-Chat

Der Concept-Chat ist ein interaktiver Dialog mit dem Boss-Agenten, um ein neues Projekt zu konzeptionieren.

## Befehl

```bash
coder concept
```

oder mit optionalem Projektverzeichnis:

```bash
coder concept --project-root /pfad/zum/projekt
```

## Ablauf

Der Boss fragt dich nach:

1. **Projektname** – Name des Projekts
2. **Ziel** – Was soll das Projekt erreichen?
3. **Technologie-Stack** – Welche Sprachen/Frameworks?
4. **Existierende Repos** – Gibt es bereits Code?
5. **Anforderungen** – Was muss das Projekt können?
6. **Tests** – Welche Tests sollen geschrieben werden?
7. **Potenzielle Probleme** – Was könnte schwierig werden?

## Ergebnis

Am Ende kannst du wählen:

- **Projekt.md erstellen** – Speichert die Anforderungen als `Projekt.md`
- **Direkt umsetzen** – Startet sofort mit der Implementierung

## TUI-Zugriff

In der TUI ( `coder tui` ) erreichst du den Concept-Chat mit der Taste **[K]**.
