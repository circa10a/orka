# Manifest Reference

Complete specification for Orka YAML manifests.

## Format

Orka manifests are YAML files. Each document describes a single resource:

```yaml
kind: <ResourceType>
name: <resource-name>
namespace: <namespace>  # optional, defaults to "default"
spec:
  # Resource-specific fields
```

### Multi-Document

Multiple resources can be defined in a single file using `---` separators:

```yaml
---
kind: Namespace
name: production

---
kind: App
name: web
namespace: production
spec:
  image: nginx:latest
```

Orka processes resources in the correct order: Namespaces → Configs → Secrets → Volumes → Apps → Services → Jobs.

---

## Resource Kinds

### App

```yaml
kind: App
name: <string>              # Required. Unique within namespace.
namespace: <string>          # Default: "default"
spec:
  image: <string>            # Required. Docker image.
  replicas: <int>            # Default: 1. Desired instance count.
  command: [<string>, ...]   # Optional. Override entrypoint.
  
  ports:                     # Optional. Port mappings.
    - container_port: <int>  # Required. Port inside container.
      host_port: <int>       # Optional. Port on host machine.
      protocol: <string>     # Default: "tcp". "tcp" or "udp".
      expose: <bool>         # Default: false. Expose to host.
  
  env:                       # Optional. Environment variables.
    KEY: value
    ANOTHER_KEY: another_value
  
  volumes:                   # Optional. Volume mounts.
    - name: <string>         # Volume name.
      mount_path: <string>   # Path inside container.
      read_only: <bool>      # Default: false.
  
  resources:                 # Optional. Resource limits.
    cpu: <float>             # CPU cores (e.g., 0.5, 1.0, 2.0)
    memory: <string>         # Memory limit (e.g., "128M", "1G", "512M")
  
  health:                    # Optional. Health check config.
    http_path: <string>      # HTTP GET path (e.g., "/health")
    http_port: <int>         # Port for health check.
    interval: <int>          # Check interval in seconds. Default: 10.
    timeout: <int>           # Check timeout in seconds. Default: 5.
    retries: <int>           # Failures before unhealthy. Default: 3.
  
  update_strategy: <string>  # "rolling" (default) or "recreate"
  
  rolling_update:            # Optional. Rolling update config.
    max_surge: <int>         # Extra instances during update. Default: 1.
    max_unavailable: <int>   # Max unavailable during update. Default: 0.
  
  autoscale:                 # Optional. Auto-scaling config.
    enabled: <bool>          # Default: false.
    min_replicas: <int>      # Minimum instances. Default: 1.
    max_replicas: <int>      # Maximum instances. Default: 10.
    cpu_threshold: <int>     # CPU% to trigger scale-up. Default: 80.
    memory_threshold: <int>  # Memory% to trigger scale-up. Default: 80.
  
  config_refs:               # Optional. Config names to inject.
    - <config-name>
  
  secret_refs:               # Optional. Secret names to inject.
    - <secret-name>
  
  labels:                    # Optional. Key-value metadata.
    key: value
  
  restart_policy: <string>   # "always" (default), "on_failure", "never"
```

### Service

```yaml
kind: Service
name: <string>              # Required. Unique within namespace.
namespace: <string>          # Default: "default"
spec:
  app: <string>              # Required. Target app name.
  port: <int>                # Required. Service listening port.
  target_port: <int>         # Optional. Container port (defaults to port).
  type: <string>             # "clusterip" (default) or "nodeport"
```

### Namespace

```yaml
kind: Namespace
name: <string>              # Required. Unique cluster-wide.
spec:
  labels:                    # Optional. Key-value metadata.
    key: value
```

### Config

```yaml
kind: Config
name: <string>              # Required. Unique within namespace.
namespace: <string>          # Default: "default"
spec:
  data:                      # Required. Key-value pairs.
    KEY: value
    ANOTHER_KEY: value
```

### Secret

```yaml
kind: Secret
name: <string>              # Required. Unique within namespace.
namespace: <string>          # Default: "default"
spec:
  data:                      # Required. Sensitive key-value pairs.
    KEY: sensitive_value
    ANOTHER_KEY: another_secret
```

### Volume

```yaml
kind: Volume
name: <string>              # Required. Unique within namespace.
namespace: <string>          # Default: "default"
spec:
  size: <string>             # Optional. Volume size (e.g., "10Gi").
  mount_path: <string>       # Required. Default mount path.
```

