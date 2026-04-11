# Code-Coder Agent Dokumentation

## SSH-Zugriff zu Lab LXCs

### Verfügbare SSH-Keys unter `/home/claude/.ssh/`

| Host | IP-Adresse | SSH-Key Datei | Benutzer |
|------|------------|---------------|----------|
| **Lab1** | 192.168.2.203 | `lxc_lab1` | root |
| **Lab1 (alt)** | 192.168.2.203 | `lxc_lab_203` | root |
| **Lab2** | 192.168.2.209 | `lxc_lab2_209` | root |

### Verwendung

```bash
# Zugriff auf Lab1
ssh -i /home/claude/.ssh/lxc_lab1 root@192.168.2.203

# Zugriff auf Lab2
ssh -i /home/claude/.ssh/lxc_lab2_209 root@192.168.2.209

# SCP Deployment auf Lab1
scp -i /home/claude/.ssh/lxc_lab1 -r coder/webui/*.py root@192.168.2.203:/opt/code-coder/coder/webui/

# SCP Deployment auf Lab2
scp -i /home/claude/.ssh/lxc_lab2_209 -r coder/webui/*.py root@192.168.2.209:/opt/code-coder/coder/webui/
```

### Deployment Kommandos

```bash
# Lab1 Deployment
ssh -i /home/claude/.ssh/lxc_lab1 root@192.168.2.203 "systemctl stop coder-webui.service"
scp -i /home/claude/.ssh/lxc_lab1 -r coder/webui/ root@192.168.2.203:/opt/code-coder/coder/
ssh -i /home/claude/.ssh/lxc_lab1 root@192.168.2.203 "systemctl start coder-webui.service"

# Lab2 Deployment
ssh -i /home/claude/.ssh/lxc_lab2_209 root@192.168.2.209 "systemctl stop coder-webui.service"
scp -i /home/claude/.ssh/lxc_lab2_209 -r coder/webui/ root@192.168.2.209:/opt/code-coder/coder/
ssh -i /home/claude/.ssh/lxc_lab2_209 root@192.168.2.209 "systemctl start coder-webui.service"
```

## WebUI Service

### Service Status prüfen
```bash
# Lab1
ssh -i /home/claude/.ssh/lxc_lab1 root@192.168.2.203 "systemctl status coder-webui.service"

# Lab2
ssh -i /home/claude/.ssh/lxc_lab2_209 root@192.168.2.209 "systemctl status coder-webui.service"
```

### Neustart nach Updates
```bash
# Lab1
ssh -i /home/claude/.ssh/lxc_lab1 root@192.168.2.203 "systemctl restart coder-webui.service"

# Lab2
ssh -i /home/claude/.ssh/lxc_lab2_209 root@192.168.2.209 "systemctl restart coder-webui.service"
```

## API Endpunkte

### System
| Endpoint | Lab1 URL | Lab2 URL |
|----------|----------|----------|
| Health | http://192.168.2.203:8080/api/health | http://192.168.2.209:8080/api/health |
| Version | http://192.168.2.203:8080/api/version | http://192.168.2.209:8080/api/version |
| Dashboard | http://192.168.2.203:8080/api/dashboard | http://192.168.2.209:8080/api/dashboard |
| System Info | http://192.168.2.203:8080/api/system/info | http://192.168.2.209:8080/api/system/info |
| Logs (SSE) | http://192.168.2.203:8080/api/system/logs | http://192.168.2.209:8080/api/system/logs |

### Projects
| Endpoint | Lab1 URL | Lab2 URL |
|----------|----------|----------|
| List | http://192.168.2.203:8080/api/projects | http://192.168.2.209:8080/api/projects |
| Active | http://192.168.2.203:8080/api/projects/active | http://192.168.2.209:8080/api/projects/active |

### Agents
| Endpoint | Lab1 URL | Lab2 URL |
|----------|----------|----------|
| List | http://192.168.2.203:8080/api/agents | http://192.168.2.209:8080/api/agents |
| Catalog | http://192.168.2.203:8080/api/agents/catalog | http://192.168.2.209:8080/api/agents/catalog |
| Status | http://192.168.2.203:8080/api/agents/status | http://192.168.2.209:8080/api/agents/status |

### Orchestrator
| Endpoint | Lab1 URL | Lab2 URL |
|----------|----------|----------|
| Status | http://192.168.2.203:8080/api/orchestrator/status | http://192.168.2.209:8080/api/orchestrator/status |

### Boss Chat
| Endpoint | Lab1 URL | Lab2 URL |
|----------|----------|----------|
| Chat | http://192.168.2.203:8080/api/boss-chat | http://192.168.2.209:8080/api/boss-chat |
| Stream | http://192.168.2.203:8080/api/boss-chat/stream | http://192.168.2.209:8080/api/boss-chat/stream |

### Updates
| Endpoint | Lab1 URL | Lab2 URL |
|----------|----------|----------|
| Check | http://192.168.2.203:8080/api/updates/check | http://192.168.2.209:8080/api/updates/check |
| Agent Versions | http://192.168.2.203:8080/api/updates/agents | http://192.168.2.209:8080/api/updates/agents |
| Maintenance | http://192.168.2.203:8080/api/updates/maintenance | http://192.168.2.209:8080/api/updates/maintenance |

### Control Center
| Endpoint | Lab1 URL | Lab2 URL |
|----------|----------|----------|
| Status | http://192.168.2.203:8080/api/control-center/status | http://192.168.2.209:8080/api/control-center/status |
| Catalog | http://192.168.2.203:8080/api/control-center/catalog | http://192.168.2.209:8080/api/control-center/catalog |

**Vollständige API-Dokumentation:** [docs/reference/WEBUI_API.md](../docs/reference/WEBUI_API.md)

## Entwicklungs-Workflow

1. **Änderungen lokal testen:**
   ```bash
   python3 -c "from coder.webui.server import create_app; create_app(); print('OK')"
   ```

2. **Auf Lab1 & Lab2 deployen:** (siehe oben)

3. **Tests durchführen:**
   ```bash
   curl http://192.168.2.203:8080/api/health
   curl http://192.168.2.209:8080/api/health
   ```

4. **Änderungen commiten:**
   ```bash
   git add -A
   git commit -m "Fix: Beschreibung der Änderung"
   git push
   ```

---
*Letzte Aktualisierung: 2026-04-11* (v2.7.0-alpha)
