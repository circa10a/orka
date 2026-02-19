"""
Orka Container Runtime — Docker backend.

This module interfaces with the Docker daemon to manage container lifecycle.
It abstracts Docker operations into a clean interface that the orchestration
engine uses to create, start, stop, and monitor containers.

Designed to be swappable — a Podman or containerd backend could be added
by implementing the same interface.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import docker
from docker.errors import APIError, ImageNotFound, NotFound
from docker.models.containers import Container

from orka.models import App, Instance, InstanceStatus, Port

logger = logging.getLogger("orka.runtime")

# Container labels used by Orka to track ownership
LABEL_MANAGED_BY = "orka.managed-by"
LABEL_APP_NAME = "orka.app-name"
LABEL_NAMESPACE = "orka.namespace"
LABEL_INSTANCE_NAME = "orka.instance-name"
LABEL_INSTANCE_ID = "orka.instance-id"

ORKA_NETWORK = "orka-network"


class ContainerRuntime:
    """
    Docker container runtime for Orka.
    
    Manages the full container lifecycle: pull images, create containers,
    start/stop/remove, inspect, collect logs and stats.
    
    Usage:
        runtime = ContainerRuntime()
        runtime.ensure_ready()
        container_id = runtime.create_container(app, instance)
        runtime.start_container(container_id)
        logs = runtime.get_logs(container_id)
        runtime.stop_container(container_id)
        runtime.remove_container(container_id)
    """

    def __init__(self):
        self._client: docker.DockerClient | None = None

    @property
    def client(self) -> docker.DockerClient:
        if self._client is None:
            try:
                self._client = docker.from_env()
            except Exception as e:
                raise RuntimeError(
                    "Cannot connect to Docker. Is Docker running?\n"
                    "Install Docker: https://docs.docker.com/get-docker/\n"
                    f"Error: {e}"
                ) from e
        return self._client

    def ensure_ready(self) -> dict:
        """Verify Docker is running and return version info."""
        try:
            info = self.client.info()
            version = self.client.version()
            self._ensure_network()
            logger.info(f"Docker runtime ready: {version.get('Version', 'unknown')}")
            return {
                "docker_version": version.get("Version", "unknown"),
                "api_version": version.get("ApiVersion", "unknown"),
                "os": info.get("OperatingSystem", "unknown"),
                "containers": info.get("Containers", 0),
                "images": info.get("Images", 0),
            }
        except Exception as e:
            raise RuntimeError(f"Docker is not ready: {e}") from e

    def _ensure_network(self):
        """Ensure the Orka Docker network exists."""
        try:
            self.client.networks.get(ORKA_NETWORK)
        except NotFound:
            logger.info(f"Creating Orka network: {ORKA_NETWORK}")
            self.client.networks.create(
                ORKA_NETWORK,
                driver="bridge",
                labels={LABEL_MANAGED_BY: "orka"},
            )

    # -------------------------------------------------------------------
    # Image operations
    # -------------------------------------------------------------------

    def pull_image(self, image: str) -> bool:
        """Pull a container image. Returns True if successful."""
        try:
            logger.info(f"Pulling image: {image}")
            self.client.images.pull(image)
            logger.info(f"Image pulled: {image}")
            return True
        except (APIError, ImageNotFound) as e:
            logger.error(f"Failed to pull image {image}: {e}")
            return False

    def image_exists(self, image: str) -> bool:
        """Check if an image exists locally."""
        try:
            self.client.images.get(image)
            return True
        except ImageNotFound:
            return False

    def list_images(self) -> list[dict]:
        """List locally available images."""
        images = self.client.images.list()
        return [
            {
                "id": img.short_id,
                "tags": img.tags,
                "size_mb": round((img.attrs.get("Size", 0) or 0) / 1024 / 1024, 1),
                "created": img.attrs.get("Created", ""),
            }
            for img in images
        ]

    # -------------------------------------------------------------------
    # Container lifecycle
    # -------------------------------------------------------------------

    def create_container(self, app: App, instance: Instance) -> str:
        """
        Create a new container for an app instance.
        Returns the Docker container ID.
        """
        # Build port bindings
        port_bindings = {}
        exposed_ports = {}
        for port in app.ports:
            container_port = f"{port.container_port}/{port.protocol}"
            exposed_ports[container_port] = {}
            if port.host_port:
                port_bindings[container_port] = port.host_port
            elif port.expose:
                port_bindings[container_port] = None  # Docker assigns a random port

        # Build environment variables
        env = dict(app.env)
        env["ORKA_APP_NAME"] = app.name
        env["ORKA_NAMESPACE"] = app.namespace
        env["ORKA_INSTANCE_NAME"] = instance.name
        env["ORKA_INSTANCE_ID"] = instance.id

        # Build labels
        labels = {
            LABEL_MANAGED_BY: "orka",
            LABEL_APP_NAME: app.name,
            LABEL_NAMESPACE: app.namespace,
            LABEL_INSTANCE_NAME: instance.name,
            LABEL_INSTANCE_ID: instance.id,
        }
        labels.update({f"orka.label.{k}": v for k, v in app.labels.items()})

        # Resource limits
        mem_limit = f"{app.resources.memory_mb}m" if app.resources.memory_mb > 0 else None
        nano_cpus = int(app.resources.cpu_cores * 1e9) if app.resources.cpu_cores > 0 else None

        # Volume mounts
        volumes = {}
        for vol in app.volumes:
            volumes[vol.name] = {"bind": vol.mount_path, "mode": "ro" if vol.read_only else "rw"}

        try:
            # Ensure network exists before every container creation
            self._ensure_network()

            container = self.client.containers.create(
                image=app.image,
                name=instance.name,
                command=app.command,
                environment=env,
                labels=labels,
                ports=port_bindings or None,
                mem_limit=mem_limit,
                nano_cpus=nano_cpus,
                network=ORKA_NETWORK,
                restart_policy={"Name": app.restart_policy.value} if app.restart_policy.value != "never" else None,
                detach=True,
                volumes=volumes or None,
            )
            logger.info(f"Container created: {container.short_id} for {instance.name}")
            return container.id
        except APIError as e:
            # If a fixed host_port caused a port conflict, retry with dynamic ports
            if "port is already allocated" in str(e) or "address already in use" in str(e):
                logger.warning(f"Port conflict for {instance.name}, retrying with dynamic ports")
                dynamic_bindings = {
                    cp: None for cp in port_bindings
                }
                try:
                    container = self.client.containers.create(
                        image=app.image,
                        name=instance.name,
                        command=app.command,
                        environment=env,
                        labels=labels,
                        ports=dynamic_bindings or None,
                        mem_limit=mem_limit,
                        nano_cpus=nano_cpus,
                        network=ORKA_NETWORK,
                        restart_policy={"Name": app.restart_policy.value} if app.restart_policy.value != "never" else None,
                        detach=True,
                        volumes=volumes or None,
                    )
                    logger.info(f"Container created (dynamic ports): {container.short_id} for {instance.name}")
                    return container.id
                except APIError as e2:
                    logger.error(f"Failed to create container for {instance.name} (retry): {e2}")
                    raise RuntimeError(f"Failed to create container: {e2}") from e2
            logger.error(f"Failed to create container for {instance.name}: {e}")
            raise RuntimeError(f"Failed to create container: {e}") from e

    def start_container(self, container_id: str) -> bool:
        """Start a stopped container."""
        try:
            container = self.client.containers.get(container_id)
            container.start()
            logger.info(f"Container started: {container.short_id}")
            return True
        except (NotFound, APIError) as e:
            logger.error(f"Failed to start container {container_id}: {e}")
            return False

    def stop_container(self, container_id: str, timeout: int = 30) -> bool:
        """Stop a running container gracefully."""
        try:
            container = self.client.containers.get(container_id)
            container.stop(timeout=timeout)
            logger.info(f"Container stopped: {container.short_id}")
            return True
        except NotFound:
            logger.warning(f"Container not found: {container_id}")
            return True  # Already gone
        except APIError as e:
            logger.error(f"Failed to stop container {container_id}: {e}")
            return False

    def remove_container(self, container_id: str, force: bool = True) -> bool:
        """Remove a container."""
        try:
            container = self.client.containers.get(container_id)
            container.remove(force=force)
            logger.info(f"Container removed: {container.short_id}")
            return True
        except NotFound:
            return True  # Already gone
        except APIError as e:
            logger.error(f"Failed to remove container {container_id}: {e}")
            return False

    def restart_container(self, container_id: str, timeout: int = 30) -> bool:
        """Restart a container."""
        try:
            container = self.client.containers.get(container_id)
            container.restart(timeout=timeout)
            logger.info(f"Container restarted: {container.short_id}")
            return True
        except (NotFound, APIError) as e:
            logger.error(f"Failed to restart container {container_id}: {e}")
            return False

    # -------------------------------------------------------------------
    # Container inspection
    # -------------------------------------------------------------------

    def inspect_container(self, container_id: str) -> dict | None:
        """Get detailed container information."""
        try:
            container = self.client.containers.get(container_id)
            attrs = container.attrs
            state = attrs.get("State", {})
            network = attrs.get("NetworkSettings", {})
            
            # Get IP from Orka network
            networks = network.get("Networks", {})
            ip = None
            if ORKA_NETWORK in networks:
                ip = networks[ORKA_NETWORK].get("IPAddress")
            elif networks:
                ip = next(iter(networks.values()), {}).get("IPAddress")

            # Get port mappings
            port_bindings = network.get("Ports", {})
            ports = []
            for container_port, host_ports in port_bindings.items():
                if host_ports:
                    for hp in host_ports:
                        ports.append({
                            "container_port": container_port,
                            "host_port": hp.get("HostPort"),
                            "host_ip": hp.get("HostIp", "0.0.0.0"),
                        })

            return {
                "id": container.id,
                "short_id": container.short_id,
                "name": container.name,
                "status": container.status,
                "state": {
                    "running": state.get("Running", False),
                    "paused": state.get("Paused", False),
                    "restarting": state.get("Restarting", False),
                    "pid": state.get("Pid", 0),
                    "exit_code": state.get("ExitCode", 0),
                    "started_at": state.get("StartedAt", ""),
                    "finished_at": state.get("FinishedAt", ""),
                    "health": state.get("Health", {}).get("Status", "none"),
                },
                "image": attrs.get("Config", {}).get("Image", ""),
                "ip_address": ip,
                "ports": ports,
                "labels": attrs.get("Config", {}).get("Labels", {}),
                "created": attrs.get("Created", ""),
            }
        except NotFound:
            return None
        except APIError as e:
            logger.error(f"Failed to inspect container {container_id}: {e}")
            return None

    def get_container_status(self, container_id: str) -> InstanceStatus:
        """Map Docker container status to Orka InstanceStatus."""
        info = self.inspect_container(container_id)
        if info is None:
            return InstanceStatus.TERMINATED

        state = info.get("state", {})
        if state.get("running"):
            health = state.get("health", "none")
            if health == "healthy":
                return InstanceStatus.HEALTHY
            elif health == "unhealthy":
                return InstanceStatus.UNHEALTHY
            return InstanceStatus.RUNNING
        elif state.get("restarting"):
            return InstanceStatus.RESTARTING
        elif state.get("paused"):
            return InstanceStatus.RUNNING
        else:
            exit_code = state.get("exit_code", 0)
            if exit_code != 0:
                return InstanceStatus.FAILED
            return InstanceStatus.TERMINATED

    def get_container_ip(self, container_id: str) -> str | None:
        """Get the IP address of a container."""
        info = self.inspect_container(container_id)
        return info.get("ip_address") if info else None

    def get_container_ports(self, container_id: str) -> list[Port]:
        """Get the actual port mappings for a container."""
        info = self.inspect_container(container_id)
        if not info:
            return []
        ports = []
        for p in info.get("ports", []):
            cp = p["container_port"].split("/")[0]
            proto = p["container_port"].split("/")[1] if "/" in p["container_port"] else "tcp"
            ports.append(Port(
                container_port=int(cp),
                host_port=int(p["host_port"]) if p.get("host_port") else None,
                protocol=proto,
            ))
        return ports

    # -------------------------------------------------------------------
    # Logs & Stats
    # -------------------------------------------------------------------

    def get_logs(self, container_id: str, tail: int = 100, follow: bool = False,
                 since: datetime | None = None) -> str:
        """Get container logs."""
        try:
            container = self.client.containers.get(container_id)
            kwargs: dict[str, Any] = {"tail": tail, "timestamps": True}
            if since:
                kwargs["since"] = since
            logs = container.logs(**kwargs)
            if isinstance(logs, bytes):
                return logs.decode("utf-8", errors="replace")
            return str(logs)
        except (NotFound, APIError) as e:
            return f"[Error fetching logs: {e}]"

    def get_stats(self, container_id: str) -> dict | None:
        """Get container resource usage stats."""
        try:
            container = self.client.containers.get(container_id)
            stats = container.stats(stream=False)
            
            # Calculate CPU percentage
            cpu_delta = (
                stats["cpu_stats"]["cpu_usage"]["total_usage"]
                - stats["precpu_stats"]["cpu_usage"]["total_usage"]
            )
            system_delta = (
                stats["cpu_stats"]["system_cpu_usage"]
                - stats["precpu_stats"]["system_cpu_usage"]
            )
            num_cpus = stats["cpu_stats"].get("online_cpus", 1)
            cpu_percent = (cpu_delta / system_delta) * num_cpus * 100.0 if system_delta > 0 else 0.0

            # Memory
            mem_usage = stats["memory_stats"].get("usage", 0)
            mem_limit = stats["memory_stats"].get("limit", 0)
            mem_percent = (mem_usage / mem_limit) * 100.0 if mem_limit > 0 else 0.0

            # Network
            net_rx = 0
            net_tx = 0
            for iface in stats.get("networks", {}).values():
                net_rx += iface.get("rx_bytes", 0)
                net_tx += iface.get("tx_bytes", 0)

            return {
                "cpu_percent": round(cpu_percent, 2),
                "memory_usage_mb": round(mem_usage / 1024 / 1024, 2),
                "memory_limit_mb": round(mem_limit / 1024 / 1024, 2),
                "memory_percent": round(mem_percent, 2),
                "network_rx_mb": round(net_rx / 1024 / 1024, 2),
                "network_tx_mb": round(net_tx / 1024 / 1024, 2),
                "pids": stats.get("pids_stats", {}).get("current", 0),
            }
        except (NotFound, APIError, KeyError, ZeroDivisionError):
            return None

    # -------------------------------------------------------------------
    # Exec
    # -------------------------------------------------------------------

    def exec_in_container(self, container_id: str, command: list[str],
                          workdir: str | None = None) -> tuple[int, str]:
        """Execute a command inside a running container. Returns (exit_code, output)."""
        try:
            container = self.client.containers.get(container_id)
            exec_result = container.exec_run(
                command,
                workdir=workdir,
                demux=True,
            )
            stdout = exec_result.output[0].decode("utf-8", errors="replace") if exec_result.output[0] else ""
            stderr = exec_result.output[1].decode("utf-8", errors="replace") if exec_result.output[1] else ""
            output = stdout + stderr
            return exec_result.exit_code, output
        except (NotFound, APIError) as e:
            return 1, f"[Error: {e}]"

    # -------------------------------------------------------------------
    # Cleanup
    # -------------------------------------------------------------------

    def list_orka_containers(self) -> list[dict]:
        """List all containers managed by Orka."""
        try:
            containers = self.client.containers.list(
                all=True,
                filters={"label": f"{LABEL_MANAGED_BY}=orka"},
            )
            return [
                {
                    "id": c.id,
                    "short_id": c.short_id,
                    "name": c.name,
                    "status": c.status,
                    "app_name": c.labels.get(LABEL_APP_NAME, ""),
                    "namespace": c.labels.get(LABEL_NAMESPACE, ""),
                    "instance_name": c.labels.get(LABEL_INSTANCE_NAME, ""),
                }
                for c in containers
            ]
        except APIError as e:
            logger.error(f"Failed to list containers: {e}")
            return []

    def cleanup_all(self) -> int:
        """Remove all Orka-managed containers. Returns count of removed containers."""
        containers = self.list_orka_containers()
        count = 0
        for c in containers:
            if self.remove_container(c["id"], force=True):
                count += 1
        # Remove network
        try:
            network = self.client.networks.get(ORKA_NETWORK)
            network.remove()
        except (NotFound, APIError):
            pass
        return count

    def prune(self) -> dict:
        """Prune stopped containers and unused images."""
        try:
            containers = self.client.containers.prune(
                filters={"label": f"{LABEL_MANAGED_BY}=orka"}
            )
            return {
                "containers_removed": len(containers.get("ContainersDeleted", []) or []),
                "space_reclaimed_mb": round(
                    (containers.get("SpaceReclaimed", 0) or 0) / 1024 / 1024, 2
                ),
            }
        except APIError as e:
            logger.error(f"Prune failed: {e}")
            return {"containers_removed": 0, "space_reclaimed_mb": 0}
