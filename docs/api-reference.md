# API Reference

Orka exposes a REST API on port **8420** (default). All endpoints return JSON.

**Base URL:** `http://localhost:8420`

**Interactive Docs:** `http://localhost:8420/api/docs` (Swagger UI, auto-generated)

## Authentication

No authentication is required for local development (v0.1). Future versions will support token-based auth.

## Common Headers

```
Content-Type: application/json
```

## Response Format

### Success

```json
{
  "status": "ok",
  "data": { ... }
}
```

### Resource List

```json
{
  "items": [ ... ],
  "count": 5
}
```

### Error

```json
{
  "error": "Description of what went wrong"
}
```

---

## System

### `GET /api/v1/status`

Cluster health and daemon status.

**Response:**
```json
{
  "status": "running",
  "version": "0.1.0",
  "uptime": 3600.5,
  "pid": 12345
}
```

### `GET /api/v1/health`

Simple health check.

**Response:**
```json
{
  "status": "ok"
}
```

### `GET /api/v1/version`

Version information.

**Response:**
```json
{
  "version": "0.1.0",
  "name": "Orka"
}
```

### `GET /api/v1/stats`

Cluster statistics.

**Response:**
```json
{
  "apps": 5,
  "instances": 12,
  "services": 3,
  "namespaces": 2,
  "jobs": 1,
  "configs": 4,
  "secrets": 2,
  "volumes": 1
}
```

---

## Apply (Declarative)

### `POST /api/v1/apply`

Apply a YAML manifest to create or update resources.

**Request Body:** Raw YAML string

```bash
curl -X POST http://localhost:8420/api/v1/apply \
  -H "Content-Type: application/x-yaml" \
  -d '
kind: App
name: web
spec:
  image: nginx:latest
  replicas: 3
'
```

**Response:**
```json
{
  "status": "ok",
  "results": [
    {"kind": "App", "name": "web", "action": "created"}
  ]
}
```

---

## Apps

### `GET /api/v1/apps`

List all apps.

**Query Parameters:**

| Param | Description | Default |
|-------|-------------|---------|
| `namespace` | Filter by namespace | (all) |

**Response:**
```json
{
  "items": [
    {
      "name": "web",
      "namespace": "default",
      "image": "nginx:latest",
      "replicas": 3,
      "status": "running",
      "created_at": "2024-01-15T10:30:00Z",
      "updated_at": "2024-01-15T10:31:00Z"
    }
  ],
  "count": 1
}
```

### `GET /api/v1/apps/{namespace}/{name}`

Get a specific app.

```bash
curl http://localhost:8420/api/v1/apps/default/web
```

### `POST /api/v1/apps`

Create an app (imperative).

**Request Body:**
```json
{
  "name": "web",
  "namespace": "default",
  "image": "nginx:latest",
  "replicas": 3,
  "ports": [80],
  "env": {"NODE_ENV": "production"},
  "command": null
}
```

**Response:**
```json
{
  "status": "ok",
  "app": { ... }
}
```

### `DELETE /api/v1/apps/{namespace}/{name}`

Delete an app and all its instances.

```bash
curl -X DELETE http://localhost:8420/api/v1/apps/default/web
```

### `PUT /api/v1/apps/{namespace}/{name}/scale`

Scale an app.

**Request Body:**
```json
{
  "replicas": 5
}
```

### `POST /api/v1/apps/{namespace}/{name}/restart`

Restart all instances of an app.

```bash
curl -X POST http://localhost:8420/api/v1/apps/default/web/restart
```

### `GET /api/v1/apps/{namespace}/{name}/logs`

Get app logs.

**Query Parameters:**

| Param | Description | Default |
|-------|-------------|---------|
| `tail` | Number of lines | `100` |
| `instance` | Specific instance name | (all) |

```bash
curl http://localhost:8420/api/v1/apps/default/web/logs?tail=50
```

### `POST /api/v1/apps/{namespace}/{name}/exec`

Execute a command in an app instance.

**Request Body:**
```json
{
  "command": ["ls", "-la", "/app"]
}
```

**Response:**
```json
{
  "output": "total 24\ndrwxr-xr-x ...",
  "exit_code": 0
}
```

---

## Instances

### `GET /api/v1/instances`

List all instances.

**Query Parameters:**

| Param | Description |
|-------|-------------|
| `namespace` | Filter by namespace |
| `app` | Filter by app name |

