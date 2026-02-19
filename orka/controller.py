"""
Orka Controller — Background reconciliation and health monitoring.

The Controller runs continuous background loops that ensure the actual
state of the cluster matches the desired state. This is the equivalent
of kube-controller-manager + kubelet health monitoring.

Control loops:
1. Reconciliation loop — ensures desired replica count matches actual
2. Health check loop — monitors container health
3. Job scheduler loop — runs cron-scheduled jobs
4. Metrics collection loop — gathers resource usage stats
"""

from __future__ import annotations

import asyncio
import logging
import signal
import threading
import time
from datetime import datetime

from orka.engine import Engine
from orka.models import (
    AppStatus,
    InstanceStatus,
    JobStatus,
    RestartPolicy,
)
from orka.store import Store
from orka.runtime import ContainerRuntime

logger = logging.getLogger("orka.controller")


class Controller:
    """
    Background controller that runs reconciliation loops.
    
    Usage:
        controller = Controller(engine)
        controller.start()   # Start background loops
        controller.stop()    # Graceful shutdown
    """

    def __init__(self, engine: Engine,
                 reconcile_interval: float = 10.0,
                 health_interval: float = 15.0,
                 metrics_interval: float = 30.0,
                 job_interval: float = 60.0):
        self.engine = engine
        self.store = engine.store
        self.runtime = engine.runtime
        self.reconcile_interval = reconcile_interval
        self.health_interval = health_interval
        self.metrics_interval = metrics_interval
        self.job_interval = job_interval
        self._running = False
        self._threads: list[threading.Thread] = []

    def start(self):
        """Start all background control loops."""
        if self._running:
            return
        self._running = True
        logger.info("Starting controller loops...")

        loops = [
            ("reconciler", self._reconcile_loop),
            ("health-checker", self._health_check_loop),
            ("metrics-collector", self._metrics_loop),
            ("job-scheduler", self._job_scheduler_loop),
        ]

        for name, target in loops:
            t = threading.Thread(target=target, name=f"orka-{name}", daemon=True)
            t.start()
            self._threads.append(t)
            logger.info(f"Started {name} loop")

    def stop(self):
        """Stop all background loops."""
        logger.info("Stopping controller loops...")
        self._running = False
        for t in self._threads:
            t.join(timeout=5)
        self._threads.clear()
        logger.info("Controller stopped.")

    # -------------------------------------------------------------------
    # Reconciliation Loop
    # -------------------------------------------------------------------

    def _reconcile_loop(self):
        """
        Main reconciliation loop.
        
        Every `reconcile_interval` seconds, iterate over all apps and ensure
        the actual container state matches the desired state.
        """
        while self._running:
            try:
                self.engine.reconcile_all()
            except Exception as e:
                logger.error(f"Reconciliation error: {e}")
            time.sleep(self.reconcile_interval)

    # -------------------------------------------------------------------
    # Health Check Loop
    # -------------------------------------------------------------------

    def _health_check_loop(self):
        """
        Health check loop.
        
        Monitors all running instances to detect failures and trigger
        self-healing (restart or replace).
        """
        while self._running:
            try:
                self._check_all_health()
            except Exception as e:
                logger.error(f"Health check error: {e}")
            time.sleep(self.health_interval)

    def _check_all_health(self):
        """Check health of all active instances."""
        apps = self.store.list_apps()
        
        for app in apps:
            if app.status in (AppStatus.STOPPED, AppStatus.TERMINATING):
                continue

            instances = self.store.list_instances(app_name=app.name, namespace=app.namespace)
            
            for inst in instances:
                if inst.status == InstanceStatus.TERMINATED:
                    continue
                if not inst.container_id:
                    continue

                try:
                    # Check actual container status
                    actual_status = self.runtime.get_container_status(inst.container_id)

                    if actual_status != inst.status:
                        old_status = inst.status
                        inst.status = actual_status
                        self.store.save_instance(inst)

                        if actual_status in (InstanceStatus.FAILED, InstanceStatus.TERMINATED):
                            self.store.emit_event(
                                "instance", inst.name, inst.namespace,
                                f"Instance {old_status.value} → {actual_status.value}",
                                severity="warning",
                            )
                            
                            # Self-healing: restart or replace failed instances
                            if app.restart_policy == RestartPolicy.ALWAYS or (
                                app.restart_policy == RestartPolicy.ON_FAILURE
                                and actual_status == InstanceStatus.FAILED
                            ):
                                self._heal_instance(app, inst)

                        elif actual_status in (InstanceStatus.RUNNING, InstanceStatus.HEALTHY):
                            # Update networking info
                            inst.ip_address = self.runtime.get_container_ip(inst.container_id)
                            inst.ports = self.runtime.get_container_ports(inst.container_id)
                            self.store.save_instance(inst)

                    # HTTP health check (if configured)
                    if app.health and app.health.http_path and inst.is_running:
                        self._http_health_check(app, inst)

                except Exception as e:
                    logger.error(f"Health check failed for {inst.name}: {e}")

            # Update app status based on instance health
            self.engine._update_app_status(app)

    def _heal_instance(self, app, instance):
        """Self-heal a failed instance by restarting or replacing it."""
        logger.info(f"Self-healing instance: {instance.name}")
        
        if instance.restart_count < 5:
            # Try to restart the container
            if instance.container_id and self.runtime.restart_container(instance.container_id):
                instance.restart_count += 1
                instance.status = InstanceStatus.RESTARTING
                self.store.save_instance(instance)
                self.store.emit_event(
                    "instance", instance.name, instance.namespace,
                    f"Instance restarted (attempt {instance.restart_count})",
                )
            else:
                # Can't restart, remove and recreate
                self._replace_instance(app, instance)
        else:
            # Too many restarts, replace entirely
            logger.warning(f"Instance {instance.name} exceeded restart limit, replacing")
            self._replace_instance(app, instance)

    def _replace_instance(self, app, instance):
        """Remove a failed instance and create a new one."""
        self.engine._remove_instance(instance)
        self.engine._create_instance(app)
        self.store.emit_event(
            "instance", instance.name, instance.namespace,
            "Instance replaced due to failure",
            severity="warning",
        )

    def _http_health_check(self, app, instance):
        """Perform an HTTP health check on an instance."""
        import urllib.request
        import urllib.error

        if not app.health or not app.health.http_path:
            return

        health_port = app.health.http_port or (app.ports[0].container_port if app.ports else 80)

        # Prefer the published host port (reachable on macOS / Docker Desktop)
        # Fall back to container IP + container port for Linux / direct bridge access
        host = None
        port = health_port
        if instance.ports:
            for p in instance.ports:
                if p.container_port == health_port:
                    if p.host_port:
                        host = "127.0.0.1"
                        port = p.host_port
                        break
        if host is None:
            if instance.ip_address:
                host = instance.ip_address
            else:
                return  # No way to reach the container

        url = f"http://{host}:{port}{app.health.http_path}"
        
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=app.health.timeout_seconds) as resp:
                if resp.status == 200:
                    if instance.status != InstanceStatus.HEALTHY:
                        instance.status = InstanceStatus.HEALTHY
                        self.store.save_instance(instance)
                else:
                    self._mark_unhealthy(instance, f"HTTP {resp.status}")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            self._mark_unhealthy(instance, str(e))

    def _mark_unhealthy(self, instance, reason: str):
        """Mark an instance as unhealthy."""
        if instance.status != InstanceStatus.UNHEALTHY:
            instance.status = InstanceStatus.UNHEALTHY
            self.store.save_instance(instance)
            self.store.emit_event(
                "instance", instance.name, instance.namespace,
                f"Health check failed: {reason}",
                severity="warning",
            )

    # -------------------------------------------------------------------
    # Metrics Collection Loop
    # -------------------------------------------------------------------

    def _metrics_loop(self):
        """Collect resource usage metrics from all running instances."""
        while self._running:
            try:
                instances = self.store.list_instances()
                for inst in instances:
                    if inst.is_running and inst.container_id:
                        stats = self.runtime.get_stats(inst.container_id)
                        if stats:
                            inst.cpu_usage = stats["cpu_percent"]
                            inst.memory_usage_mb = stats["memory_usage_mb"]
                            self.store.save_instance(inst)

                # Check autoscaling
                self._check_autoscaling()

            except Exception as e:
                logger.error(f"Metrics collection error: {e}")
            time.sleep(self.metrics_interval)

    def _check_autoscaling(self):
        """Check if any apps need to be autoscaled based on metrics."""
        apps = self.store.list_apps()
        
        for app in apps:
            if not app.autoscale.enabled:
                continue
            if app.status in (AppStatus.STOPPED, AppStatus.TERMINATING):
                continue

            instances = self.store.list_instances(app_name=app.name, namespace=app.namespace)
            running = [i for i in instances if i.is_running]
            
            if not running:
                continue

            # Calculate average CPU and memory usage
            avg_cpu = sum(i.cpu_usage for i in running) / len(running)
            avg_mem = sum(i.memory_usage_mb for i in running) / max(len(running), 1)

            current_replicas = app.replicas
            new_replicas = current_replicas

            # Scale up
            if avg_cpu > app.autoscale.cpu_threshold_percent:
                new_replicas = min(current_replicas + 1, app.autoscale.max_replicas)
            elif avg_mem > app.autoscale.memory_threshold_percent and app.resources.memory_mb > 0:
                mem_percent = (avg_mem / app.resources.memory_mb) * 100
                if mem_percent > app.autoscale.memory_threshold_percent:
                    new_replicas = min(current_replicas + 1, app.autoscale.max_replicas)
            
            # Scale down (only if well below threshold)
            elif avg_cpu < app.autoscale.cpu_threshold_percent * 0.5:
                new_replicas = max(current_replicas - 1, app.autoscale.min_replicas)

            if new_replicas != current_replicas:
                logger.info(
                    f"Autoscaling {app.full_name}: {current_replicas} → {new_replicas} "
                    f"(cpu={avg_cpu:.1f}%)"
                )
                self.engine.scale_app(app.name, app.namespace, new_replicas)
                self.store.emit_event(
                    "app", app.name, app.namespace,
                    f"Autoscaled from {current_replicas} to {new_replicas} replicas "
                    f"(avg CPU: {avg_cpu:.1f}%)",
                )

    # -------------------------------------------------------------------
    # Job Scheduler Loop
    # -------------------------------------------------------------------

    def _job_scheduler_loop(self):
        """Check and run scheduled (cron) jobs."""
        while self._running:
            try:
                self._check_scheduled_jobs()
                self._check_running_jobs()
            except Exception as e:
                logger.error(f"Job scheduler error: {e}")
            time.sleep(self.job_interval)

    def _check_scheduled_jobs(self):
        """Check if any cron jobs need to run."""
        try:
            from croniter import croniter
        except ImportError:
            return

        jobs = self.store.list_jobs()
        now = datetime.utcnow()

        for job in jobs:
            if not job.schedule:
                continue
            if job.status == JobStatus.RUNNING:
                continue

            try:
                cron = croniter(job.schedule, job.last_run or job.created_at)
                next_run = cron.get_next(datetime)
                job.next_run = next_run
                
                if now >= next_run:
                    logger.info(f"Running scheduled job: {job.name}")
                    self.engine._run_job(job)
                
                self.store.save_job(job)
            except Exception as e:
                logger.error(f"Cron parse error for job {job.name}: {e}")

    def _check_running_jobs(self):
        """Check status of running jobs."""
        jobs = self.store.list_jobs()
        
        for job in jobs:
            if job.status != JobStatus.RUNNING or not job.container_id:
                continue

            try:
                info = self.runtime.inspect_container(job.container_id)
                if info is None:
                    job.status = JobStatus.FAILED
                    self.store.save_job(job)
                    continue

                state = info.get("state", {})
                if not state.get("running"):
                    exit_code = state.get("exit_code", 1)
                    job.exit_code = exit_code
                    
                    if exit_code == 0:
                        job.status = JobStatus.SUCCEEDED
                        self.store.emit_event(
                            "job", job.name, job.namespace,
                            "Job completed successfully",
                        )
                    else:
                        if job.retries > 0 and job.run_count <= job.retries:
                            logger.info(f"Retrying job {job.name} (attempt {job.run_count})")
                            self.runtime.remove_container(job.container_id)
                            self.engine._run_job(job)
                        else:
                            job.status = JobStatus.FAILED
                            self.store.emit_event(
                                "job", job.name, job.namespace,
                                f"Job failed with exit code {exit_code}",
                                severity="error",
                            )
                    
                    # Clean up the container
                    self.runtime.remove_container(job.container_id)
                    self.store.save_job(job)

                # Check timeout
                elif job.last_run:
                    elapsed = (datetime.utcnow() - job.last_run).total_seconds()
                    if elapsed > job.timeout_seconds:
                        logger.warning(f"Job {job.name} timed out after {elapsed:.0f}s")
                        self.runtime.stop_container(job.container_id)
                        self.runtime.remove_container(job.container_id)
                        job.status = JobStatus.FAILED
                        job.exit_code = -1
                        self.store.save_job(job)
                        self.store.emit_event(
                            "job", job.name, job.namespace,
                            f"Job timed out after {elapsed:.0f}s",
                            severity="error",
                        )

            except Exception as e:
                logger.error(f"Error checking job {job.name}: {e}")
