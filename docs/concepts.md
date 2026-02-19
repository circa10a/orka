# Core Concepts

This guide explains Orka's architecture, resource model, and how it maps to Kubernetes concepts you may already know.

## Architecture Overview

Orka is a single-process system with multiple internal components:

```
┌──────────────────────────────────────────────────────────┐
│                        User                               │
│              ┌──────────┐  ┌────────────┐                │
│              │   CLI    │  │ Dashboard  │                 │
│              └────┬─────┘  └─────┬──────┘                │
│                   │              │                        │
├───────────────────┴──────────────┴───────────────────────┤
│                    REST API (FastAPI)                      │
│                    Port 8420 (default)                     │
├──────────────────────────────────────────────────────────┤
│                  Orchestration Engine                      │
│    ┌──────────────┬──────────────┬───────────────┐       │
│    │  Reconciler  │ Health Check │ Job Scheduler  │       │
│    │  (10s loop)  │ (15s loop)   │ (60s loop)    │       │
│    └──────────────┴──────────────┴───────────────┘       │
├──────────────────────────────────────────────────────────┤
│              Container Runtime (Docker SDK)                │
├──────────────────────────────────────────────────────────┤
│               State Store (SQLite + WAL)                  │
│                   ~/.orka/orka.db                         │
└──────────────────────────────────────────────────────────┘
```

### Components

| Component | Purpose | K8s Equivalent |
|-----------|---------|----------------|
| **REST API** | HTTP server for all operations | kube-apiserver |
| **Engine** | Coordinates deployments and resource management | kube-controller-manager |
| **Reconciler** | Ensures desired state matches actual state | kube-controller-manager |
| **Health Checker** | Monitors instance health via HTTP probes | kubelet liveness/readiness |
| **Job Scheduler** | Runs one-off and cron jobs | kube-scheduler + job-controller |
| **Container Runtime** | Manages Docker containers | kubelet + CRI |
| **State Store** | Persists all cluster state | etcd |

## Resource Model

Orka manages **8 resource types** plus events. Here's how they relate:

```
Namespace
 ├── App (workload)
 │    ├── Instance (container)
 │    ├── Instance
 │    └── Instance
 ├── Service (networking)
 ├── Config (configuration)
 ├── Secret (sensitive configuration)
 ├── Volume (persistent storage)
 └── Job (one-off / scheduled task)
```

### Namespace

Logical isolation boundary for resources.

| Field | Description |
|-------|-------------|
| `name` | Unique identifier |
| `labels` | Key-value metadata |

A `default` namespace is created automatically.

```yaml
kind: Namespace
name: production
spec:
  labels:
    environment: prod
    team: backend
```

**K8s mapping**: Same concept, same purpose.

### App

The **primary workload** — a deployable application. This is a unified concept combining Kubernetes Deployment + Pod spec.

| Field | Description | Default |
|-------|-------------|---------|
| `name` | Unique identifier within namespace | required |
| `namespace` | Namespace to deploy in | `default` |
| `image` | Container image | required |
| `replicas` | Desired instance count | `1` |
| `command` | Override container entrypoint | image default |
| `ports` | Port mappings | `[]` |
| `env` | Environment variables (key-value) | `{}` |
| `volumes` | Volume mounts | `[]` |
| `resources` | CPU/memory limits | unlimited |
| `health` | Health check configuration | none |
| `update_strategy` | `rolling` or `recreate` | `rolling` |
| `rolling_update` | Rolling update parameters | surge=1, unavail=0 |
| `autoscale` | Auto-scaling configuration | disabled |
| `config_refs` | Configs to inject as env vars | `[]` |
| `secret_refs` | Secrets to inject as env vars | `[]` |
| `labels` | Key-value metadata | `{}` |

**App Status Lifecycle**:
```
created → deploying → running → [scaling/updating] → [failed]
                                                       ↓
                                                   [stopped]
```

**K8s mapping**: Combines `Deployment`, `ReplicaSet`, and most `Pod` spec fields.

### Instance

A **running container** managed by an App. You don't create instances directly — they are managed by the App's `replicas` field.

| Field | Description |
|-------|-------------|
| `name` | Auto-generated (`appname-xxxxx`) |
| `container_id` | Docker container ID |
| `status` | `pending`, `starting`, `running`, `stopped`, `failed`, `terminated` |
| `health` | `unknown`, `healthy`, `unhealthy` |
| `ip` | Container IP address |
| `restart_count` | Number of restarts |
| `metrics` | CPU/memory usage |

**K8s mapping**: Simplified `Pod` — one container per instance (no sidecars/init containers).

### Service

Network routing to an App.

| Field | Description | Default |
|-------|-------------|---------|
| `name` | Unique identifier | required |
| `app` | Target app name | required |
| `port` | Listening port | required |
| `target_port` | Container port to route to | same as `port` |
| `type` | `clusterip` or `nodeport` | `clusterip` |