**Response:**
```json
{
  "items": [
    {
      "name": "web-a1b2c",
      "app_name": "web",
      "namespace": "default",
      "container_id": "abc123...",
      "status": "running",
      "health": "healthy",
      "ip": "172.18.0.5",
      "restart_count": 0,
      "metrics": {"cpu_percent": 2.5, "memory_mb": 45.3}
    }
  ],
  "count": 3
}
```

---

## Services

### `GET /api/v1/services`

List services.

| Param | Description |
|-------|-------------|
| `namespace` | Filter by namespace |

### `POST /api/v1/services`

Create a service.

**Request Body:**
```json
{
  "name": "api-svc",
  "namespace": "default",
  "app": "api",
  "port": 80,
  "target_port": 3000,
  "type": "nodeport"
}
```

### `DELETE /api/v1/services/{namespace}/{name}`

Delete a service.

---

## Namespaces

### `GET /api/v1/namespaces`

List all namespaces.

### `POST /api/v1/namespaces`

Create a namespace.

**Request Body:**
```json
{
  "name": "production",
  "labels": {"environment": "prod"}
}
```

### `DELETE /api/v1/namespaces/{name}`

Delete a namespace and all its resources.

---

## Secrets

### `GET /api/v1/secrets`

List secrets. Values are **redacted** in responses.

| Param | Description |
|-------|-------------|
| `namespace` | Filter by namespace |

**Response:**
```json
{
  "items": [
    {
      "name": "db-creds",
      "namespace": "default",
      "data": {
        "DATABASE_URL": "***REDACTED***",
        "API_KEY": "***REDACTED***"
      }
    }
  ]
}
```

### `POST /api/v1/secrets`

Create a secret.

**Request Body:**
```json
{
  "name": "db-creds",
  "namespace": "default",
  "data": {
    "DATABASE_URL": "postgres://user:pass@host/db",
    "API_KEY": "sk-secret"
  }
}
```

### `DELETE /api/v1/secrets/{namespace}/{name}`

Delete a secret.

---

## Configs

### `GET /api/v1/configs`

List configuration objects.

### `POST /api/v1/configs`

Create a config.

**Request Body:**
```json
{
  "name": "app-settings",
  "namespace": "default",
  "data": {
    "LOG_LEVEL": "debug",
    "TIMEOUT": "30"
  }
}
```

### `DELETE /api/v1/configs/{namespace}/{name}`

Delete a config.

---

## Volumes

### `GET /api/v1/volumes`

List volumes.

### `POST /api/v1/volumes`

Create a volume.

**Request Body:**
```json
{
  "name": "data-vol",
  "namespace": "default",
  "size": "10Gi",
  "mount_path": "/data"
}
```

### `DELETE /api/v1/volumes/{namespace}/{name}`

Delete a volume.

---

## Jobs

### `GET /api/v1/jobs`

List jobs.

### `POST /api/v1/jobs`

Create a job.

**Request Body:**
```json
{
  "name": "db-migrate",
  "namespace": "default",
  "image": "myapp:latest",
  "command": ["python", "manage.py", "migrate"],
  "timeout": 300,
  "retries": 2
}
```

### `POST /api/v1/jobs/{namespace}/{name}/trigger`

Manually trigger a job.

### `DELETE /api/v1/jobs/{namespace}/{name}`

Delete a job.

---

## Events

### `GET /api/v1/events`

List events.

**Query Parameters:**

| Param | Description | Default |
|-------|-------------|---------|
| `namespace` | Filter by namespace | (all) |
| `limit` | Max events to return | `50` |

**Response:**
```json
{
  "items": [
    {
      "kind": "app",
      "name": "web",
      "namespace": "default",
      "action": "created",
      "message": "App 'web' created with image nginx:latest",
      "severity": "info",
      "timestamp": "2024-01-15T10:30:00Z"
    }
  ],
  "count": 1
}
```

---

## System Operations

### `POST /api/v1/system/cleanup`

Remove all Orka-managed containers and reset state.

```bash
curl -X POST http://localhost:8420/api/v1/system/cleanup
```

### `POST /api/v1/system/prune`

Clean up stopped containers and unused resources.

```bash
curl -X POST http://localhost:8420/api/v1/system/prune
```

---

## HTTP Status Codes

| Code | Meaning |
|------|---------|
| `200` | Success |
| `201` | Resource created |
| `400` | Bad request (invalid input) |
| `404` | Resource not found |
| `409` | Conflict (resource already exists) |
| `500` | Internal server error |

## Rate Limiting

No rate limiting in v0.1. The API is designed for local use.

## Pagination

Not yet implemented. All list endpoints return full results. For large deployments, use namespace filtering.
