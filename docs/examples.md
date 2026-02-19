# Examples

Walkthrough of the example manifests included with Orka.

## Hello World

**File:** `examples/hello-world.yaml`

The simplest possible deployment — a single nginx container.

```bash
orka deploy -f examples/hello-world.yaml
```

What it creates:
- 1 nginx container
- Port 80 exposed
- HTTP health check on `/`

This is the "Hello World" of Orka. Use it to verify everything is working.

```bash
# Check it's running
orka apps

# View the single instance
orka get instances

# See the logs
orka logs hello-web
```

---

## Web App with Service

**File:** `examples/web-app.yaml`

A more realistic setup with 3 replicas, host port mapping, rolling updates, and a Service.

```bash
orka deploy -f examples/web-app.yaml
```

What it creates:
- 3 nginx replicas with resource limits
- Port 80 exposed on host port 8080
- Rolling update strategy (max surge 1, max unavailable 0)
- A NodePort Service routing external traffic

```bash
# Visit in browser
open http://localhost:8080

# Scale it
orka scale web-app 5

# Watch rolling restart
orka restart web-app
orka events
```

---

## Microservices Stack

**File:** `examples/microservices.yaml`

A complete microservices application with 5 apps, 3 services, and configuration.

```bash
orka deploy -f examples/microservices.yaml
```

What it creates:

| Resource | Type | Description |
|----------|------|-------------|
| `microservices` | Namespace | Isolated namespace |
| `micro-config` | Config | Shared configuration |
| `micro-secrets` | Secret | Database credentials |
| `frontend` | App | nginx (2 replicas) |
| `api` | App | Node.js API (3 replicas, autoscale) |
| `cache` | App | Redis (1 replica) |
| `worker` | App | Python worker (2 replicas) |
| `db` | App | PostgreSQL (1 replica) |
| `frontend-svc` | Service | Route to frontend |
| `api-svc` | Service | Route to API |
| `cache-svc` | Service | Route to Redis |

```bash
# Check all resources
orka apps -n microservices
orka get services -n microservices
orka get configs -n microservices

# Watch autoscaling on the API
orka app:info api -n microservices

# View events across the namespace
orka events -n microservices
```

This example demonstrates:
- Multi-document YAML
- Namespace isolation
- Config and Secret injection
- Autoscaling
- Rolling updates
- Multiple service types
- Full-stack architecture

---

## Jobs

**File:** `examples/jobs.yaml`

One-off and scheduled tasks.

```bash
orka deploy -f examples/jobs.yaml
```

What it creates:

| Job | Schedule | Purpose |
|-----|----------|---------|
| `migration` | One-off | Database migration |
| `cleanup-job` | Every 5 minutes | Cleanup temp files |
| `nightly-backup` | 2 AM daily | Database backup |

```bash
# Check job status
orka get jobs

# Manually trigger a job
curl -X POST http://localhost:8420/api/v1/jobs/default/nightly-backup/trigger

# View events
orka events
```

---

## Autoscale Demo

**File:** `examples/autoscale.yaml`

Demonstrates auto-scaling with CPU-based rules.

```bash
orka deploy -f examples/autoscale.yaml
```

Configuration:
- Starts with 2 replicas
- Min: 2, Max: 10
- Scales up when CPU > 60%
- Includes health checks

```bash
# Watch the app
orka app:info autoscale-demo

# Monitor events for scaling decisions
orka events

# Check current replica count
orka apps
```

---

## Creating Your Own

Use `orka init` to generate a template:

```bash
orka init
```

This creates `orka.yaml` with a fully documented template. Edit it and deploy:

```bash
vim orka.yaml
orka deploy -f orka.yaml
```

### Quick Tips

1. **Start simple** — one App, one replica, no health checks
2. **Add health checks** — once the app is working
3. **Add replicas** — scale up for reliability
4. **Add services** — when you need stable networking
5. **Add configs/secrets** — extract configuration
6. **Enable autoscale** — for production workloads

### Troubleshooting Deployments

```bash
# Check events for errors
orka events

# View detailed app info
orka app:info <name>

# Check instance status
orka get instances

# View container logs
orka logs <name>

# Exec into a container
orka exec <name> -- sh
```
