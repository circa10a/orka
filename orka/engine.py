"""
Orka Orchestration Engine — The brain of the system.

This is the central coordinator that manages the desired state of all
resources. It handles:

- App deployment (create/update/scale/delete)
- Instance lifecycle management
- Manifest parsing and application
- Coordination between store, runtime, and controller

Think of this as kube-apiserver + kube-controller-manager combined
into a single, coherent engine.
"""

from __future__ import annotations

import logging
import random
import string
import time
from datetime import datetime
from typing import Any

import yaml

from orka.models import (
    App,
    AppStatus,
    AutoScaleConfig,
    Config,
    DeployStrategy,
    HealthCheck,
    Instance,
    InstanceStatus,
    Job,
    JobStatus,
    Manifest,
    Namespace,
    Port,
    Resources,
    RestartPolicy,
    RollingUpdateConfig,
    Secret,
    Service,
    ServiceType,
    Volume,
    VolumeMount,
)
from orka.runtime import ContainerRuntime
from orka.store import Store

logger = logging.getLogger("orka.engine")


def _short_id(length: int = 5) -> str:
    """Generate a short random ID for instance names."""
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=length))


class Engine:
    """
    The Orka orchestration engine.
    
    This is the primary interface for all orchestration operations. The API
    server and CLI both delegate to this engine.
    
    Usage:
        engine = Engine()
        engine.start()
        engine.deploy_app(app)
        engine.scale_app("my-app", "default", 3)
        engine.stop()
    """

    def __init__(self, store: Store | None = None, runtime: ContainerRuntime | None = None):
        self.store = store or Store()
        self.runtime = runtime or ContainerRuntime()
        self._started_at: datetime | None = None

    def start(self):
        """Initialize the engine — set up store and verify runtime."""
        logger.info("Starting Orka engine...")
        self.store.init()
        try:
            info = self.runtime.ensure_ready()
            logger.info(f"Docker runtime: {info}")
        except RuntimeError as e:
            logger.warning(f"Docker not available: {e}. Running in dry-run mode.")
        self._started_at = datetime.utcnow()
        self.store.save_daemon_state(pid=0, started_at=self._started_at)
        logger.info("Orka engine started.")

    def stop(self):
        """Graceful shutdown."""
        logger.info("Stopping Orka engine...")
        self.store.clear_daemon_state()
        logger.info("Orka engine stopped.")

    @property
    def uptime(self) -> float:
        if self._started_at:
            return (datetime.utcnow() - self._started_at).total_seconds()
        return 0.0

    # -------------------------------------------------------------------
    # Manifest handling
    # -------------------------------------------------------------------

    def apply_manifest(self, manifest_yaml: str) -> list[dict[str, Any]]:
        """
        Apply one or more YAML manifests (multi-document supported).
        Returns a list of results for each resource applied.
        """
        results = []
        docs = list(yaml.safe_load_all(manifest_yaml))
        
        for doc in docs:
            if doc is None:
                continue
            try:
                result = self._apply_single(doc)
                results.append(result)
            except Exception as e:
                results.append({
                    "kind": doc.get("kind", "Unknown"),
                    "name": doc.get("name", "unknown"),
                    "status": "error",
                    "message": str(e),
                })
        return results

    def _apply_single(self, doc: dict) -> dict[str, Any]:
        """Apply a single manifest document."""
        kind = doc.get("kind", "").lower()
        name = doc.get("name", "")
        namespace = doc.get("namespace", "default")
        spec = doc.get("spec", {})
        labels = doc.get("labels", {})
        annotations = doc.get("annotations", {})

        if not kind:
            raise ValueError("Manifest must have a 'kind' field")
        if not name:
            raise ValueError("Manifest must have a 'name' field")

        handler = {
            "app": self._apply_app,
            "service": self._apply_service,
            "secret": self._apply_secret,
            "config": self._apply_config,
            "volume": self._apply_volume,
            "job": self._apply_job,
            "namespace": self._apply_namespace,
        }.get(kind)

        if not handler:
            raise ValueError(f"Unknown resource kind: {kind}")

        return handler(name, namespace, spec, labels, annotations)

    def _apply_app(self, name: str, namespace: str, spec: dict,
                   labels: dict, annotations: dict) -> dict:
        """Create or update an App from a manifest spec."""
        # Ensure namespace exists
        self._ensure_namespace(namespace)

        existing = self.store.get_app(name, namespace)

        # Parse ports
        ports = []
        for p in spec.get("ports", []):
            if isinstance(p, int):
                ports.append(Port(container_port=p))
            elif isinstance(p, dict):
                ports.append(Port(**p))

        # Parse health check
        health = None
        if "health" in spec:
            health = HealthCheck(**spec["health"])

        # Parse resources
        resources = Resources()
        if "resources" in spec:
            r = spec["resources"]
            resources = Resources(
                cpu_cores=r.get("cpu", r.get("cpu_cores", 0)),
                memory_mb=_parse_memory(r.get("memory", r.get("memory_mb", 0))),
                cpu_request=r.get("cpu_request", 0),
                memory_request=_parse_memory(r.get("memory_request", 0)),
            )

        # Parse volumes
        volumes = []
        for v in spec.get("volumes", []):
            volumes.append(VolumeMount(**v))

        # Parse deploy strategy
        strategy = DeployStrategy.ROLLING
        if "strategy" in spec:
            strategy = DeployStrategy(spec["strategy"])

        rolling_update = RollingUpdateConfig()
        if "rolling_update" in spec:
            rolling_update = RollingUpdateConfig(**spec["rolling_update"])

        # Parse autoscale
        autoscale = AutoScaleConfig()
        if "autoscale" in spec:
            autoscale = AutoScaleConfig(**spec["autoscale"])

        # Parse restart policy
        restart_policy = RestartPolicy.ALWAYS
        if "restart_policy" in spec:
            restart_policy = RestartPolicy(spec["restart_policy"])

        if existing:
            # Update existing app
            app = existing
            app.image = spec.get("image", app.image)
            app.replicas = spec.get("replicas", app.replicas)
            app.ports = ports or app.ports
            app.env = spec.get("env", app.env)
            app.command = spec.get("command", app.command)
            app.args = spec.get("args", app.args)
            app.health = health or app.health
            app.resources = resources
            app.volumes = volumes or app.volumes
            app.strategy = strategy
            app.rolling_update = rolling_update
            app.autoscale = autoscale
            app.restart_policy = restart_policy
            app.labels = {**app.labels, **labels}
            app.annotations = {**app.annotations, **annotations}
            app.revision += 1
            app.status = AppStatus.DEPLOYING
            self.store.save_app(app)
            action = "updated"
        else:
            # Create new app
            app = App(
                name=name,
                namespace=namespace,
                image=spec.get("image", ""),
                replicas=spec.get("replicas", 1),
                ports=ports,
                env=spec.get("env", {}),
                command=spec.get("command"),
                args=spec.get("args"),
                health=health,
                restart_policy=restart_policy,
                resources=resources,
                volumes=volumes,
                strategy=strategy,
                rolling_update=rolling_update,
                autoscale=autoscale,
                labels=labels,
                annotations=annotations,
                status=AppStatus.DEPLOYING,
            )
            if not app.image:
                raise ValueError("App must have an 'image' in spec")
            self.store.save_app(app)
            action = "created"

        # Trigger reconciliation
        self._reconcile_app(app)

        return {
            "kind": "App",
            "name": app.name,
            "namespace": app.namespace,
            "status": "ok",
            "action": action,
            "message": f"App {app.name} {action} ({app.replicas} replicas)",
        }

    def _apply_service(self, name: str, namespace: str, spec: dict,
                       labels: dict, annotations: dict) -> dict:
        self._ensure_namespace(namespace)
        existing = self.store.get_service(name, namespace)

        svc_type = ServiceType.INTERNAL
        if "type" in spec:
            svc_type = ServiceType(spec["type"])

        if existing:
            existing.app_name = spec.get("app", existing.app_name)
            existing.port = spec.get("port", existing.port)
            existing.target_port = spec.get("target_port", existing.target_port)
            existing.service_type = svc_type
            existing.labels = {**existing.labels, **labels}
            self.store.save_service(existing)
            action = "updated"
        else:
            svc = Service(
                name=name,
                namespace=namespace,
                app_name=spec.get("app", name),
                port=spec.get("port", 80),
                target_port=spec.get("target_port", spec.get("port", 80)),
                service_type=svc_type,
                host=spec.get("host"),
                labels=labels,
            )
            self.store.save_service(svc)
            action = "created"

        return {"kind": "Service", "name": name, "namespace": namespace,
                "status": "ok", "action": action, "message": f"Service {name} {action}"}

    def _apply_secret(self, name: str, namespace: str, spec: dict,
                      labels: dict, annotations: dict) -> dict:
        self._ensure_namespace(namespace)
        existing = self.store.get_secret(name, namespace)
        if existing:
            existing.data = {**existing.data, **spec.get("data", {})}
            existing.labels = {**existing.labels, **labels}
            self.store.save_secret(existing)
            action = "updated"
        else:
            secret = Secret(name=name, namespace=namespace, data=spec.get("data", {}), labels=labels)
            self.store.save_secret(secret)
            action = "created"
        return {"kind": "Secret", "name": name, "namespace": namespace,
                "status": "ok", "action": action, "message": f"Secret {name} {action}"}

    def _apply_config(self, name: str, namespace: str, spec: dict,
                      labels: dict, annotations: dict) -> dict:
        self._ensure_namespace(namespace)
        existing = self.store.get_config(name, namespace)
        if existing:
            existing.data = {**existing.data, **spec.get("data", {})}
            existing.labels = {**existing.labels, **labels}
            self.store.save_config(existing)
            action = "updated"
        else:
            config = Config(name=name, namespace=namespace, data=spec.get("data", {}), labels=labels)
            self.store.save_config(config)
            action = "created"
        return {"kind": "Config", "name": name, "namespace": namespace,
                "status": "ok", "action": action, "message": f"Config {name} {action}"}

    def _apply_volume(self, name: str, namespace: str, spec: dict,
                      labels: dict, annotations: dict) -> dict:
        self._ensure_namespace(namespace)
        vol = Volume(
            name=name,
            namespace=namespace,
            size_mb=_parse_memory(spec.get("size", "1G")),
            host_path=spec.get("host_path"),
            driver=spec.get("driver", "local"),
            labels=labels,
        )
        self.store.save_volume(vol)
        return {"kind": "Volume", "name": name, "namespace": namespace,
                "status": "ok", "action": "created", "message": f"Volume {name} created ({vol.size_mb}MB)"}

    def _apply_job(self, name: str, namespace: str, spec: dict,
                   labels: dict, annotations: dict) -> dict:
        self._ensure_namespace(namespace)
        job = Job(
            name=name,
            namespace=namespace,
            image=spec.get("image", ""),
            command=spec.get("command", []),
            args=spec.get("args", []),
            env=spec.get("env", {}),
            schedule=spec.get("schedule"),
            timeout_seconds=spec.get("timeout", 3600),
            retries=spec.get("retries", 0),
            labels=labels,
        )
        if not job.image:
            raise ValueError("Job must have an 'image' in spec")
        self.store.save_job(job)
        
        # Run immediately if no schedule
        if not job.schedule:
            self._run_job(job)
        
        return {"kind": "Job", "name": name, "namespace": namespace,
                "status": "ok", "action": "created", "message": f"Job {name} created"}

    def _apply_namespace(self, name: str, namespace: str, spec: dict,
                         labels: dict, annotations: dict) -> dict:
        ns = Namespace(name=name, labels=labels, annotations=annotations)
        self.store.save_namespace(ns)
        return {"kind": "Namespace", "name": name, "namespace": name,
                "status": "ok", "action": "created", "message": f"Namespace {name} created"}

    # -------------------------------------------------------------------
    # App operations
    # -------------------------------------------------------------------

    def deploy_app(self, app: App) -> App:
        """Deploy or update an application."""
        self._ensure_namespace(app.namespace)
        existing = self.store.get_app(app.name, app.namespace)
        if existing:
            app.id = existing.id
            app.revision = existing.revision + 1
            app.created_at = existing.created_at
        app.status = AppStatus.DEPLOYING
        self.store.save_app(app)
        self._reconcile_app(app)
        return self.store.get_app(app.name, app.namespace) or app

    def scale_app(self, name: str, namespace: str, replicas: int) -> App:
        """Scale an app to a specific number of replicas."""
        app = self.store.get_app(name, namespace)
        if not app:
            raise ValueError(f"App {namespace}/{name} not found")
        
        old_replicas = app.replicas
        app.replicas = max(0, replicas)
        app.status = AppStatus.DEPLOYING
        self.store.save_app(app)
        
        self.store.emit_event(
            "app", name, namespace,
            f"Scaling from {old_replicas} to {app.replicas} replicas",
        )
        
        self._reconcile_app(app)
        return self.store.get_app(name, namespace) or app

    def restart_app(self, name: str, namespace: str) -> App:
        """Restart all instances of an app (rolling restart)."""
        app = self.store.get_app(name, namespace)
        if not app:
            raise ValueError(f"App {namespace}/{name} not found")

        instances = self.store.list_instances(app_name=name, namespace=namespace)
        for inst in instances:
            if inst.container_id:
                self.runtime.restart_container(inst.container_id)
                inst.restart_count += 1
                inst.status = InstanceStatus.RESTARTING
                self.store.save_instance(inst)

        self.store.emit_event("app", name, namespace, "App restarted")
        return app

    def delete_app(self, name: str, namespace: str) -> bool:
        """Delete an app and all its instances."""
        app = self.store.get_app(name, namespace)
        if not app:
            return False

        app.status = AppStatus.TERMINATING
        app.replicas = 0
        self.store.save_app(app)

        # Remove all instances
        instances = self.store.list_instances(app_name=name, namespace=namespace)
        for inst in instances:
            self._remove_instance(inst)

        # Remove services targeting this app
        services = self.store.list_services(namespace=namespace)
        for svc in services:
            if svc.app_name == name:
                self.store.delete_service(svc.name, namespace)

        self.store.delete_app(name, namespace)
        self.store.emit_event("app", name, namespace, "App deleted")
        return True

    def get_app_logs(self, name: str, namespace: str, tail: int = 100,
                     instance_name: str | None = None) -> dict[str, str]:
        """Get logs for all instances of an app (or a specific instance)."""
        if instance_name:
            inst = self.store.get_instance(instance_name, namespace)
            if inst and inst.container_id:
                return {inst.name: self.runtime.get_logs(inst.container_id, tail=tail)}
            return {}

        instances = self.store.list_instances(app_name=name, namespace=namespace)
        logs = {}
        for inst in instances:
            if inst.container_id:
                logs[inst.name] = self.runtime.get_logs(inst.container_id, tail=tail)
        return logs

    def exec_in_app(self, name: str, namespace: str, command: list[str],
                    instance_name: str | None = None) -> tuple[int, str]:
        """Execute a command in an app instance."""
        if instance_name:
            inst = self.store.get_instance(instance_name, namespace)
        else:
            instances = self.store.list_instances(app_name=name, namespace=namespace)
            running = [i for i in instances if i.is_running]
            if not running:
                raise ValueError(f"No running instances for app {namespace}/{name}")
            inst = running[0]

        if not inst or not inst.container_id:
            raise ValueError("Instance not found or not running")

        return self.runtime.exec_in_container(inst.container_id, command)

    # -------------------------------------------------------------------
    # Reconciliation — the core control loop
    # -------------------------------------------------------------------

    def _reconcile_app(self, app: App):
        """
        Reconcile an app's desired state with actual state.
        
        This is the heart of the declarative model:
        1. Compare desired replicas with actual instances
        2. Scale up or down as needed
        3. Replace failed instances
        4. Update status
        """
        instances = self.store.list_instances(app_name=app.name, namespace=app.namespace)
        
        # Filter out terminated instances
        active_instances = [i for i in instances if i.status != InstanceStatus.TERMINATED]
        
        desired = app.replicas
        current = len(active_instances)

        logger.info(f"Reconciling {app.full_name}: desired={desired}, current={current}")

        if current < desired:
            # Scale up
            for i in range(desired - current):
                self._create_instance(app)
        elif current > desired:
            # Scale down — remove excess instances (newest first)
            to_remove = sorted(active_instances, key=lambda x: x.created_at, reverse=True)
            for inst in to_remove[: current - desired]:
                self._remove_instance(inst)

        # Check for failed instances that need replacement
        for inst in active_instances:
            if inst.container_id:
                actual_status = self.runtime.get_container_status(inst.container_id)
                if actual_status != inst.status:
                    inst.status = actual_status
                    # Update IP and ports
                    if actual_status in (InstanceStatus.RUNNING, InstanceStatus.HEALTHY):
                        inst.ip_address = self.runtime.get_container_ip(inst.container_id)
                        inst.ports = self.runtime.get_container_ports(inst.container_id)
                        if not inst.started_at:
                            inst.started_at = datetime.utcnow()
                    self.store.save_instance(inst)

                if actual_status == InstanceStatus.FAILED and app.restart_policy != RestartPolicy.NEVER:
                    logger.info(f"Replacing failed instance: {inst.name}")
                    self._remove_instance(inst)
                    self._create_instance(app)

        # Update app status
        self._update_app_status(app)

    def reconcile_all(self):
        """Reconcile all apps — called by the controller loop."""
        apps = self.store.list_apps()
        for app in apps:
            if app.status not in (AppStatus.STOPPED, AppStatus.TERMINATING):
                try:
                    self._reconcile_app(app)
                except Exception as e:
                    logger.error(f"Failed to reconcile {app.full_name}: {e}")
                    self.store.emit_event(
                        "app", app.name, app.namespace,
                        f"Reconciliation failed: {e}", severity="error",
                    )

    def _create_instance(self, app: App) -> Instance:
        """Create a new container instance for an app."""
        instance_name = f"{app.name}-{_short_id()}"
        instance = Instance(
            name=instance_name,
            app_name=app.name,
            namespace=app.namespace,
            image=app.image,
            status=InstanceStatus.PENDING,
        )
        self.store.save_instance(instance)

        try:
            # Pull image if needed
            if not self.runtime.image_exists(app.image):
                instance.status = InstanceStatus.PULLING
                self.store.save_instance(instance)
                if not self.runtime.pull_image(app.image):
                    instance.status = InstanceStatus.FAILED
                    self.store.save_instance(instance)
                    self.store.emit_event(
                        "instance", instance_name, app.namespace,
                        f"Failed to pull image: {app.image}", severity="error",
                    )
                    return instance

            # For multi-replica apps with fixed host_ports, only the first
            # instance gets the fixed port; subsequent replicas get dynamic ports
            deploy_app = app
            if app.replicas > 1 and any(p.host_port for p in app.ports):
                existing = [
                    i for i in self.store.list_instances(app.name, app.namespace)
                    if i.name != instance_name and i.status not in (
                        InstanceStatus.TERMINATED, InstanceStatus.FAILED
                    )
                ]
                if existing:
                    # Clone app spec with dynamic ports for this replica
                    deploy_app = app.model_copy(deep=True)
                    for p in deploy_app.ports:
                        p.host_port = None  # Let Docker assign a random port

            # Create and start container
            instance.status = InstanceStatus.STARTING
            self.store.save_instance(instance)

            container_id = self.runtime.create_container(deploy_app, instance)
            instance.container_id = container_id

            if self.runtime.start_container(container_id):
                instance.status = InstanceStatus.RUNNING
                instance.started_at = datetime.utcnow()
                instance.ip_address = self.runtime.get_container_ip(container_id)
                instance.ports = self.runtime.get_container_ports(container_id)
                self.store.emit_event(
                    "instance", instance_name, app.namespace,
                    f"Instance started (container: {container_id[:12]})",
                )
            else:
                instance.status = InstanceStatus.FAILED
                self.store.emit_event(
                    "instance", instance_name, app.namespace,
                    "Failed to start container", severity="error",
                )

        except Exception as e:
            logger.error(f"Failed to create instance {instance_name}: {e}")
            instance.status = InstanceStatus.FAILED
            self.store.emit_event(
                "instance", instance_name, app.namespace,
                f"Instance creation failed: {e}", severity="error",
            )

        self.store.save_instance(instance)
        return instance

    def _remove_instance(self, instance: Instance):
        """Stop and remove a container instance."""
        if instance.container_id:
            self.runtime.stop_container(instance.container_id)
            self.runtime.remove_container(instance.container_id)
        instance.status = InstanceStatus.TERMINATED
        instance.finished_at = datetime.utcnow()
        self.store.save_instance(instance)
        # Clean up from store
        self.store.delete_instance(instance.name, instance.namespace)
        self.store.emit_event(
            "instance", instance.name, instance.namespace,
            "Instance terminated",
        )

    def _update_app_status(self, app: App):
        """Update the app's status based on its instances."""
        instances = self.store.list_instances(app_name=app.name, namespace=app.namespace)
        active = [i for i in instances if i.status != InstanceStatus.TERMINATED]
        
        running = sum(1 for i in active if i.is_running)
        failed = sum(1 for i in active if i.status == InstanceStatus.FAILED)

        app.ready_replicas = running

        if app.replicas == 0:
            app.status = AppStatus.STOPPED
        elif running >= app.replicas:
            app.status = AppStatus.RUNNING
        elif running > 0:
            app.status = AppStatus.DEGRADED
        elif failed > 0 and running == 0:
            app.status = AppStatus.FAILED
        else:
            app.status = AppStatus.DEPLOYING

        self.store.save_app(app)

    # -------------------------------------------------------------------
    # Job operations
    # -------------------------------------------------------------------

    def _run_job(self, job: Job):
        """Execute a one-off job."""
        try:
            # Pull image
            if not self.runtime.image_exists(job.image):
                self.runtime.pull_image(job.image)

            # Create a temporary app-like spec for the container
            instance_name = f"job-{job.name}-{_short_id()}"
            
            env = dict(job.env)
            env["ORKA_JOB_NAME"] = job.name

            container = self.runtime.client.containers.run(
                image=job.image,
                name=instance_name,
                command=job.command or None,
                environment=env,
                labels={
                    "orka.managed-by": "orka",
                    "orka.job-name": job.name,
                    "orka.namespace": job.namespace,
                },
                detach=True,
                network="orka-network",
            )

            job.container_id = container.id
            job.status = JobStatus.RUNNING
            job.last_run = datetime.utcnow()
            job.run_count += 1
            self.store.save_job(job)

            self.store.emit_event(
                "job", job.name, job.namespace,
                f"Job started (container: {container.short_id})",
            )

        except Exception as e:
            job.status = JobStatus.FAILED
            self.store.save_job(job)
            self.store.emit_event(
                "job", job.name, job.namespace,
                f"Job failed: {e}", severity="error",
            )

    def run_job(self, name: str, namespace: str = "default") -> Job:
        """Manually trigger a job run."""
        job = self.store.get_job(name, namespace)
        if not job:
            raise ValueError(f"Job {namespace}/{name} not found")
        self._run_job(job)
        return self.store.get_job(name, namespace) or job

    # -------------------------------------------------------------------
    # Quick deploy (imperative)
    # -------------------------------------------------------------------

    def quick_deploy(self, name: str, image: str, namespace: str = "default",
                     replicas: int = 1, ports: list[int] | None = None,
                     env: dict[str, str] | None = None) -> App:
        """
        Quick imperative deployment — for when you just want to ship.
        
        Usage:
            engine.quick_deploy("web", "nginx:latest", replicas=3, ports=[80])
        """
        port_specs = [Port(container_port=p, expose=True) for p in (ports or [])]
        
        app = App(
            name=name,
            namespace=namespace,
            image=image,
            replicas=replicas,
            ports=port_specs,
            env=env or {},
        )
        return self.deploy_app(app)

    # -------------------------------------------------------------------
    # Status & info
    # -------------------------------------------------------------------

    def get_cluster_status(self) -> dict:
        """Get overall cluster status."""
        stats = self.store.get_stats()
        daemon = self.store.get_daemon_state()
        
        return {
            "status": "running" if daemon else "stopped",
            "version": "0.1.0",
            "uptime_seconds": self.uptime,
            "daemon_pid": daemon.get("pid") if daemon else None,
            "started_at": daemon.get("started_at") if daemon else None,
            **stats,
        }

    def get_resource_stats(self) -> dict:
        """Get resource usage across all instances."""
        instances = self.store.list_instances()
        total_cpu = 0.0
        total_mem = 0.0
        
        for inst in instances:
            if inst.is_running and inst.container_id:
                stats = self.runtime.get_stats(inst.container_id)
                if stats:
                    total_cpu += stats["cpu_percent"]
                    total_mem += stats["memory_usage_mb"]
                    inst.cpu_usage = stats["cpu_percent"]
                    inst.memory_usage_mb = stats["memory_usage_mb"]
                    self.store.save_instance(inst)

        return {
            "total_cpu_percent": round(total_cpu, 2),
            "total_memory_mb": round(total_mem, 2),
            "instance_count": len(instances),
            "running_count": sum(1 for i in instances if i.is_running),
        }

    # -------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------

    def _ensure_namespace(self, namespace: str):
        """Ensure a namespace exists, creating if necessary."""
        if not self.store.get_namespace(namespace):
            self.store.save_namespace(Namespace(name=namespace))


def _parse_memory(value: Any) -> int:
    """Parse a memory value like '512M', '1G', '1024' into MB."""
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        value = value.strip().upper()
        if value.endswith("G") or value.endswith("GI"):
            return int(float(value.rstrip("GI")) * 1024)
        elif value.endswith("M") or value.endswith("MI"):
            return int(float(value.rstrip("MI")))
        elif value.endswith("K") or value.endswith("KI"):
            return int(float(value.rstrip("KI")) / 1024)
        else:
            try:
                return int(value)
            except ValueError:
                return 0
    return 0
