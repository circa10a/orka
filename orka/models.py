"""
Orka resource models.

These are the core abstractions that Orka manages. Each maps to a familiar
Kubernetes concept but is designed to be simpler and more intuitive.

Mapping from Kubernetes:
    App        → Deployment + Service (combined for simplicity)
    Instance   → Pod (single container unit)
    Service    → Service + Ingress (unified networking)
    Namespace  → Namespace
    Secret     → Secret
    Config     → ConfigMap
    Job        → Job / CronJob
    Volume     → PersistentVolume + PersistentVolumeClaim
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class AppStatus(str, Enum):
    PENDING = "pending"
    DEPLOYING = "deploying"
    RUNNING = "running"
    DEGRADED = "degraded"
    FAILED = "failed"
    STOPPED = "stopped"
    TERMINATING = "terminating"


class InstanceStatus(str, Enum):
    PENDING = "pending"
    PULLING = "pulling"
    STARTING = "starting"
    RUNNING = "running"
    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"
    FAILED = "failed"
    TERMINATED = "terminated"
    RESTARTING = "restarting"


class ServiceType(str, Enum):
    INTERNAL = "internal"       # Only reachable within Orka network
    NODE_PORT = "nodeport"      # Exposed on host port
    LOAD_BALANCER = "loadbalancer"  # Load balanced across instances


class DeployStrategy(str, Enum):
    ROLLING = "rolling"
    RECREATE = "recreate"
    BLUE_GREEN = "blue-green"


class RestartPolicy(str, Enum):
    ALWAYS = "always"
    ON_FAILURE = "on-failure"
    NEVER = "never"


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class EventSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------

class Port(BaseModel):
    """Port mapping for an application."""
    container_port: int = Field(..., description="Port inside the container")
    host_port: int | None = Field(None, description="Port on the host (auto-assigned if None)")
    protocol: str = Field("tcp", description="Protocol (tcp/udp)")
    expose: bool = Field(False, description="Whether to expose externally")


class HealthCheck(BaseModel):
    """Health check configuration."""
    http_path: str | None = Field(None, description="HTTP path to check (e.g., /health)")
    http_port: int | None = Field(None, description="Port for HTTP health check")
    tcp_port: int | None = Field(None, description="TCP port to check")
    command: list[str] | None = Field(None, description="Command to execute for health check")
    interval_seconds: int = Field(30, description="Check interval in seconds")
    timeout_seconds: int = Field(5, description="Check timeout in seconds")
    retries: int = Field(3, description="Number of retries before marking unhealthy")
    initial_delay_seconds: int = Field(10, description="Delay before first check")


class Resources(BaseModel):
    """Resource limits and requests."""
    cpu_cores: float = Field(0.0, description="CPU cores (0 = unlimited)")
    memory_mb: int = Field(0, description="Memory in MB (0 = unlimited)")
    cpu_request: float = Field(0.0, description="Minimum CPU cores")
    memory_request: int = Field(0, description="Minimum memory in MB")


class EnvVar(BaseModel):
    """Environment variable, optionally referencing a secret or config."""
    name: str
    value: str | None = None
    secret_ref: str | None = Field(None, description="Reference to secret name.key")
    config_ref: str | None = Field(None, description="Reference to config name.key")


class VolumeMount(BaseModel):
    """Volume mount specification."""
    name: str = Field(..., description="Volume name")
    mount_path: str = Field(..., description="Path inside container")
    read_only: bool = Field(False)


class RollingUpdateConfig(BaseModel):
    """Rolling update configuration."""
    max_surge: int = Field(1, description="Max extra instances during update")
    max_unavailable: int = Field(0, description="Max unavailable instances during update")


class AutoScaleConfig(BaseModel):
    """Auto-scaling configuration."""
    enabled: bool = Field(False)
    min_replicas: int = Field(1)
    max_replicas: int = Field(10)
    cpu_threshold_percent: int = Field(80, description="Scale up when CPU exceeds this %")
    memory_threshold_percent: int = Field(80, description="Scale up when memory exceeds this %")
    cooldown_seconds: int = Field(60, description="Seconds to wait between scaling actions")


# ---------------------------------------------------------------------------
# Core Resources
# ---------------------------------------------------------------------------

class Namespace(BaseModel):
    """Logical grouping for resources. Like a project or environment."""
    name: str = Field(..., description="Namespace name (unique)")
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.utcnow)


class App(BaseModel):
    """
    A deployable application — the primary unit of work in Orka.
    
    Combines the concepts of Kubernetes Deployment and basic Service
    into a single, easy-to-reason-about resource.
    """
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = Field(..., description="Application name (unique within namespace)")
    namespace: str = Field("default", description="Namespace")
    image: str = Field(..., description="Container image (e.g., nginx:latest)")
    replicas: int = Field(1, ge=0, description="Desired number of instances")
    
    # Networking
    ports: list[Port] = Field(default_factory=list)
    
    # Environment
    env: dict[str, str] = Field(default_factory=dict, description="Environment variables")
    env_from: list[EnvVar] = Field(default_factory=list, description="Env from secrets/configs")
    
    # Command override
    command: list[str] | None = Field(None, description="Override container entrypoint")
    args: list[str] | None = Field(None, description="Override container args")
    
    # Health & lifecycle
    health: HealthCheck | None = Field(None)
    restart_policy: RestartPolicy = Field(RestartPolicy.ALWAYS)
    
    # Resources
    resources: Resources = Field(default_factory=Resources)
    
    # Volumes
    volumes: list[VolumeMount] = Field(default_factory=list)
    
    # Deployment strategy
    strategy: DeployStrategy = Field(DeployStrategy.ROLLING)
    rolling_update: RollingUpdateConfig = Field(default_factory=RollingUpdateConfig)
    
    # Autoscaling
    autoscale: AutoScaleConfig = Field(default_factory=AutoScaleConfig)
    
    # Metadata
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    
    # Status (managed by Orka)
    status: AppStatus = Field(AppStatus.PENDING)
    ready_replicas: int = Field(0)
    revision: int = Field(1)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    @property
    def full_name(self) -> str:
        return f"{self.namespace}/{self.name}"

    @property
    def spec_hash(self) -> str:
        """Hash of the deployable spec (used to detect changes)."""
        spec = f"{self.image}:{self.replicas}:{self.env}:{self.command}:{self.args}:{self.ports}"
        return hashlib.sha256(spec.encode()).hexdigest()[:12]


class Instance(BaseModel):
    """
    A running container instance of an App.
    
    This is equivalent to a Kubernetes Pod but simplified to a single container.
    """
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = Field(..., description="Instance name (e.g., myapp-abc12)")
    app_name: str = Field(..., description="Parent app name")
    namespace: str = Field("default")
    
    # Container info
    container_id: str | None = Field(None, description="Docker container ID")
    image: str = Field(...)
    
    # Status
    status: InstanceStatus = Field(InstanceStatus.PENDING)
    restart_count: int = Field(0)
    exit_code: int | None = Field(None)
    
    # Networking
    ip_address: str | None = Field(None)
    ports: list[Port] = Field(default_factory=list)
    
    # Resources (actual usage)
    cpu_usage: float = Field(0.0)
    memory_usage_mb: float = Field(0.0)
    
    # Timestamps
    created_at: datetime = Field(default_factory=datetime.utcnow)
    started_at: datetime | None = Field(None)
    finished_at: datetime | None = Field(None)

    @property
    def full_name(self) -> str:
        return f"{self.namespace}/{self.name}"

    @property
    def is_running(self) -> bool:
        return self.status in (InstanceStatus.RUNNING, InstanceStatus.HEALTHY)


class Service(BaseModel):
    """
    Network service for routing traffic to an App.
    
    Combines Kubernetes Service and Ingress into one concept.
    """
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = Field(..., description="Service name")
    namespace: str = Field("default")
    app_name: str = Field(..., description="Target app to route traffic to")
    
    # Routing
    port: int = Field(..., description="Service port (external)")
    target_port: int = Field(..., description="Container port (internal)")
    protocol: str = Field("tcp")
    service_type: ServiceType = Field(ServiceType.INTERNAL)
    
    # Load balancer
    host: str | None = Field(None, description="Hostname for external access")
    
    # Metadata
    labels: dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Secret(BaseModel):
    """
    Encrypted secret data.
    
    Values are stored encrypted at rest and injected as environment
    variables or mounted as files.
    """
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = Field(..., description="Secret name")
    namespace: str = Field("default")
    data: dict[str, str] = Field(default_factory=dict, description="Key-value secret data")
    labels: dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class Config(BaseModel):
    """
    Configuration data (like Kubernetes ConfigMap).
    
    Non-sensitive configuration that can be injected into containers
    as environment variables or mounted as files.
    """
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = Field(..., description="Config name")
    namespace: str = Field("default")
    data: dict[str, str] = Field(default_factory=dict, description="Key-value config data")
    labels: dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class Volume(BaseModel):
    """
    Persistent storage volume.
    
    Combines PersistentVolume and PersistentVolumeClaim into one resource.
    """
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = Field(..., description="Volume name")
    namespace: str = Field("default")
    size_mb: int = Field(1024, description="Volume size in MB")
    host_path: str | None = Field(None, description="Path on host filesystem")
    driver: str = Field("local", description="Volume driver")
    labels: dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Job(BaseModel):
    """
    One-off or scheduled task.
    
    Combines Kubernetes Job and CronJob into one resource.
    Set `schedule` for recurring jobs.
    """
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = Field(..., description="Job name")
    namespace: str = Field("default")
    image: str = Field(..., description="Container image")
    command: list[str] = Field(default_factory=list)
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    
    # Scheduling
    schedule: str | None = Field(None, description="Cron expression (e.g., '*/5 * * * *')")
    
    # Limits
    timeout_seconds: int = Field(3600, description="Max execution time")
    retries: int = Field(0, description="Number of retry attempts")
    
    # Status
    status: JobStatus = Field(JobStatus.PENDING)
    container_id: str | None = Field(None)
    exit_code: int | None = Field(None)
    last_run: datetime | None = Field(None)
    next_run: datetime | None = Field(None)
    run_count: int = Field(0)
    
    labels: dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Event(BaseModel):
    """System event for audit trail and debugging."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    severity: EventSeverity = Field(EventSeverity.INFO)
    resource_type: str = Field(..., description="Type of resource (app, instance, etc.)")
    resource_name: str = Field(..., description="Name of the resource")
    namespace: str = Field("default")
    message: str = Field(...)
    details: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Manifest (YAML file format)
# ---------------------------------------------------------------------------

class Manifest(BaseModel):
    """
    Schema for YAML manifest files. Users write these to declare desired state.
    
    Example:
        kind: App
        name: my-web-app
        namespace: default
        spec:
          image: nginx:latest
          replicas: 3
          ports:
            - container_port: 80
              expose: true
    """
    kind: str = Field(..., description="Resource kind: App, Service, Secret, Config, Job, Volume, Namespace")
    name: str = Field(..., description="Resource name")
    namespace: str = Field("default")
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    spec: dict[str, Any] = Field(default_factory=dict, description="Resource specification")


# ---------------------------------------------------------------------------
# API Response Models
# ---------------------------------------------------------------------------

class ResourceList(BaseModel):
    """Generic list response."""
    kind: str
    items: list[Any]
    total: int
    namespace: str | None = None


class StatusResponse(BaseModel):
    """Cluster status response."""
    status: str
    version: str
    uptime_seconds: float
    apps: int
    instances: int
    namespaces: int
    services: int
    daemon_pid: int | None = None


class ErrorResponse(BaseModel):
    """Error response."""
    error: str
    detail: str | None = None
    code: int = 400
