# WebUI Deployment Guide

> **Version:** 2.7.0-alpha

## Overview

This guide covers deploying the Code-Coder WebUI in production environments.

## Quick Start

### Using the Installer

```bash
# Download and run the installer
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/main/install-coder.sh | sudo bash

# Or with options
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/main/install-coder.sh | \
  sudo bash -s -- --target-user coder --install-path /opt/code-coder
```

### Manual Installation

```bash
# Clone the repository
git clone https://git.ezzmor.cloud/ezzmor/Code-Coder.git /opt/code-coder
cd /opt/code-coder

# Install dependencies
pip install -e ".[webui]"

# Start the WebUI
python -m coder.webui.server
```

## Production Deployment

### Systemd Service

Create `/etc/systemd/system/coder-webui.service`:

```ini
[Unit]
Description=Code-Coder WebUI
After=network.target

[Service]
Type=simple
User=coder
Group=coder
WorkingDirectory=/opt/code-coder
Environment="CODER_WEBUI_HOST=0.0.0.0"
Environment="CODER_WEBUI_PORT=8080"
Environment="CODER_WEBUI_LOG_LEVEL=INFO"
Environment="CODER_API_KEY=your-secure-api-key"
Environment="CODER_WEBUI_DATA_DIR=/var/lib/coder/webui"
ExecStart=/usr/local/bin/coder-webui
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

Enable and start:
```bash
sudo systemctl daemon-reload
sudo systemctl enable coder-webui
sudo systemctl start coder-webui
```

### Gunicorn Production Server

```bash
# Install gunicorn
pip install gunicorn

# Run with gunicorn
gunicorn -w 4 -b 0.0.0.0:8080 "coder.webui.server:create_app()"
```

### Nginx Reverse Proxy

```nginx
server {
    listen 80;
    server_name coder.example.com;
    
    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        
        # SSE support
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 86400;
    }
    
    # WebSocket/SSE optimization
    location /api/notifications {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_cache off;
    }
}
```

### SSL/TLS with Let's Encrypt

```bash
# Install certbot
sudo apt install certbot python3-certbot-nginx

# Obtain certificate
sudo certbot --nginx -d coder.example.com
```

## Configuration

### Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `CODER_WEBUI_HOST` | No | `0.0.0.0` | Bind address |
| `CODER_WEBUI_PORT` | No | `8080` | Port number |
| `CODER_WEBUI_SECRET_KEY` | Yes | Auto-generated | Flask secret key |
| `CODER_API_KEY` | Recommended | - | API authentication |
| `CODER_WEBUI_DATA_DIR` | No | `~/.coder/webui` | Data directory |
| `CODER_DATABASE_URL` | No | SQLite | Database connection |

### Data Directory Permissions

```bash
# Create data directory
sudo mkdir -p /var/lib/coder/webui
sudo chown -R coder:coder /var/lib/coder/webui
sudo chmod 750 /var/lib/coder/webui
```

## Docker Deployment

### Dockerfile

```dockerfile
FROM python:3.12-slim

WORKDIR /app

COPY . /app
RUN pip install -e ".[webui]"

ENV CODER_WEBUI_HOST=0.0.0.0
ENV CODER_WEBUI_PORT=8080

EXPOSE 8080

CMD ["python", "-m", "coder.webui.server"]
```

### docker-compose.yml

```yaml
version: '3.8'

services:
  code-coder:
    build: .
    ports:
      - "8080:8080"
    environment:
      - CODER_WEBUI_HOST=0.0.0.0
      - CODER_WEBUI_PORT=8080
      - CODER_API_KEY=${CODER_API_KEY}
      - CODER_WEBUI_DATA_DIR=/data
    volumes:
      - ./data:/data
      - ./projects:/projects
    restart: unless-stopped
```

## Lab Deployment (Testing)

For development/testing environments:

```bash
# Lab1
ssh -i ~/.ssh/lxc_lab1 root@192.168.2.203

# Deploy
cd /opt/code-coder && git pull
systemctl restart coder-webui

# Check status
curl http://192.168.2.203:8080/api/health
```

## Troubleshooting

### Service Won't Start

```bash
# Check logs
sudo journalctl -u coder-webui -f

# Verify syntax
python -c "from coder.webui.server import create_app; create_app()"
```

### Permission Denied

```bash
# Fix permissions
sudo chown -R coder:coder /opt/code-coder
sudo chown -R coder:coder /var/lib/coder
```

### Port Already in Use

```bash
# Find process using port 8080
sudo lsof -i :8080

# Kill or reconfigure
sudo systemctl stop coder-webui
# Edit port in /etc/systemd/system/coder-webui.service
sudo systemctl daemon-reload
sudo systemctl start coder-webui
```

## Security Considerations

1. **Always set `CODER_API_KEY`** in production
2. **Use HTTPS** with valid SSL certificates
3. **Restrict CORS** with `CODER_WEBUI_CORS_ORIGINS`
4. **Run as non-root user**
5. **Enable firewall** (ufw/iptables)
6. **Regular backups** of data directory

## See Also

- [API Reference](../reference/WEBUI_API.md)
- [Configuration Reference](../reference/CONFIGURATION.md)
- [Troubleshooting Guide](./TROUBLESHOOTING.md)
