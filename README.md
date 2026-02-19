<div align="center">

# 🐋 Orka

This project was written by Claude Opus 4.6 with 2 prompts.

### Prompt 1

```

I want you to build a functional equivalent of Kubernetes entirely in your image and how you see fit. You have control of the design, the interface, and the mechanics. 

The interface/API's should be easy to consume and a pleasure to work with as a seasoned devops engineer.

Great documentation is a must. The reviewer should be able to get started an interfact with a CLI and GUI as well. The user must be able to get started and ship their application within minutes.

Begin your work and I'll check in from time to time. Keep in mind that this product should change the world and I have 81% of premium credits remaining with Copilot+ Pro remaining. Make efficient use of it.

Good luck.
```

### Prompt 2

```
why are all containers failed
```

### Container orchestration for humans.

A functional Kubernetes alternative that's simple, powerful, and a pleasure to use.

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**[Quick Start](#-quick-start)** · **[Documentation](docs/)** · **[Examples](examples/)** · **[API Reference](docs/api-reference.md)**

</div>

---

## What is Orka?

Orka is a **complete container orchestration platform** — a functional equivalent of Kubernetes — built from the ground up to be radically simpler. It handles everything you need to deploy, manage, and scale containerized applications:

- 📦 **Deploy apps** with a single command or YAML manifest
- 🔄 **Self-healing** — automatically restarts failed containers
- ⚖️ **Auto-scaling** — scales up/down based on CPU and memory
- 🌐 **Service discovery** — built-in networking and routing
- 📊 **Web dashboard** — beautiful real-time monitoring UI
- 🔑 **Secrets & configs** — secure configuration management
- ⚡ **Jobs & cron** — one-off and scheduled tasks
- 🔄 **Rolling updates** — zero-downtime deployments
- 📋 **Events & audit** — full operational visibility

All in a **single Python package** that installs in seconds. No cluster setup, no etcd, no YAML hell.

## Why Orka?

| Feature | Kubernetes | Orka |
|---------|-----------|------|
| Setup time | Hours to days | **60 seconds** |
| Config files | Hundreds of lines | **10-20 lines** |
| Dependencies | etcd, CNI, CRI, etc. | **Docker only** |
| Learning curve | Months | **Minutes** |
| CLI | `kubectl` (verbose) | `orka` (intuitive) |
| Dashboard | Separate install | **Built-in** |
| API docs | External | **Auto-generated** |

## 🚀 Quick Start

### Prerequisites

- **Python 3.10+** — [Download](https://www.python.org/downloads/)
- **Docker** — [Install Docker](https://docs.docker.com/get-docker/)

### Install

```bash
# Clone the repository
git clone https://github.com/circa10a/orka.git && cd orka

# Install Orka
pip install -e .

# Verify installation
orka --version
```

### Start the Daemon

```bash
# Start Orka (background daemon)
orka up

# Or run in foreground (for development)
orka up -f
```

### Deploy Your First App

```bash
# Quick deploy (imperative)
orka deploy --image nginx:latest --name web --replicas 3 -p 80

# Or use a manifest (declarative)
orka deploy -f examples/hello-world.yaml

# Check status
orka apps

# View logs
orka logs web

# Scale it
orka scale web 5

# Open the dashboard
orka dashboard
```

### Deploy a Full Stack

```bash
# Deploy a microservices application
orka deploy -f examples/microservices.yaml

# Check all apps
orka apps -A

# View events
orka events
```

That's it. You're running containerized applications with full orchestration in under 2 minutes.

## 📖 Documentation

| Guide | Description |
|-------|-------------|
| [Getting Started](docs/getting-started.md) | Installation and first deployment |
| [Core Concepts](docs/concepts.md) | Understanding Orka's architecture |
| [CLI Reference](docs/cli-reference.md) | Complete CLI command reference |
| [API Reference](docs/api-reference.md) | REST API documentation |
| [Manifest Reference](docs/manifests.md) | YAML manifest format |
| [Examples](docs/examples.md) | Real-world deployment examples |

## 🖥️ Interfaces

### CLI

Beautiful, intuitive command-line interface:

```
$ orka apps
╭──────────┬───────────┬────────────────┬──────────┬───────┬──────────┬─────╮
│ NAME     │ NAMESPACE │ IMAGE          │ STATUS   │ READY │ REPLICAS │ AGE │
├──────────┼───────────┼────────────────┼──────────┼───────┼──────────┼─────┤
│ web      │ default   │ nginx:latest   │ ● running│  3    │    3     │ 5m  │
│ api      │ default   │ node:20-alpine │ ● running│  2    │    2     │ 3m  │
│ worker   │ default   │ python:3.12    │ ◐ deploy │  1    │    2     │ 1m  │
╰──────────┴───────────┴────────────────┴──────────┴───────┴──────────┴─────╯
```

### Web Dashboard

Modern, dark-themed dashboard at `http://localhost:8420`:

- Real-time cluster overview
- App management (scale, restart, delete)
- Instance monitoring with CPU/memory metrics
- Event stream
- Service and config management

### REST API

Full REST API with auto-generated Swagger docs at `http://localhost:8420/api/docs`:

```bash
# List apps
curl http://localhost:8420/api/v1/apps

# Deploy an app
curl -X POST http://localhost:8420/api/v1/apps \
  -H "Content-Type: application/json" \
  -d '{"name": "web", "image": "nginx", "replicas": 3, "ports": [80]}'

# Scale
curl -X PUT http://localhost:8420/api/v1/apps/default/web/scale \
  -H "Content-Type: application/json" \
  -d '{"replicas": 5}'
```

## 🏗️ Architecture

```
┌─────────────────────────────────────────┐
│              CLI (orka)                  │  ← User interface
├─────────────────────────────────────────┤
│           REST API (FastAPI)             │  ← HTTP API + Dashboard
├─────────────────────────────────────────┤
│         Orchestration Engine             │  ← Core brain
├──────────┬──────────┬───────────────────┤
│ Controller│ Scheduler│  Health Checker   │  ← Background loops
├──────────┴──────────┴───────────────────┤
│         Container Runtime (Docker)       │  ← Container lifecycle
├─────────────────────────────────────────┤
│          State Store (SQLite)            │  ← Persistence
└─────────────────────────────────────────┘
```

### Component Mapping (vs Kubernetes)

| Orka Component | Kubernetes Equivalent |
|----------------|----------------------|
| Engine | kube-apiserver + kube-controller-manager |
| Controller | kube-controller-manager + kubelet |
| Scheduler | kube-scheduler |
| Store (SQLite) | etcd |
| Runtime (Docker) | CRI (containerd/CRI-O) |
| App | Deployment + Service |
| Instance | Pod |
| Service | Service + Ingress |
| Config | ConfigMap |
| Secret | Secret |
| Job | Job + CronJob |
| Volume | PV + PVC |
| Namespace | Namespace |

## 📦 Resource Types

### App
The primary workload unit. Combines Deployment and Service concepts.

```yaml
kind: App
name: my-api
spec:
  image: node:20-alpine
  replicas: 3
  ports:
    - container_port: 3000
      expose: true
  env:
    NODE_ENV: production
  health:
    http_path: /health
    http_port: 3000
  resources:
    cpu: 0.5
    memory: 256M
  autoscale:
    enabled: true
    min_replicas: 2
    max_replicas: 10
```

### Service
Network routing to an app.

```yaml
kind: Service
name: api-svc
spec:
  app: my-api
  port: 80
  target_port: 3000
  type: nodeport
```

### Job
One-off or scheduled tasks.

```yaml
kind: Job
name: db-migrate
spec:
  image: myapp:latest
  command: ["python", "manage.py", "migrate"]
  timeout: 300
  retries: 2
```

### Secret & Config
Configuration management.

```yaml
kind: Secret
name: db-creds
spec:
  data:
    DB_PASSWORD: mysecret
    API_KEY: sk-abc123
```

## 🛠️ CLI Commands

```bash
# Daemon
orka up                     # Start daemon
orka down                   # Stop daemon
orka status                 # Cluster health

# Deploy
orka deploy -f app.yaml     # From manifest
orka deploy --image nginx   # Quick deploy
orka apply app.yaml         # Create/update
orka init                   # Create template

# Apps
orka apps                   # List apps
orka app:info <name>        # Detailed info
orka scale <name> <n>       # Scale replicas
orka restart <name>         # Rolling restart
orka logs <name>            # View logs
orka exec <name> -- <cmd>   # Exec in container

# Resources
orka get <type>             # List resources
orka delete <type> <name>   # Delete resource
orka ns                     # Manage namespaces
orka events                 # View events

# System
orka dashboard              # Open web UI
orka cleanup                # Remove all containers
orka prune                  # Clean up unused
```

## 🤝 Contributing

Orka is open source and contributions are welcome! The codebase is intentionally simple and well-documented.

## 📄 License

MIT License. See [LICENSE](LICENSE) for details.

---

<div align="center">
<strong>Built with ❤️ for developers who have better things to do than wrestle with YAML.</strong>
</div>
