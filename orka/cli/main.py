"""
Orka CLI — Beautiful command-line interface for container orchestration.

This is the primary interface for interacting with Orka. It communicates
with the Orka daemon via the REST API, or can run commands directly when
the daemon isn't needed.

Design principles:
- Familiar to kubectl users, but simpler
- Beautiful output with Rich formatting
- Both imperative and declarative workflows
- Helpful error messages and suggestions
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path

import click
import httpx
import yaml
from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.tree import Tree
from rich import box

from orka import __version__

console = Console()
error_console = Console(stderr=True)

# Default API endpoint
ORKA_API = os.environ.get("ORKA_API", "http://localhost:8420")
ORKA_HOME = Path(os.environ.get("ORKA_HOME", os.path.expanduser("~/.orka")))


def api_url(path: str) -> str:
    return f"{ORKA_API}{path}"


def api_get(path: str, **params) -> dict:
    """Make a GET request to the Orka API."""
    try:
        resp = httpx.get(api_url(path), params=params, timeout=30)
        resp.raise_for_status()
        return resp.json()
    except httpx.ConnectError:
        error_console.print("[red]✗[/red] Cannot connect to Orka daemon. Is it running?")
        error_console.print("  Start with: [cyan]orka up[/cyan]")
        sys.exit(1)
    except httpx.HTTPStatusError as e:
        error_console.print(f"[red]✗[/red] API error: {e.response.json().get('detail', str(e))}")
        sys.exit(1)


def api_post(path: str, data: dict | None = None) -> dict:
    """Make a POST request to the Orka API."""
    try:
        resp = httpx.post(api_url(path), json=data or {}, timeout=60)
        resp.raise_for_status()
        return resp.json()
    except httpx.ConnectError:
        error_console.print("[red]✗[/red] Cannot connect to Orka daemon. Is it running?")
        error_console.print("  Start with: [cyan]orka up[/cyan]")
        sys.exit(1)
    except httpx.HTTPStatusError as e:
        try:
            detail = e.response.json().get("detail", str(e))
        except Exception:
            detail = str(e)
        error_console.print(f"[red]✗[/red] API error: {detail}")
        sys.exit(1)


def api_put(path: str, data: dict | None = None) -> dict:
    """Make a PUT request to the Orka API."""
    try:
        resp = httpx.put(api_url(path), json=data or {}, timeout=30)
        resp.raise_for_status()
        return resp.json()
    except httpx.ConnectError:
        error_console.print("[red]✗[/red] Cannot connect to Orka daemon. Is it running?")
        error_console.print("  Start with: [cyan]orka up[/cyan]")
        sys.exit(1)
    except httpx.HTTPStatusError as e:
        try:
            detail = e.response.json().get("detail", str(e))
        except Exception:
            detail = str(e)
        error_console.print(f"[red]✗[/red] API error: {detail}")
        sys.exit(1)


def api_delete(path: str) -> dict:
    """Make a DELETE request to the Orka API."""
    try:
        resp = httpx.delete(api_url(path), timeout=30)
        resp.raise_for_status()
        return resp.json()
    except httpx.ConnectError:
        error_console.print("[red]✗[/red] Cannot connect to Orka daemon. Is it running?")
        error_console.print("  Start with: [cyan]orka up[/cyan]")
        sys.exit(1)
    except httpx.HTTPStatusError as e:
        try:
            detail = e.response.json().get("detail", str(e))
        except Exception:
            detail = str(e)
        error_console.print(f"[red]✗[/red] API error: {detail}")
        sys.exit(1)


# ---------------------------------------------------------------------------
# Status styling helpers
# ---------------------------------------------------------------------------

STATUS_COLORS = {
    "running": "green",
    "healthy": "green",
    "succeeded": "green",
    "deploying": "yellow",
    "pending": "yellow",
    "pulling": "yellow",
    "starting": "yellow",
    "restarting": "yellow",
    "degraded": "yellow",
    "unhealthy": "red",
    "failed": "red",
    "error": "red",
    "stopped": "dim",
    "terminated": "dim",
    "terminating": "dim",
}

STATUS_ICONS = {
    "running": "●",
    "healthy": "●",
    "succeeded": "✓",
    "deploying": "◐",
    "pending": "○",
    "pulling": "↓",
    "starting": "◑",
    "restarting": "↻",
    "degraded": "◑",
    "unhealthy": "✗",
    "failed": "✗",
    "error": "✗",
    "stopped": "○",
    "terminated": "○",
    "terminating": "◌",
}


def styled_status(status: str) -> str:
    color = STATUS_COLORS.get(status, "white")
    icon = STATUS_ICONS.get(status, "?")
    return f"[{color}]{icon} {status}[/{color}]"


def format_age(created_at: str | None) -> str:
    if not created_at:
        return "-"
    try:
        dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        delta = datetime.utcnow() - dt.replace(tzinfo=None)
        seconds = delta.total_seconds()
        if seconds < 60:
            return f"{int(seconds)}s"
        elif seconds < 3600:
            return f"{int(seconds / 60)}m"
        elif seconds < 86400:
            return f"{int(seconds / 3600)}h"
        else:
            return f"{int(seconds / 86400)}d"
    except Exception:
        return "-"


# ---------------------------------------------------------------------------
# CLI Definition
# ---------------------------------------------------------------------------

CONTEXT_SETTINGS = dict(help_option_names=["-h", "--help"])


@click.group(context_settings=CONTEXT_SETTINGS)
@click.version_option(__version__, prog_name="Orka")
def cli():
    """
    🐋 Orka — Container orchestration for humans.

    Deploy, manage, and scale containerized applications with ease.
    A functional Kubernetes alternative that's simple, powerful, and delightful.

    \b
    Quick start:
      orka up                              Start the Orka daemon
      orka deploy -f app.yaml              Deploy from manifest
      orka deploy --image nginx --name web Quick deploy
      orka apps                            List running apps
      orka dashboard                       Open web dashboard

    \b
    Documentation: https://orka.dev/docs
    API docs:      http://localhost:8420/api/docs
    """
    pass


# -----------------------------------------------------------------------
# Daemon Management
# -----------------------------------------------------------------------

@cli.command()
@click.option("--port", "-p", default=8420, help="API server port")
@click.option("--host", default="0.0.0.0", help="API server host")
@click.option("--foreground", "-f", is_flag=True, help="Run in foreground (don't daemonize)")
def up(port: int, host: str, foreground: bool):
    """Start the Orka daemon."""
    import subprocess

    # Check if already running
    try:
        resp = httpx.get(f"http://localhost:{port}/api/v1/health", timeout=2)
        if resp.status_code == 200:
            console.print("[green]●[/green] Orka is already running")
            return
    except Exception:
        pass

    console.print()
    console.print("[bold cyan]🐋 Starting Orka...[/bold cyan]")
    console.print()

    if foreground:
        # Run in foreground
        console.print(f"  API server: [cyan]http://{host}:{port}[/cyan]")
        console.print(f"  Dashboard:  [cyan]http://localhost:{port}[/cyan]")
        console.print(f"  API docs:   [cyan]http://localhost:{port}/api/docs[/cyan]")
        console.print()
        console.print("  Press [bold]Ctrl+C[/bold] to stop")
        console.print()

        import uvicorn
        from orka.api.server import create_app
        app = create_app()
        uvicorn.run(app, host=host, port=port, log_level="info")
    else:
        # Run as background process
        ORKA_HOME.mkdir(parents=True, exist_ok=True)
        log_file = ORKA_HOME / "orka.log"
        pid_file = ORKA_HOME / "orka.pid"

        cmd = [
            sys.executable, "-m", "uvicorn",
            "orka.api.server:create_app",
            "--factory",
            "--host", host,
            "--port", str(port),
            "--log-level", "info",
        ]

        with open(log_file, "a") as log:
            proc = subprocess.Popen(
                cmd,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
            pid_file.write_text(str(proc.pid))

        # Wait for it to start
        for i in range(30):
            try:
                resp = httpx.get(f"http://localhost:{port}/api/v1/health", timeout=2)
                if resp.status_code == 200:
                    break
            except Exception:
                time.sleep(0.5)
        else:
            error_console.print("[red]✗[/red] Daemon failed to start. Check logs:")
            error_console.print(f"  [dim]{log_file}[/dim]")
            sys.exit(1)

        console.print("[green]●[/green] Orka daemon started")
        console.print()
        console.print(f"  API server: [cyan]http://localhost:{port}[/cyan]")
        console.print(f"  Dashboard:  [cyan]http://localhost:{port}[/cyan]")
        console.print(f"  API docs:   [cyan]http://localhost:{port}/api/docs[/cyan]")
        console.print(f"  Logs:       [dim]{log_file}[/dim]")
        console.print(f"  PID:        [dim]{proc.pid}[/dim]")
        console.print()
        console.print("  Run [cyan]orka status[/cyan] to check health")
        console.print("  Run [cyan]orka down[/cyan] to stop")
        console.print()


@cli.command()
def down():
    """Stop the Orka daemon."""
    pid_file = ORKA_HOME / "orka.pid"
    
    if pid_file.exists():
        pid = int(pid_file.read_text().strip())
        try:
            os.kill(pid, signal.SIGTERM)
            console.print(f"[green]●[/green] Orka daemon stopped (PID {pid})")
            pid_file.unlink()
        except ProcessLookupError:
            console.print("[dim]Daemon already stopped[/dim]")
            pid_file.unlink()
        except PermissionError:
            error_console.print(f"[red]✗[/red] Permission denied stopping PID {pid}")
            sys.exit(1)
    else:
        # Try to find and kill via API
        try:
            data = api_get("/api/v1/status")
            if data.get("daemon_pid"):
                os.kill(data["daemon_pid"], signal.SIGTERM)
                console.print("[green]●[/green] Orka daemon stopped")
            else:
                console.print("[dim]No running daemon found[/dim]")
        except SystemExit:
            console.print("[dim]No running daemon found[/dim]")


@cli.command()
def status():
    """Show cluster status."""
    data = api_get("/api/v1/status")
    
    console.print()
    
    status_color = "green" if data.get("status") == "running" else "red"
    status_icon = "●" if data.get("status") == "running" else "○"
    
    panel = Panel(
        f"[{status_color}]{status_icon}[/{status_color}] Cluster is [{status_color}]{data.get('status', 'unknown')}[/{status_color}]\n\n"
        f"  Version:     [cyan]{data.get('version', '?')}[/cyan]\n"
        f"  Uptime:      {_format_uptime(data.get('uptime_seconds', 0))}\n"
        f"  Apps:        [bold]{data.get('apps', 0)}[/bold]\n"
        f"  Instances:   [bold]{data.get('running_instances', 0)}[/bold] running / {data.get('instances', 0)} total\n"
        f"  Services:    [bold]{data.get('services', 0)}[/bold]\n"
        f"  Namespaces:  [bold]{data.get('namespaces', 0)}[/bold]\n"
        f"  Secrets:     [bold]{data.get('secrets', 0)}[/bold]\n"
        f"  Configs:     [bold]{data.get('configs', 0)}[/bold]\n"
        f"  Jobs:        [bold]{data.get('jobs', 0)}[/bold]",
        title="[bold]🐋 Orka Cluster[/bold]",
        border_style="cyan",
        padding=(1, 2),
    )
    console.print(panel)
    console.print()


def _format_uptime(seconds: float) -> str:
    if seconds < 60:
        return f"{int(seconds)}s"
    elif seconds < 3600:
        return f"{int(seconds / 60)}m {int(seconds % 60)}s"
    elif seconds < 86400:
        h = int(seconds / 3600)
        m = int((seconds % 3600) / 60)
        return f"{h}h {m}m"
    else:
        d = int(seconds / 86400)
        h = int((seconds % 86400) / 3600)
        return f"{d}d {h}h"


# -----------------------------------------------------------------------
# Deploy / Apply
# -----------------------------------------------------------------------

@cli.command()
@click.option("-f", "--file", "manifest_file", type=click.Path(exists=True), help="Manifest YAML file")
@click.option("--image", help="Container image (for quick deploy)")
@click.option("--name", help="App name (for quick deploy)")
@click.option("-n", "--namespace", default="default", help="Namespace")
@click.option("--replicas", "-r", default=1, type=int, help="Number of replicas")
@click.option("--port", "-p", multiple=True, type=int, help="Ports to expose")
@click.option("--env", "-e", multiple=True, help="Environment variables (KEY=VALUE)")
def deploy(manifest_file, image, name, namespace, replicas, port, env):
    """Deploy an application.

    \b
    Declarative (from manifest):
      orka deploy -f app.yaml
    
    \b
    Imperative (quick deploy):
      orka deploy --image nginx:latest --name web --replicas 3 -p 80
    """
    if manifest_file:
        # Declarative deploy from manifest
        manifest_content = Path(manifest_file).read_text()
        data = api_post("/api/v1/apply", {"manifest": manifest_content})
        
        console.print()
        results = data.get("results", [])
        for r in results:
            status = r.get("status", "unknown")
            icon = "[green]✓[/green]" if status == "ok" else "[red]✗[/red]"
            console.print(f"  {icon} {r.get('kind', '?')}/{r.get('name', '?')} {r.get('action', '')}: {r.get('message', '')}")
        
        errors = data.get("errors", 0)
        if errors:
            console.print(f"\n  [red]{errors} error(s)[/red]")
        else:
            console.print(f"\n  [green]All resources applied successfully[/green]")
        console.print()

    elif image:
        # Quick deploy
        if not name:
            # Derive name from image
            name = image.split("/")[-1].split(":")[0]
        
        env_dict = {}
        for e_val in env:
            if "=" in e_val:
                k, v = e_val.split("=", 1)
                env_dict[k] = v

        data = api_post("/api/v1/apps", {
            "name": name,
            "image": image,
            "namespace": namespace,
            "replicas": replicas,
            "ports": list(port),
            "env": env_dict,
        })

        console.print()
        console.print(f"  [green]✓[/green] App [bold]{name}[/bold] deployed")
        console.print(f"    Image:    [cyan]{image}[/cyan]")
        console.print(f"    Replicas: [cyan]{replicas}[/cyan]")
        if port:
            console.print(f"    Ports:    [cyan]{', '.join(str(p) for p in port)}[/cyan]")
        console.print(f"    Namespace: [cyan]{namespace}[/cyan]")
        console.print()
        console.print(f"  Run [cyan]orka apps[/cyan] to see status")
        console.print()
    else:
        error_console.print("[red]✗[/red] Provide either --file or --image")
        error_console.print("  [dim]orka deploy -f app.yaml[/dim]")
        error_console.print("  [dim]orka deploy --image nginx --name web[/dim]")
        sys.exit(1)


@cli.command()
@click.argument("file", type=click.Path(exists=True))
def apply(file):
    """Apply a YAML manifest (create or update resources).

    \b
    Example:
      orka apply app.yaml
      orka apply microservices.yaml
    """
    manifest_content = Path(file).read_text()
    data = api_post("/api/v1/apply", {"manifest": manifest_content})
    
    console.print()
    for r in data.get("results", []):
        status = r.get("status", "unknown")
        icon = "[green]✓[/green]" if status == "ok" else "[red]✗[/red]"
        console.print(f"  {icon} {r.get('kind', '?')}/{r.get('name', '?')} {r.get('action', '')}")
    console.print()


# -----------------------------------------------------------------------
# Apps
# -----------------------------------------------------------------------

@cli.command()
@click.option("-n", "--namespace", default=None, help="Filter by namespace")
@click.option("-A", "--all-namespaces", is_flag=True, help="Show all namespaces")
@click.option("-o", "--output", type=click.Choice(["table", "json", "yaml", "wide"]), default="table")
def apps(namespace, all_namespaces, output):
    """List all applications."""
    params = {}
    if namespace and not all_namespaces:
        params["namespace"] = namespace

    data = api_get("/api/v1/apps", **params)
    items = data.get("items", [])

    if output == "json":
        console.print_json(json.dumps(items, default=str))
        return
    elif output == "yaml":
        console.print(yaml.dump(items, default_flow_style=False))
        return

    if not items:
        console.print("\n  [dim]No apps found[/dim]\n")
        console.print("  Deploy one: [cyan]orka deploy --image nginx --name web[/cyan]\n")
        return

    table = Table(box=box.ROUNDED, border_style="dim", padding=(0, 1))
    table.add_column("NAME", style="bold")
    table.add_column("NAMESPACE", style="dim")
    table.add_column("IMAGE")
    table.add_column("STATUS")
    table.add_column("READY", justify="center")
    table.add_column("REPLICAS", justify="center")
    table.add_column("AGE", justify="right")
    
    if output == "wide":
        table.add_column("PORTS")
        table.add_column("STRATEGY")

    for app in items:
        row = [
            app.get("name", ""),
            app.get("namespace", "default"),
            app.get("image", "")[:40],
            styled_status(app.get("status", "unknown")),
            str(app.get("ready_replicas", 0)),
            str(app.get("replicas", 0)),
            format_age(app.get("created_at")),
        ]
        if output == "wide":
            ports = ", ".join(
                str(p.get("container_port", "")) for p in app.get("ports", [])
            )
            row.append(ports or "-")
            row.append(app.get("strategy", "rolling"))
        table.add_row(*row)

    console.print()
    console.print(table)
    console.print()


@cli.command("app:info")
@click.argument("name")
@click.option("-n", "--namespace", default="default")
def app_info(name, namespace):
    """Show detailed information about an app."""
    data = api_get(f"/api/v1/apps/{namespace}/{name}")
    app = data.get("app", {})
    instances = data.get("instances", [])

    console.print()
    
    # App panel
    text = (
        f"  Name:       [bold]{app.get('name')}[/bold]\n"
        f"  Namespace:  {app.get('namespace')}\n"
        f"  Image:      [cyan]{app.get('image')}[/cyan]\n"
        f"  Status:     {styled_status(app.get('status', 'unknown'))}\n"
        f"  Replicas:   {app.get('ready_replicas', 0)}/{app.get('replicas', 0)} ready\n"
        f"  Strategy:   {app.get('strategy', 'rolling')}\n"
        f"  Revision:   {app.get('revision', 1)}\n"
        f"  Created:    {app.get('created_at', '-')}\n"
        f"  Updated:    {app.get('updated_at', '-')}"
    )
    
    if app.get("ports"):
        ports = ", ".join(f"{p.get('container_port')}" for p in app["ports"])
        text += f"\n  Ports:      [cyan]{ports}[/cyan]"
    
    if app.get("env"):
        env_str = ", ".join(f"{k}={v}" for k, v in list(app["env"].items())[:5])
        text += f"\n  Env:        {env_str}"
    
    if app.get("labels"):
        labels_str = ", ".join(f"{k}={v}" for k, v in app["labels"].items())
        text += f"\n  Labels:     {labels_str}"

    console.print(Panel(text, title=f"[bold]App: {app.get('name')}[/bold]", border_style="cyan"))

    # Instances table
    if instances:
        console.print()
        table = Table(title="Instances", box=box.ROUNDED, border_style="dim", padding=(0, 1))
        table.add_column("NAME", style="bold")
        table.add_column("STATUS")
        table.add_column("IP")
        table.add_column("RESTARTS", justify="center")
        table.add_column("CPU %", justify="right")
        table.add_column("MEM (MB)", justify="right")
        table.add_column("AGE", justify="right")

        for inst in instances:
            table.add_row(
                inst.get("name", ""),
                styled_status(inst.get("status", "unknown")),
                inst.get("ip_address") or "-",
                str(inst.get("restart_count", 0)),
                f"{inst.get('cpu_usage', 0):.1f}",
                f"{inst.get('memory_usage_mb', 0):.1f}",
                format_age(inst.get("created_at")),
            )
        console.print(table)

    console.print()


@cli.command()
@click.argument("name")
@click.argument("replicas", type=int)
@click.option("-n", "--namespace", default="default")
def scale(name, replicas, namespace):
    """Scale an app to N replicas.

    \b
    Example:
      orka scale web 5
      orka scale api 0 -n production
    """
    data = api_put(f"/api/v1/apps/{namespace}/{name}/scale", {"replicas": replicas})
    console.print(f"\n  [green]✓[/green] {namespace}/{name} scaled to [bold]{replicas}[/bold] replicas\n")


@cli.command()
@click.argument("name")
@click.option("-n", "--namespace", default="default")
def restart(name, namespace):
    """Restart all instances of an app."""
    api_post(f"/api/v1/apps/{namespace}/{name}/restart")
    console.print(f"\n  [green]✓[/green] {namespace}/{name} restarting\n")


@cli.command()
@click.argument("name")
@click.option("-n", "--namespace", default="default")
@click.option("--tail", "-t", default=100, help="Number of lines")
@click.option("--instance", "-i", default=None, help="Specific instance name")
def logs(name, namespace, tail, instance):
    """View application logs.

    \b
    Example:
      orka logs web
      orka logs web -t 50
      orka logs web -i web-abc12
    """
    params = {"tail": tail}
    if instance:
        params["instance"] = instance
    
    data = api_get(f"/api/v1/apps/{namespace}/{name}/logs", **params)
    log_data = data.get("logs", {})
    
    if not log_data:
        console.print(f"\n  [dim]No logs found for {namespace}/{name}[/dim]\n")
        return

    for inst_name, log_text in log_data.items():
        console.print(f"\n[bold cyan]═══ {inst_name} ═══[/bold cyan]")
        if log_text:
            console.print(log_text.rstrip())
        else:
            console.print("[dim]  (no output)[/dim]")
    console.print()


@cli.command("exec")
@click.argument("name")
@click.argument("command", nargs=-1, required=True)
@click.option("-n", "--namespace", default="default")
@click.option("--instance", "-i", default=None, help="Specific instance name")
def exec_cmd(name, command, namespace, instance):
    """Execute a command in an app container.

    \b
    Example:
      orka exec web -- sh
      orka exec web -- ls -la /app
      orka exec web -i web-abc12 -- cat /etc/hostname
    """
    data = api_post(f"/api/v1/apps/{namespace}/{name}/exec", {
        "command": list(command),
        "instance": instance,
    })
    
    output = data.get("output", "")
    exit_code = data.get("exit_code", 0)
    
    if output:
        console.print(output.rstrip())
    
    if exit_code != 0:
        sys.exit(exit_code)


# -----------------------------------------------------------------------
# Generic resource commands
# -----------------------------------------------------------------------

@cli.command()
@click.argument("resource", type=click.Choice([
    "apps", "instances", "services", "namespaces",
    "secrets", "configs", "volumes", "jobs", "events",
]))
@click.argument("name", required=False)
@click.option("-n", "--namespace", default=None)
@click.option("-o", "--output", type=click.Choice(["table", "json", "yaml"]), default="table")
def get(resource, name, namespace, output):
    """Get resources.

    \b
    Example:
      orka get apps
      orka get instances -n production
      orka get services
      orka get events
    """
    path_map = {
        "apps": "/api/v1/apps",
        "instances": "/api/v1/instances",
        "services": "/api/v1/services",
        "namespaces": "/api/v1/namespaces",
        "secrets": "/api/v1/secrets",
        "configs": "/api/v1/configs",
        "volumes": "/api/v1/volumes",
        "jobs": "/api/v1/jobs",
        "events": "/api/v1/events",
    }

    path = path_map[resource]
    params = {}
    if namespace:
        params["namespace"] = namespace

    data = api_get(path, **params)
    items = data.get("items", [])

    if output == "json":
        console.print_json(json.dumps(items, default=str))
        return
    elif output == "yaml":
        console.print(yaml.dump(items, default_flow_style=False))
        return

    if not items:
        console.print(f"\n  [dim]No {resource} found[/dim]\n")
        return

    # Display as table
    _print_resource_table(resource, items)


def _print_resource_table(resource: str, items: list):
    """Print a resource list as a formatted table."""
    console.print()
    
    if resource == "instances":
        table = Table(box=box.ROUNDED, border_style="dim", padding=(0, 1))
        table.add_column("NAME", style="bold")
        table.add_column("APP")
        table.add_column("NAMESPACE", style="dim")
        table.add_column("STATUS")
        table.add_column("IP")
        table.add_column("RESTARTS", justify="center")
        table.add_column("AGE", justify="right")
        for i in items:
            table.add_row(
                i.get("name", ""), i.get("app_name", ""),
                i.get("namespace", ""), styled_status(i.get("status", "")),
                i.get("ip_address") or "-", str(i.get("restart_count", 0)),
                format_age(i.get("created_at")),
            )
    elif resource == "services":
        table = Table(box=box.ROUNDED, border_style="dim", padding=(0, 1))
        table.add_column("NAME", style="bold")
        table.add_column("NAMESPACE", style="dim")
        table.add_column("APP")
        table.add_column("PORT")
        table.add_column("TARGET")
        table.add_column("TYPE")
        table.add_column("AGE", justify="right")
        for s in items:
            table.add_row(
                s.get("name", ""), s.get("namespace", ""),
                s.get("app_name", ""), str(s.get("port", "")),
                str(s.get("target_port", "")), s.get("service_type", ""),
                format_age(s.get("created_at")),
            )
    elif resource == "namespaces":
        table = Table(box=box.ROUNDED, border_style="dim", padding=(0, 1))
        table.add_column("NAME", style="bold")
        table.add_column("LABELS")
        table.add_column("AGE", justify="right")
        for n in items:
            labels = ", ".join(f"{k}={v}" for k, v in n.get("labels", {}).items()) or "-"
            table.add_row(n.get("name", ""), labels, format_age(n.get("created_at")))
    elif resource == "secrets":
        table = Table(box=box.ROUNDED, border_style="dim", padding=(0, 1))
        table.add_column("NAME", style="bold")
        table.add_column("NAMESPACE", style="dim")
        table.add_column("KEYS")
        table.add_column("AGE", justify="right")
        for s in items:
            keys = ", ".join(s.get("data", {}).keys()) or "-"
            table.add_row(s.get("name", ""), s.get("namespace", ""), keys,
                         format_age(s.get("created_at")))
    elif resource == "configs":
        table = Table(box=box.ROUNDED, border_style="dim", padding=(0, 1))
        table.add_column("NAME", style="bold")
        table.add_column("NAMESPACE", style="dim")
        table.add_column("KEYS")
        table.add_column("AGE", justify="right")
        for c in items:
            keys = ", ".join(c.get("data", {}).keys()) or "-"
            table.add_row(c.get("name", ""), c.get("namespace", ""), keys,
                         format_age(c.get("created_at")))
    elif resource == "volumes":
        table = Table(box=box.ROUNDED, border_style="dim", padding=(0, 1))
        table.add_column("NAME", style="bold")
        table.add_column("NAMESPACE", style="dim")
        table.add_column("SIZE")
        table.add_column("DRIVER")
        table.add_column("AGE", justify="right")
        for v in items:
            size = f"{v.get('size_mb', 0)}MB"
            table.add_row(v.get("name", ""), v.get("namespace", ""),
                         size, v.get("driver", "local"),
                         format_age(v.get("created_at")))
    elif resource == "jobs":
        table = Table(box=box.ROUNDED, border_style="dim", padding=(0, 1))
        table.add_column("NAME", style="bold")
        table.add_column("NAMESPACE", style="dim")
        table.add_column("IMAGE")
        table.add_column("STATUS")
        table.add_column("SCHEDULE")
        table.add_column("RUNS", justify="center")
        table.add_column("AGE", justify="right")
        for j in items:
            table.add_row(
                j.get("name", ""), j.get("namespace", ""),
                j.get("image", "")[:30], styled_status(j.get("status", "")),
                j.get("schedule") or "-", str(j.get("run_count", 0)),
                format_age(j.get("created_at")),
            )
    elif resource == "events":
        table = Table(box=box.ROUNDED, border_style="dim", padding=(0, 1))
        table.add_column("TIME", style="dim")
        table.add_column("SEVERITY")
        table.add_column("RESOURCE")
        table.add_column("NAME")
        table.add_column("MESSAGE")
        for e in items:
            sev = e.get("severity", "info")
            sev_color = {"info": "blue", "warning": "yellow", "error": "red"}.get(sev, "white")
            table.add_row(
                format_age(e.get("timestamp")),
                f"[{sev_color}]{sev}[/{sev_color}]",
                e.get("resource_type", ""),
                e.get("resource_name", ""),
                e.get("message", "")[:60],
            )
    else:
        # Generic table
        table = Table(box=box.ROUNDED, border_style="dim", padding=(0, 1))
        if items:
            for key in items[0]:
                table.add_column(key.upper())
            for item in items:
                table.add_row(*[str(v)[:40] for v in item.values()])

    console.print(table)
    console.print()


@cli.command()
@click.argument("resource", type=click.Choice([
    "app", "service", "secret", "config", "volume", "job", "namespace",
]))
@click.argument("name")
@click.option("-n", "--namespace", default="default")
@click.option("--force", is_flag=True, help="Skip confirmation")
def delete(resource, name, namespace, force):
    """Delete a resource.

    \b
    Example:
      orka delete app web
      orka delete service web-svc -n production
      orka delete namespace staging
    """
    if not force:
        click.confirm(f"Delete {resource} {namespace}/{name}?", abort=True)

    path_map = {
        "app": f"/api/v1/apps/{namespace}/{name}",
        "service": f"/api/v1/services/{namespace}/{name}",
        "secret": f"/api/v1/secrets/{namespace}/{name}",
        "config": f"/api/v1/configs/{namespace}/{name}",
        "volume": f"/api/v1/volumes/{namespace}/{name}",
        "job": f"/api/v1/jobs/{namespace}/{name}",
        "namespace": f"/api/v1/namespaces/{name}",
    }

    api_delete(path_map[resource])
    console.print(f"\n  [green]✓[/green] {resource}/{name} deleted\n")


# -----------------------------------------------------------------------
# Dashboard
# -----------------------------------------------------------------------

@cli.command()
@click.option("--port", "-p", default=8420, help="Dashboard port")
def dashboard(port):
    """Open the Orka web dashboard in your browser."""
    url = f"http://localhost:{port}"
    
    # Check if daemon is running
    try:
        httpx.get(f"{url}/api/v1/health", timeout=2)
    except Exception:
        error_console.print("[red]✗[/red] Orka daemon is not running")
        error_console.print("  Start with: [cyan]orka up[/cyan]")
        sys.exit(1)
    
    console.print(f"\n  Opening dashboard: [cyan]{url}[/cyan]\n")
    webbrowser.open(url)


# -----------------------------------------------------------------------
# Namespace shortcuts
# -----------------------------------------------------------------------

@cli.command("ns")
@click.argument("name", required=False)
@click.option("--create", "-c", is_flag=True, help="Create namespace")
@click.option("--delete", "-d", "do_delete", is_flag=True, help="Delete namespace")
def namespace_cmd(name, create, do_delete):
    """Manage namespaces.

    \b
    Example:
      orka ns                    List namespaces
      orka ns -c production      Create namespace
      orka ns -d staging         Delete namespace
    """
    if create and name:
        api_post(f"/api/v1/namespaces/{name}")
        console.print(f"\n  [green]✓[/green] Namespace [bold]{name}[/bold] created\n")
    elif do_delete and name:
        api_delete(f"/api/v1/namespaces/{name}")
        console.print(f"\n  [green]✓[/green] Namespace [bold]{name}[/bold] deleted\n")
    else:
        data = api_get("/api/v1/namespaces")
        _print_resource_table("namespaces", data.get("items", []))


# -----------------------------------------------------------------------
# Events
# -----------------------------------------------------------------------

@cli.command()
@click.option("-n", "--namespace", default=None)
@click.option("--limit", "-l", default=50, help="Number of events")
def events(namespace, limit):
    """Show cluster events."""
    params = {"limit": limit}
    if namespace:
        params["namespace"] = namespace
    data = api_get("/api/v1/events", **params)
    _print_resource_table("events", data.get("items", []))


# -----------------------------------------------------------------------
# System commands
# -----------------------------------------------------------------------

@cli.command()
@click.option("--force", is_flag=True, help="Skip confirmation")
def cleanup(force):
    """Remove all Orka-managed containers and clean up."""
    if not force:
        click.confirm("Remove ALL Orka containers?", abort=True)
    data = api_post("/api/v1/system/cleanup")
    console.print(f"\n  [green]✓[/green] Removed {data.get('containers_removed', 0)} containers\n")


@cli.command()
def prune():
    """Clean up stopped containers and unused resources."""
    data = api_post("/api/v1/system/prune")
    console.print(
        f"\n  [green]✓[/green] Pruned {data.get('containers_removed', 0)} containers, "
        f"reclaimed {data.get('space_reclaimed_mb', 0)}MB\n"
    )


# -----------------------------------------------------------------------
# Init
# -----------------------------------------------------------------------

@cli.command()
def init():
    """Initialize Orka in the current directory.
    
    Creates an example orka.yaml manifest to get you started.
    """
    if Path("orka.yaml").exists():
        error_console.print("[yellow]![/yellow] orka.yaml already exists")
        return

    template = """\
# Orka Application Manifest
# Deploy with: orka deploy -f orka.yaml

kind: App
name: my-app
namespace: default
spec:
  image: nginx:latest
  replicas: 2
  ports:
    - container_port: 80
      expose: true
  env:
    NODE_ENV: production
  health:
    http_path: /
    http_port: 80
    interval_seconds: 30
  resources:
    cpu: 0.5
    memory: 256M
"""
    Path("orka.yaml").write_text(template)
    console.print("\n  [green]✓[/green] Created [bold]orka.yaml[/bold]")
    console.print("  Edit it, then run: [cyan]orka deploy -f orka.yaml[/cyan]\n")


if __name__ == "__main__":
    cli()