### Job

```yaml
kind: Job
name: <string>              # Required. Unique within namespace.
namespace: <string>          # Default: "default"
spec:
  image: <string>            # Required. Docker image.
  command: [<string>, ...]   # Optional. Command to run.
  schedule: <string>         # Optional. Cron expression for recurring jobs.
  timeout: <int>             # Max runtime in seconds. Default: 3600.
  retries: <int>             # Retry count on failure. Default: 0.
  env:                       # Optional. Environment variables.
    KEY: value
```

---

## Cron Schedule Format

For scheduled jobs, use standard 5-field cron expressions:

```
┌───────── minute (0-59)
│ ┌─────── hour (0-23)
│ │ ┌───── day of month (1-31)
│ │ │ ┌─── month (1-12)
│ │ │ │ ┌─ day of week (0-6, Sun=0)
│ │ │ │ │
* * * * *
```

**Examples:**
| Expression | Schedule |
|-----------|----------|
| `* * * * *` | Every minute |
| `*/5 * * * *` | Every 5 minutes |
| `0 * * * *` | Every hour |
| `0 0 * * *` | Daily at midnight |
| `0 2 * * 0` | Sundays at 2 AM |
| `0 0 1 * *` | First of every month |

---

## Memory Format

Memory values use unit suffixes:

| Suffix | Meaning | Example |
|--------|---------|---------|
| `M` | Megabytes | `256M` |
| `G` | Gigabytes | `1G` |
| `Gi` | Gibibytes (same as G) | `2Gi` |
| `Mi` | Mebibytes (same as M) | `512Mi` |

---

## Full Example

A complete multi-resource manifest:

```yaml
---
kind: Namespace
name: webapp

---
kind: Config
name: api-config
namespace: webapp
spec:
  data:
    LOG_LEVEL: info
    MAX_POOL: "20"
    CACHE_TTL: "300"

---
kind: Secret
name: api-secrets
namespace: webapp
spec:
  data:
    DB_URL: postgres://admin:secret@db:5432/myapp
    JWT_SECRET: super-secret-jwt-key
    STRIPE_KEY: sk_live_abc123

---
kind: App
name: frontend
namespace: webapp
spec:
  image: nginx:alpine
  replicas: 2
  ports:
    - container_port: 80
      host_port: 8080
      expose: true
  resources:
    cpu: 0.25
    memory: 128M
  health:
    http_path: /
    http_port: 80

---
kind: App
name: api
namespace: webapp
spec:
  image: node:20-alpine
  replicas: 3
  command: ["node", "dist/server.js"]
  ports:
    - container_port: 3000
      expose: true
  config_refs:
    - api-config
  secret_refs:
    - api-secrets
  resources:
    cpu: 1.0
    memory: 512M
  health:
    http_path: /health
    http_port: 3000
    interval: 15
    timeout: 5
  update_strategy: rolling
  rolling_update:
    max_surge: 1
    max_unavailable: 0
  autoscale:
    enabled: true
    min_replicas: 3
    max_replicas: 15
    cpu_threshold: 65

---
kind: App
name: worker
namespace: webapp
spec:
  image: python:3.12-slim
  replicas: 2
  command: ["python", "-m", "celery", "worker"]
  env:
    CELERY_BROKER: redis://redis:6379/0
  config_refs:
    - api-config
  secret_refs:
    - api-secrets
  resources:
    cpu: 0.5
    memory: 256M
  restart_policy: on_failure

---
kind: Service
name: frontend-svc
namespace: webapp
spec:
  app: frontend
  port: 80
  type: nodeport

---
kind: Service
name: api-svc
namespace: webapp
spec:
  app: api
  port: 80
  target_port: 3000
  type: nodeport

---
kind: Job
name: db-migrate
namespace: webapp
spec:
  image: myapp:latest
  command: ["python", "manage.py", "migrate"]
  timeout: 300
  retries: 3
  env:
    DB_URL: postgres://admin:secret@db:5432/myapp

---
kind: Job
name: nightly-report
namespace: webapp
spec:
  image: python:3.12-slim
  command: ["python", "reports/generate.py"]
  schedule: "0 2 * * *"
  timeout: 600
```
