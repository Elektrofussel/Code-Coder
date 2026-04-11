# Code-Coder WebUI API Reference

> **Version:** 2.7.0-alpha  
> **Last Updated:** 2026-04-11

## Overview

The Code-Coder WebUI provides a REST API with Server-Sent Events (SSE) for real-time functionality. The API is organized around the following resource categories:

- [System & Health](#system--health)
- [Projects](#projects)
- [Agents](#agents)
- [Orchestrator](#orchestrator)
- [Boss Chat](#boss-chat)
- [Git Operations](#git-operations)
- [Workspace](#workspace)
- [Updates & Maintenance](#updates--maintenance)
- [Control Center](#control-center)
- [Backup & Restore](#backup--restore)

## Base URL

```
Default: http://localhost:8080/api
```

## Authentication

### API Key Authentication (Optional)

Set `CODER_API_KEY` environment variable to enable API key authentication.

**Header-based:**
```
X-API-Key: your-api-key
```

**Query parameter:**
```
GET /api/health?api_key=your-api-key
```

### Public Endpoints

The following endpoints are always accessible without authentication:

- `GET /api/health` - Health check
- `GET /api/version` - Version information
- `GET /api/changelog` - API changelog

## System & Health

### Health Check
```
GET /api/health
```

Returns system health status including filesystem, projects, and agents.

**Response:**
```json
{
  "status": "healthy",
  "checks": {
    "filesystem": "ok",
    "projects": "ok",
    "agents": "ok"
  },
  "timestamp": "2026-04-11T14:30:00Z"
}
```

### Version Information
```
GET /api/version
```

**Response:**
```json
{
  "version": "2.7.0-alpha",
  "api_version": "1.0.0",
  "deprecated": false,
  "deprecation_message": null
}
```

### Dashboard
```
GET /api/dashboard
```

Returns dashboard overview with projects, agents, and system info.

### System Information
```
GET /api/system/info
```

**Response:**
```json
{
  "version": "2.7.0-alpha",
  "python_version": "3.12.0",
  "agents": [...],
  "config": { ... }
}
```

### System Logs (SSE)
```
GET /api/system/logs
```

Server-Sent Events stream for real-time system logs.

## Projects

### List Projects
```
GET /api/projects?page=1&per_page=20
```

**Response:**
```json
{
  "projects": [...],
  "pagination": {
    "page": 1,
    "per_page": 20,
    "total": 100,
    "total_pages": 5
  }
}
```

### Create Project
```
POST /api/projects
```

**Body:**
```json
{
  "name": "My Project",
  "path": "/path/to/project",
  "description": "Optional description"
}
```

### Get Active Project
```
GET /api/projects/active
```

### Switch Project
```
POST /api/projects/{id}/switch
```

### Clone Git Repository
```
POST /api/projects/clone
```

**Body:**
```json
{
  "url": "https://github.com/user/repo.git",
  "name": "repo",
  "set_active": true
}
```

## Agents

### List Agents
```
GET /api/agents?page=1&per_page=20&include_health=true
```

### Get Agent Details
```
GET /api/agents/{name}
```

### Agent Health Check
```
GET /api/agents/{name}/health
```

### Test Agent
```
POST /api/agents/{name}/test
```

### Batch Health Check
```
POST /api/agents/health/batch
```

**Body:**
```json
{
  "agents": ["claude", "kimi", "codex"]
}
```

### Clear Health Cache
```
POST /api/agents/cache/clear
```

## Orchestrator

### Get Status
```
GET /api/orchestrator/status
```

### Start Orchestrator
```
POST /api/orchestrator/start
```

### Run Project
```
POST /api/orchestrator/run
```

**Body:**
```json
{
  "project_id": "uuid",
  "config": { ... }
}
```

### Stream Logs (SSE)
```
GET /api/orchestrator/logs/stream
```

## Boss Chat

### Get Chat History
```
GET /api/boss-chat?project_id=uuid
```

### Send Message
```
POST /api/boss-chat/message
```

**Body:**
```json
{
  "message": "Hello",
  "project_id": "uuid",
  "context": { ... }
}
```

### Stream Response (SSE)
```
GET /api/boss-chat/stream?message=Hello&project_id=uuid
```

### Create Async Job
```
POST /api/boss-chat/jobs
```

### Get Job Status
```
GET /api/boss-chat/jobs/{job_id}
```

### Cancel Job
```
POST /api/boss-chat/jobs/{job_id}/cancel
```

## Git Operations

### Git Status
```
GET /api/git/status?project_id=uuid
```

### List Branches
```
GET /api/git/branches?project_id=uuid
```

### Commit
```
POST /api/git/commit
```

**Body:**
```json
{
  "project_id": "uuid",
  "message": "Commit message",
  "files": ["file1.py", "file2.py"]
}
```

### Push/Pull
```
POST /api/git/push
POST /api/git/pull
```

## Workspace

### List Directory
```
GET /api/workspace?path=/subdir
```

### Get File Tree
```
GET /api/workspace/tree?path=/
```

### Get File Content
```
GET /api/workspace/{path}/content
```

### Update File
```
PUT /api/workspace/{path}
```

**Body:** Raw file content

### Upload File
```
POST /api/workspace/{path}/upload
```

**Body:** Multipart form data with `file` field

### Download File
```
GET /api/workspace/{path}/download
```

## Updates & Maintenance

### Check for Updates
```
GET /api/updates/check
```

### Check Agent Versions
```
GET /api/updates/agents
```

### Install Updates (SSE)
```
GET /api/updates/install/stream
```

### List Git Stashes
```
GET /api/updates/maintenance/stashes
```

### Drift Analysis
```
GET /api/updates/maintenance/drift
```

### Rollback Release
```
POST /api/updates/rollback/release
```

**Body:**
```json
{
  "version": "v2.6.0"
}
```

## Control Center

### Get Status
```
GET /api/control-center/status
```

### Get Catalog
```
GET /api/control-center/catalog
```

### Setup
```
POST /api/control-center/setup
```

### Sync
```
POST /api/control-center/sync
```

### Delete Agent
```
DELETE /api/control-center/agents/{agent_id}
```

## Backup & Restore

### Export Backup
```
POST /api/backup/export
```

### Import Backup
```
POST /api/backup/import
```

**Body:** Multipart form data with backup file

### List Backups
```
GET /api/backup/list
```

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `CODER_WEBUI_HOST` | `0.0.0.0` | Bind host address |
| `CODER_WEBUI_PORT` | `8080` | Port number |
| `CODER_WEBUI_DEBUG` | `false` | Enable debug mode |
| `CODER_WEBUI_DATA_DIR` | `~/.coder/webui` | Data directory path |
| `CODER_WEBUI_SECRET_KEY` | Auto-generated | Flask secret key |
| `CODER_WEBUI_CORS_ORIGINS` | `*` | CORS origins (comma-separated) |
| `CODER_WEBUI_LOG_LEVEL` | `INFO` | Logging level |
| `CODER_API_KEY` | - | API authentication key |
| `CODER_MAX_UPLOAD_SIZE` | `104857600` | Max upload size in bytes (100MB) |
| `CODER_DATABASE_URL` | `sqlite:///...` | Database URL |
| `CODER_USE_DATABASE` | `true` | Enable database persistence |
| `CODER_REQUEST_TIMEOUT` | `30` | Request timeout in seconds |

## Error Handling

### HTTP Status Codes

| Code | Meaning |
|------|---------|
| 200 | Success |
| 400 | Bad Request - Invalid parameters |
| 401 | Unauthorized - Invalid or missing API key |
| 404 | Not Found - Resource doesn't exist |
| 429 | Too Many Requests - Rate limit exceeded |
| 500 | Internal Server Error |

### Error Response Format
```json
{
  "success": false,
  "error": "Error message",
  "details": { ... }
}
```

## Rate Limiting

When enabled (`CODER_WEBUI_ENABLE_IN_MEMORY_RATE_LIMIT=true`):

- General API: 100 requests per 60 seconds per IP
- Upload endpoints: 10 uploads per 60 seconds per IP

Rate limit headers (when applicable):
```
X-RateLimit-Limit: 100
X-RateLimit-Remaining: 95
X-RateLimit-Reset: 1712847600
```

## Server-Sent Events (SSE)

SSE endpoints stream events in real-time:

```
GET /api/system/logs
GET /api/boss-chat/stream
GET /api/orchestrator/logs/stream
GET /api/updates/install/stream
```

**Event Format:**
```
data: {"type": "log", "message": "..."}

event: complete
data: {"status": "success"}
```

## See Also

- [Deployment Guide](../manuals/WEBUI_DEPLOYMENT.md)
- [Configuration Reference](./CONFIGURATION.md)
- [Troubleshooting](../manuals/TROUBLESHOOTING.md)