```yaml
kind: Service
name: api-svc
spec:
  app: my-api
  port: 80
  target_port: 3000
  type: nodeport
```

**K8s mapping**: Combines `Service` and simple `Ingress` use cases.

### Config

Non-sensitive key-value configuration that can be injected into apps as environment variables.

```yaml
kind: Config
name: app-settings
spec:
  data:
    LOG_LEVEL: debug
    API_TIMEOUT: "30"
    FEATURE_FLAGS: "new-ui,dark-mode"
```

Reference in an App:
```yaml
kind: App
name: my-app
spec:
  config_refs:
    - app-settings
```

**K8s mapping**: `ConfigMap`

### Secret

Sensitive key-value data. Stored in base64 in the state store. Redacted in API responses.

```yaml
kind: Secret
name: db-creds
spec:
  data:
    DATABASE_URL: postgres://user:pass@host/db
    API_KEY: sk-secret-key
```

**K8s mapping**: `Secret`

### Volume

Named persistent storage that can be mounted into apps.

```yaml
kind: Volume
name: data-vol
spec:
  size: 10Gi
  mount_path: /data
```

**K8s mapping**: `PersistentVolume` + `PersistentVolumeClaim` combined.

### Job

One-off or scheduled tasks.

| Field | Description | Default |
|-------|-------------|---------|
| `name` | Unique identifier | required |
| `image` | Container image | required |
| `command` | Command to run | image default |
| `schedule` | Cron expression (for recurring) | none (one-off) |
| `timeout` | Max runtime in seconds | `3600` |
| `retries` | Retry count on failure | `0` |

```yaml
# One-off job
kind: Job
name: db-migrate
spec:
  image: myapp:latest
  command: ["python", "manage.py", "migrate"]
  timeout: 300

# Cron job
kind: Job
name: cleanup
spec:
  image: busybox
  command: ["sh", "-c", "echo cleaning up"]
  schedule: "0 * * * *"  # Every hour
```

**K8s mapping**: `Job` (one-off) and `CronJob` (scheduled) combined.

## Key Concepts

### Desired State vs Actual State

Orka follows a **declarative model**. You specify the desired state (e.g., "3 replicas of my app") and Orka's reconciliation loop continuously works to make reality match:

1. You set `replicas: 3` for an app
2. The reconciler checks Docker every 10 seconds
3. If only 2 containers are running, it creates one more
4. If 4 are running, it terminates one
5. If a container crashes, it restarts or replaces it

### Self-Healing

The health checker runs every 15 seconds:

1. **HTTP health checks**: If your app defines a `health.http_path`, Orka sends HTTP GET requests to it
2. **Docker health**: Falls back to Docker's built-in health status
3. **Container existence**: Verifies the container exists and is running

If an instance becomes unhealthy:
1. Restart the container (up to 5 times)
2. If restarts don't help, remove and replace the instance
3. All actions are logged as events

### Auto-Scaling

When enabled on an app, the controller monitors CPU usage:

```yaml
autoscale:
  enabled: true
  min_replicas: 2
  max_replicas: 10
  cpu_threshold: 70  # Scale up when CPU > 70%
```

- Scales up by 1 when average CPU exceeds the threshold
- Scales down by 1 when average CPU is below half the threshold
- Respects min/max replica bounds
- Evaluates every 60 seconds

### Rolling Updates

When updating an app (image change, config change), Orka performs a rolling update:

1. Create new instances (up to `max_surge` extra)
2. Wait for new instance to be healthy
3. Remove old instances (up to `max_unavailable` at a time)
4. Repeat until all instances are replaced

Default: `max_surge: 1`, `max_unavailable: 0` (safest — always maintains full capacity).

### Namespaces

Namespaces provide logical isolation:
- Default namespace: `default` (always exists)
- All resources belong to a namespace
- Use `--namespace` or `-n` flag in CLI to target specific namespaces
- Use `-A` flag to list across all namespaces

### Labels

Apps and namespaces support labels — arbitrary key-value pairs for organization:

```yaml
spec:
  labels:
    team: backend
    tier: web
    version: "2.0"
```

### Events

Orka records events for all significant operations:

| Severity | Examples |
|----------|---------|
| `info` | App created, scaled, image pulled |
| `warning` | Health check failed, instance restarted |
| `error` | Instance failed, couldn't pull image |

View events:
```bash
orka events
```

## Port: 8420

By default, Orka's API server runs on port **8420**. This single port serves:

- REST API at `/api/v1/*`
- Swagger docs at `/api/docs`
- Web dashboard at `/`

Change it with:
```bash
orka up --port 9000
```

## Data Directory

All Orka data lives in `~/.orka/`:

```
~/.orka/
├── orka.db       # SQLite database (all state)
├── daemon.pid    # Process ID file
└── daemon.log    # Daemon log output
```

Change it with:
```bash
orka up --home /opt/orka
```
