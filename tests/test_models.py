"""Tests for Orka data models."""
import pytest
from orka.models import (
    App, AppStatus, Instance, InstanceStatus, Service, ServiceType,
    Namespace, Secret, Config, Volume, Job, JobStatus, Event, EventSeverity,
    Port, HealthCheck, Resources, EnvVar, VolumeMount, RollingUpdateConfig,
    AutoScaleConfig, DeployStrategy, RestartPolicy, Manifest,
)


class TestPort:
    def test_defaults(self):
        p = Port(container_port=80)
        assert p.host_port is None
        assert p.protocol == "tcp"
        assert p.expose is False

    def test_full(self):
        p = Port(container_port=80, host_port=8080, protocol="udp", expose=True)
        assert p.host_port == 8080
        assert p.protocol == "udp"
        assert p.expose is True


class TestHealthCheck:
    def test_defaults(self):
        h = HealthCheck(http_path="/health", http_port=3000)
        assert h.interval_seconds == 30
        assert h.timeout_seconds == 5
        assert h.retries == 3
        assert h.initial_delay_seconds == 10

    def test_command_check(self):
        h = HealthCheck(command=["curl", "localhost:3000"])
        assert h.http_path is None
        assert h.command == ["curl", "localhost:3000"]


class TestResources:
    def test_defaults(self):
        r = Resources()
        assert r.cpu_cores == 0.0
        assert r.memory_mb == 0

    def test_values(self):
        r = Resources(cpu_cores=0.5, memory_mb=256)
        assert r.cpu_cores == 0.5
        assert r.memory_mb == 256


class TestApp:
    def test_minimal(self):
        app = App(name="web", namespace="default", image="nginx:latest")
        assert app.name == "web"
        assert app.status == AppStatus.PENDING
        assert app.command is None
        assert app.ports == []
        assert app.env == {}
        assert app.labels == {}
        assert app.replicas == 1

    def test_full(self):
        app = App(
            name="api",
            namespace="production",
            image="node:20-alpine",
            replicas=3,
            status=AppStatus.RUNNING,
            command=["node", "server.js"],
            ports=[Port(container_port=3000, expose=True)],
            env={"NODE_ENV": "production"},
            resources=Resources(cpu_cores=1.0, memory_mb=512),
            health=HealthCheck(http_path="/health", http_port=3000),
            strategy=DeployStrategy.ROLLING,
            rolling_update=RollingUpdateConfig(max_surge=2, max_unavailable=1),
            autoscale=AutoScaleConfig(enabled=True, min_replicas=3, max_replicas=15),
            labels={"team": "backend"},
            restart_policy=RestartPolicy.ON_FAILURE,
        )
        assert app.replicas == 3
        assert app.health.http_path == "/health"
        assert app.autoscale.enabled is True
        assert app.rolling_update.max_surge == 2
        assert app.strategy == DeployStrategy.ROLLING

    def test_serialization(self):
        app = App(name="web", namespace="default", image="nginx")
        data = app.model_dump()
        assert data["name"] == "web"
        assert data["status"] == "pending"
        # Round-trip
        app2 = App(**data)
        assert app2.name == app.name

    def test_spec_hash(self):
        app1 = App(name="web", image="nginx:latest")
        app2 = App(name="web", image="nginx:latest")
        app3 = App(name="web", image="nginx:1.25")
        assert app1.spec_hash == app2.spec_hash
        assert app1.spec_hash != app3.spec_hash

    def test_full_name(self):
        app = App(name="web", namespace="production", image="nginx")
        assert app.full_name == "production/web"


class TestInstance:
    def test_defaults(self):
        inst = Instance(name="web-abc", app_name="web", namespace="default", image="nginx")
        assert inst.container_id is None
        assert inst.ip_address is None
        assert inst.status == InstanceStatus.PENDING
        assert inst.restart_count == 0
        assert inst.cpu_usage == 0.0
        assert inst.memory_usage_mb == 0.0

    def test_is_running(self):
        inst = Instance(name="web-abc", app_name="web", image="nginx", status=InstanceStatus.RUNNING)
        assert inst.is_running is True

        inst2 = Instance(name="web-abc", app_name="web", image="nginx", status=InstanceStatus.FAILED)
        assert inst2.is_running is False


class TestService:
    def test_defaults(self):
        svc = Service(name="web-svc", namespace="default", app_name="web", port=80, target_port=8080)
        assert svc.service_type == ServiceType.INTERNAL

    def test_nodeport(self):
        svc = Service(name="web-svc", app_name="web", port=80, target_port=3000, service_type=ServiceType.NODE_PORT)
        assert svc.service_type == ServiceType.NODE_PORT


class TestAutoScaleConfig:
    def test_defaults(self):
        asc = AutoScaleConfig()
        assert asc.enabled is False
        assert asc.min_replicas == 1
        assert asc.max_replicas == 10
        assert asc.cpu_threshold_percent == 80
        assert asc.memory_threshold_percent == 80
        assert asc.cooldown_seconds == 60


class TestManifest:
    def test_app_manifest(self):
        m = Manifest(
            kind="App",
            name="web",
            namespace="default",
            spec={"image": "nginx:latest", "replicas": 3},
        )
        assert m.kind == "App"
        assert m.spec["replicas"] == 3

    def test_service_manifest(self):
        m = Manifest(
            kind="Service",
            name="web-svc",
            spec={"app_name": "web", "port": 80, "service_type": "nodeport"},
        )
        assert m.namespace == "default"


class TestEvent:
    def test_creation(self):
        e = Event(resource_type="app", resource_name="web", namespace="default", message="App created")
        assert e.severity == EventSeverity.INFO

    def test_with_details(self):
        e = Event(
            resource_type="instance", resource_name="web-abc",
            message="Health check failed",
            severity=EventSeverity.WARNING,
            details={"status_code": 503},
        )
        assert e.details["status_code"] == 503


class TestEnums:
    def test_app_status_values(self):
        assert AppStatus.PENDING == "pending"
        assert AppStatus.RUNNING == "running"
        assert AppStatus.FAILED == "failed"

    def test_instance_status_values(self):
        assert InstanceStatus.PENDING == "pending"
        assert InstanceStatus.RUNNING == "running"
        assert InstanceStatus.FAILED == "failed"

    def test_service_type_values(self):
        assert ServiceType.INTERNAL == "internal"
        assert ServiceType.NODE_PORT == "nodeport"
