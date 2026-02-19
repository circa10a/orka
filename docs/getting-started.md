# Getting Started with Orka

This guide walks you through installing Orka, starting the daemon, and deploying your first application. You'll be up and running in under 5 minutes.

## Prerequisites

Before installing Orka, make sure you have:

1. **Python 3.10 or later**
   ```bash
   python3 --version  # Should be 3.10+
   ```

2. **Docker** (running)
   ```bash
   docker info  # Should show Docker engine details
   ```

3. **pip** (Python package manager)
   ```bash
   pip --version
   ```

> **macOS users**: Docker Desktop works perfectly. Make sure it's running before starting Orka.

## Installation

### From Source (Recommended)

```bash
# Clone the repository
git clone <repo-url>
cd kuberfuckies

# Install in development mode
pip install -e .

# Verify
orka --version
```

### Using Make

```bash
make install   # Install Orka
make dev       # Install with dev dependencies
```

## Starting Orka

### Start the Daemon

Orka runs as a background daemon that manages your containers:

```bash
# Start in background (recommended)
orka up

# Start in foreground (useful for debugging)
orka up -f

# Specify a custom port
orka up --port 9000

# Specify a custom home directory
orka up --home /opt/orka
```

### Verify It's Running

```bash
orka status
```

You should see:

```
╭─────────────────────────────╮
│  ● Orka v0.1.0 is running  │
│                             │
│  Endpoint: localhost:8420   │
│  PID:      12345            │
│  Apps:     0                │
│  Instances: 0               │
│  Uptime:   2s               │
╰─────────────────────────────╯
```

## Your First Deployment

### Option 1: Quick Deploy (Imperative)

Deploy an nginx web server with a single command:

```bash
orka deploy --image nginx:latest --name web --replicas 2 -p 80
```

This will:
1. Pull the `nginx:latest` image
2. Create an app named `web` with 2 replicas
3. Expose port 80

### Option 2: From a Manifest (Declarative)

Create a file called `my-app.yaml`:

```yaml
kind: App
name: web
namespace: default
spec:
  image: nginx:latest
  replicas: 2
  ports:
    - container_port: 80
      host_port: 8080
      expose: true
  health:
    http_path: /
    http_port: 80
    interval: 10
  resources:
    cpu: 0.5
    memory: 128M
```

Deploy it:

```bash
orka deploy -f my-app.yaml
```

### Option 3: Use the Template Generator

```bash
# Generate a template manifest
orka init

# Edit the generated file
vim orka.yaml

# Deploy
orka deploy -f orka.yaml
```

## Checking Your App

### List Apps

```bash
orka apps
```

Output:
```
╭──────┬───────────┬────────────────┬──────────┬───────┬──────────┬─────╮
│ NAME │ NAMESPACE │ IMAGE          │ STATUS   │ READY │ REPLICAS │ AGE │
├──────┼───────────┼────────────────┼──────────┼───────┼──────────┼─────┤
│ web  │ default   │ nginx:latest   │ ● running│  2    │    2     │ 30s │
╰──────┴───────────┴────────────────┴──────────┴───────┴──────────┴─────╯
```

### Get Detailed Info

```bash
orka app:info web
```

### View Logs

```bash
# All replicas
orka logs web

# Follow logs
orka logs web -f

# Last 50 lines
orka logs web --tail 50
```

### Execute a Command

```bash
orka exec web -- ls /usr/share/nginx/html
```

## Scaling

```bash
# Scale to 5 replicas
orka scale web 5

# Scale back down
orka scale web 2
```

## The Web Dashboard

Open the built-in web dashboard:

```bash
orka dashboard
```

This opens `http://localhost:8420` in your browser with:
- Real-time cluster overview
- App management controls
- Instance monitoring
- Event stream
- Resource management

## Deploying a Full Application

Let's deploy a more realistic application. Create `my-stack.yaml`:

```yaml
---
kind: Namespace
name: production

---
kind: Config
name: app-config
namespace: production
spec:
  data:
    LOG_LEVEL: info
    MAX_CONNECTIONS: "100"

---
kind: Secret
name: app-secrets
namespace: production
spec:
  data:
    DATABASE_URL: postgres://user:pass@db:5432/app
    SESSION_SECRET: random-secret-value

---
kind: App
name: api
namespace: production
spec:
  image: node:20-alpine
  replicas: 3
  command: ["node", "server.js"]
  ports:
    - container_port: 3000
      expose: true
  env:
    NODE_ENV: production
  config_refs:
    - app-config
  secret_refs:
    - app-secrets
  health:
    http_path: /health
    http_port: 3000
  resources:
    cpu: 1.0
    memory: 512M
  update_strategy: rolling
  rolling_update:
    max_surge: 1
    max_unavailable: 0
  autoscale:
    enabled: true
    min_replicas: 3
    max_replicas: 10
    cpu_threshold: 70

---
kind: Service
name: api-svc
namespace: production
spec:
  app: api
  port: 80
  target_port: 3000
  type: nodeport
```

Deploy the entire stack:

```bash
orka apply my-stack.yaml
```

Orka processes the multi-document YAML, creates resources in order (namespaces first, then configs/secrets, then apps and services), and gives you a running application.

## Stopping

### Stop an App

```bash
orka delete app web
```

### Stop Everything

```bash
# Stop all Orka-managed containers
orka cleanup

# Stop the daemon
orka down
```

### Clean Up Unused Resources

```bash
orka prune
```

## What's Next?

- **[Core Concepts](concepts.md)** — Understand Orka's architecture and resource model
- **[CLI Reference](cli-reference.md)** — Complete command documentation
- **[API Reference](api-reference.md)** — REST API details
- **[Examples](examples.md)** — Real-world deployment patterns
- **[Manifest Reference](manifests.md)** — Full YAML specification
