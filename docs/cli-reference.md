# CLI Reference

Complete reference for the `orka` command-line interface.

## Global Options

| Flag | Description | Default |
|------|-------------|---------|
| `--version` | Show Orka version | — |
| `--help` | Show help message | — |

## Daemon Management

### `orka up`

Start the Orka daemon.

```bash
orka up [OPTIONS]
```

| Option | Description | Default |
|--------|-------------|---------|
| `--port, -p` | API server port | `8420` |
| `--host, -h` | Bind address | `0.0.0.0` |
| `--home` | Data directory | `~/.orka` |
| `--foreground, -f` | Run in foreground (don't daemonize) | `false` |

**Examples:**
```bash
orka up                     # Start daemon (background)
orka up -f                  # Start in foreground
orka up --port 9000         # Custom port
orka up --home /opt/orka    # Custom data directory
```

### `orka down`

Stop the Orka daemon.

```bash
orka down
```

Reads the PID from `~/.orka/daemon.pid` and sends SIGTERM.

### `orka status`

Show cluster health and overview.

```bash
orka status
```

Displays:
- Daemon status (running/stopped)
- API endpoint
- PID and uptime
- App and instance counts
- Resource usage summary

---

## Deployment

### `orka deploy`

Deploy an application.

```bash
orka deploy [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `--file, -f` | Path to YAML manifest |
| `--image, -i` | Container image (quick deploy) |
| `--name, -n` | App name (with --image) |
| `--replicas, -r` | Number of replicas | 
| `--port, -p` | Port to expose |
| `--namespace, --ns` | Target namespace |
| `--env, -e` | Environment variable (KEY=VALUE, repeatable) |
| `--command` | Override container command |

**Examples:**
```bash
# Deploy from manifest
orka deploy -f app.yaml
orka deploy -f examples/microservices.yaml

# Quick deploy
orka deploy --image nginx:latest --name web
orka deploy --image redis:7 --name cache --replicas 3
orka deploy --image node:20 --name api -p 3000 -e NODE_ENV=production
```

### `orka apply`

Apply a manifest (create or update resources).

```bash
orka apply <FILE>
```

Supports multi-document YAML files (separated by `---`).

**Examples:**
```bash
orka apply app.yaml
orka apply examples/microservices.yaml
```

### `orka init`

Generate a template manifest file.

```bash
orka init
```

Creates `orka.yaml` in the current directory with a documented template.

---

## App Management

### `orka apps`

List all applications.

```bash
orka apps [OPTIONS]
```

| Option | Description | Default |
|--------|-------------|---------|
| `--namespace, -n` | Filter by namespace | `default` |
| `-A, --all-namespaces` | Show all namespaces | `false` |
| `--output, -o` | Output format: `table`, `json`, `yaml`, `wide` | `table` |

**Examples:**
```bash
orka apps                  # Default namespace
orka apps -A               # All namespaces
orka apps -o json          # JSON output
orka apps -n production    # Production namespace
orka apps -o wide          # Extra columns
```

### `orka app:info`

Show detailed information about an app.

```bash
orka app:info <APP_NAME> [OPTIONS]
```

| Option | Description | Default |
|--------|-------------|---------|
| `--namespace, -n` | Namespace | `default` |

Displays:
- App configuration
- Instance list with status
- Resource usage
- Events

**Example:**
```bash
orka app:info web
orka app:info api -n production
```

### `orka scale`

Scale an app to a specific replica count.

```bash
orka scale <APP_NAME> <REPLICAS> [OPTIONS]
```

| Option | Description | Default |
|--------|-------------|---------|
| `--namespace, -n` | Namespace | `default` |

**Examples:**
```bash
orka scale web 5           # Scale web app to 5 replicas
orka scale api 10 -n prod  # Scale api in prod namespace
orka scale worker 0        # Scale to zero (stop all instances)
```

### `orka restart`

Restart all instances of an app (rolling restart).

```bash
orka restart <APP_NAME> [OPTIONS]
```

| Option | Description | Default |
|--------|-------------|---------|
| `--namespace, -n` | Namespace | `default` |

**Example:**
```bash
orka restart web
```

### `orka logs`

View application logs.

```bash
orka logs <APP_NAME> [OPTIONS]
```

| Option | Description | Default |
|--------|-------------|---------|
| `--namespace, -n` | Namespace | `default` |
| `--follow, -f` | Stream logs in real-time | `false` |
| `--tail` | Number of lines to show | `100` |
| `--instance` | Specific instance name | all instances |

**Examples:**
```bash
orka logs web              # Last 100 lines from all instances
orka logs web -f           # Stream logs
orka logs web --tail 50    # Last 50 lines
orka logs web --instance web-a1b2c  # Specific instance
```

### `orka exec`

Execute a command in a running instance.

```bash
orka exec <APP_NAME> [OPTIONS] -- <COMMAND...>
```

| Option | Description | Default |
|--------|-------------|---------|
| `--namespace, -n` | Namespace | `default` |

**Examples:**
```bash
orka exec web -- ls /var/log
orka exec web -- sh -c "cat /etc/hostname"
orka exec api -n prod -- node -e "console.log('hello')"
```

---

## Resource Management

### `orka get`

List resources of a given type.

```bash
orka get <RESOURCE_TYPE> [OPTIONS]
```

Supported types: `apps`, `instances`, `services`, `namespaces`, `secrets`, `configs`, `volumes`, `jobs`

| Option | Description | Default |
|--------|-------------|---------|
| `--namespace, -n` | Namespace | `default` |
| `-A, --all-namespaces` | All namespaces | `false` |
| `--output, -o` | Output format | `table` |

**Examples:**
```bash
orka get services           # List services
orka get instances          # List instances
orka get secrets -n prod    # Secrets in prod
orka get jobs -A            # All jobs
orka get configs -o json    # Configs as JSON
```

### `orka delete`

Delete a resource.

```bash
orka delete <RESOURCE_TYPE> <NAME> [OPTIONS]
```

Supported types: `app`, `service`, `namespace`, `secret`, `config`, `volume`, `job`

| Option | Description | Default |
|--------|-------------|---------|
| `--namespace, -n` | Namespace | `default` |

**Examples:**
```bash
orka delete app web         # Delete app and all its instances
orka delete service api-svc # Delete a service
orka delete namespace dev   # Delete namespace and all resources
orka delete secret db-creds -n prod
```

---

## Namespace Management

### `orka ns`

List or manage namespaces.

```bash
orka ns [OPTIONS]
```

Without arguments, lists all namespaces.

| Option | Description |
|--------|-------------|
| `--create, -c` | Create a new namespace |

**Examples:**
```bash
orka ns                     # List namespaces
orka ns -c production       # Create namespace
orka ns -c staging          # Create another
```

---

## Monitoring

### `orka events`

Show cluster events.

```bash
orka events [OPTIONS]
```

| Option | Description | Default |
|--------|-------------|---------|
| `--namespace, -n` | Filter by namespace | all |
| `--limit` | Number of events to show | `50` |

**Examples:**
```bash
orka events                 # Recent events
orka events --limit 100     # More events
orka events -n production   # Events in production
```

### `orka dashboard`

Open the web dashboard in your default browser.

```bash
orka dashboard
```

Opens `http://localhost:8420` (or custom port).

---

## System

### `orka cleanup`

Remove all Orka-managed containers and reset state.

```bash
orka cleanup
```

⚠️ **Destructive** — removes all containers, clears the database.

### `orka prune`

Clean up stopped containers and unused resources.

```bash
orka prune
```

Removes only stopped/failed containers and expired job data.

---

## Output Formats

Many commands support `--output` / `-o`:

| Format | Description |
|--------|-------------|
| `table` | Formatted table (default) |
| `json` | JSON output (for scripting) |
| `yaml` | YAML output |
| `wide` | Table with additional columns |

**Example:**
```bash
# Pipe to jq for processing
orka apps -o json | jq '.[].name'

# Get app count
orka apps -o json | jq length
```

## Exit Codes

| Code | Meaning |
|------|---------|
| `0` | Success |
| `1` | General error |
| `2` | Connection error (daemon not running) |

## Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `ORKA_HOST` | API server host | `localhost` |
| `ORKA_PORT` | API server port | `8420` |
| `ORKA_HOME` | Data directory | `~/.orka` |
