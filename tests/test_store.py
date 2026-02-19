"""Tests for the Orka state store."""
import os
import tempfile
import pytest
from orka.store import Store
from orka.models import (
    App, AppStatus, Instance, InstanceStatus, Service, ServiceType,
    Namespace, Secret, Config, Volume, Job, JobStatus,
)


@pytest.fixture
def store(tmp_path):
    """Create a temporary store for testing."""
    db_path = str(tmp_path / "test.db")
    s = Store(db_path)
    s.init()
    return s


# ── Namespace tests ──────────────────────────────────────────

class TestNamespaces:
    def test_default_namespace_exists(self, store):
        ns = store.list_namespaces()
        names = [n.name for n in ns]
        assert "default" in names

    def test_create_namespace(self, store):
        ns = Namespace(name="production", labels={"env": "prod"})
        store.save_namespace(ns)
        result = store.get_namespace("production")
        assert result is not None
        assert result.name == "production"
        assert result.labels["env"] == "prod"

    def test_list_namespaces(self, store):
        store.save_namespace(Namespace(name="staging"))
        store.save_namespace(Namespace(name="production"))
        ns_list = store.list_namespaces()
        names = {n.name for n in ns_list}
        assert "default" in names
        assert "staging" in names
        assert "production" in names

    def test_delete_namespace(self, store):
        store.save_namespace(Namespace(name="temp"))
        store.delete_namespace("temp")
        result = store.get_namespace("temp")
        assert result is None

    def test_cannot_delete_default(self, store):
        with pytest.raises(ValueError):
            store.delete_namespace("default")


# ── App tests ────────────────────────────────────────────────

class TestApps:
    def _make_app(self, name="web", namespace="default", image="nginx:latest", replicas=1):
        return App(
            name=name,
            namespace=namespace,
            image=image,
            replicas=replicas,
        )

    def test_create_app(self, store):
        app = self._make_app()
        store.save_app(app)
        result = store.get_app("web", "default")
        assert result is not None
        assert result.name == "web"
        assert result.image == "nginx:latest"
        assert result.replicas == 1

    def test_create_app_with_ports(self, store):
        from orka.models import Port
        app = self._make_app()
        app.ports = [Port(container_port=80, host_port=8080, expose=True)]
        store.save_app(app)
        result = store.get_app("web", "default")
        assert result is not None
        assert len(result.ports) == 1
        assert result.ports[0].container_port == 80

    def test_list_apps_by_namespace(self, store):
        store.save_app(self._make_app("app1", "default"))
        store.save_namespace(Namespace(name="other"))
        store.save_app(self._make_app("app2", "other"))
        
        default_apps = store.list_apps("default")
        assert len(default_apps) == 1
        assert default_apps[0].name == "app1"
        
        other_apps = store.list_apps("other")
        assert len(other_apps) == 1
        assert other_apps[0].name == "app2"

    def test_list_all_apps(self, store):
        store.save_app(self._make_app("app1", "default"))
        store.save_namespace(Namespace(name="other"))
        store.save_app(self._make_app("app2", "other"))
        all_apps = store.list_apps()
        assert len(all_apps) == 2

    def test_update_app(self, store):
        app = self._make_app()
        store.save_app(app)
        app.replicas = 5
        app.status = AppStatus.RUNNING
        store.save_app(app)
        result = store.get_app("web", "default")
        assert result.replicas == 5
        assert result.status == AppStatus.RUNNING

    def test_delete_app(self, store):
        store.save_app(self._make_app())
        store.delete_app("web", "default")
        result = store.get_app("web", "default")
        assert result is None


# ── Instance tests ───────────────────────────────────────────

class TestInstances:
    def _make_instance(self, name="web-abc12", app="web", namespace="default"):
        return Instance(
            name=name,
            app_name=app,
            namespace=namespace,
            image="nginx:latest",
            status=InstanceStatus.RUNNING,
        )

    def test_create_instance(self, store):
        store.save_app(App(name="web", namespace="default", image="nginx", replicas=1, status=AppStatus.RUNNING))
        inst = self._make_instance()
        store.save_instance(inst)
        result = store.get_instance("web-abc12", "default")
        assert result is not None
        assert result.app_name == "web"

    def test_list_instances_by_app(self, store):
        store.save_app(App(name="web", namespace="default", image="nginx", replicas=2, status=AppStatus.RUNNING))
        store.save_instance(self._make_instance("web-001", "web"))
        store.save_instance(self._make_instance("web-002", "web"))
        
        instances = store.list_instances(app_name="web")
        assert len(instances) == 2

    def test_update_instance(self, store):
        store.save_app(App(name="web", namespace="default", image="nginx", replicas=1, status=AppStatus.RUNNING))
        inst = self._make_instance()
        store.save_instance(inst)
        inst.status = InstanceStatus.FAILED
        store.save_instance(inst)
        result = store.get_instance("web-abc12", "default")
        assert result.status == InstanceStatus.FAILED

    def test_delete_instance(self, store):
        store.save_app(App(name="web", namespace="default", image="nginx", replicas=1, status=AppStatus.RUNNING))
        store.save_instance(self._make_instance())
        store.delete_instance("web-abc12", "default")
        result = store.get_instance("web-abc12", "default")
        assert result is None


# ── Service tests ────────────────────────────────────────────

class TestServices:
    def test_create_service(self, store):
        svc = Service(name="web-svc", namespace="default", app_name="web", port=80, target_port=8080, service_type=ServiceType.NODE_PORT)
        store.save_service(svc)
        result = store.get_service("web-svc", "default")
        assert result is not None
        assert result.port == 80
        assert result.service_type == ServiceType.NODE_PORT

    def test_list_services(self, store):
        store.save_service(Service(name="svc1", namespace="default", app_name="a", port=80, target_port=80))
        store.save_service(Service(name="svc2", namespace="default", app_name="b", port=81, target_port=81))
        svcs = store.list_services("default")
        assert len(svcs) == 2

    def test_delete_service(self, store):
        store.save_service(Service(name="svc1", namespace="default", app_name="a", port=80, target_port=80))
        store.delete_service("svc1", "default")
        assert store.get_service("svc1", "default") is None


# ── Secret tests ─────────────────────────────────────────────

class TestSecrets:
    def test_create_secret(self, store):
        secret = Secret(name="db-creds", namespace="default", data={"password": "secret123"})
        store.save_secret(secret)
        result = store.get_secret("db-creds", "default")
        assert result is not None
        assert result.data["password"] == "secret123"

    def test_list_secrets(self, store):
        store.save_secret(Secret(name="s1", namespace="default", data={"k": "v"}))
        store.save_secret(Secret(name="s2", namespace="default", data={"k": "v"}))
        secrets = store.list_secrets("default")
        assert len(secrets) == 2

    def test_delete_secret(self, store):
        store.save_secret(Secret(name="s1", namespace="default", data={"k": "v"}))
        store.delete_secret("s1", "default")
        assert store.get_secret("s1", "default") is None


# ── Config tests ─────────────────────────────────────────────

class TestConfigs:
    def test_create_config(self, store):
        cfg = Config(name="app-config", namespace="default", data={"LOG_LEVEL": "debug", "PORT": "3000"})
        store.save_config(cfg)
        result = store.get_config("app-config", "default")
        assert result is not None
        assert result.data["LOG_LEVEL"] == "debug"

    def test_list_configs(self, store):
        store.save_config(Config(name="c1", namespace="default", data={"k": "v"}))
        store.save_config(Config(name="c2", namespace="default", data={"k": "v"}))
        configs = store.list_configs("default")
        assert len(configs) == 2

    def test_delete_config(self, store):
        store.save_config(Config(name="c1", namespace="default", data={"k": "v"}))
        store.delete_config("c1", "default")
        assert store.get_config("c1", "default") is None


# ── Volume tests ─────────────────────────────────────────────

class TestVolumes:
    def test_create_volume(self, store):
        vol = Volume(name="data-vol", namespace="default", size_mb=10240, host_path="/data")
        store.save_volume(vol)
        result = store.get_volume("data-vol", "default")
        assert result is not None
        assert result.size_mb == 10240

    def test_delete_volume(self, store):
        store.save_volume(Volume(name="v1", namespace="default"))
        store.delete_volume("v1", "default")
        assert store.get_volume("v1", "default") is None


# ── Job tests ────────────────────────────────────────────────

class TestJobs:
    def test_create_job(self, store):
        job = Job(name="migrate", namespace="default", image="app:latest", command=["python", "migrate.py"])
        store.save_job(job)
        result = store.get_job("migrate", "default")
        assert result is not None
        assert result.image == "app:latest"
        assert result.command == ["python", "migrate.py"]

    def test_create_cron_job(self, store):
        job = Job(name="cleanup", namespace="default", image="busybox", schedule="0 * * * *")
        store.save_job(job)
        result = store.get_job("cleanup", "default")
        assert result is not None
        assert result.schedule == "0 * * * *"

    def test_list_jobs(self, store):
        store.save_job(Job(name="j1", namespace="default", image="busybox"))
        store.save_job(Job(name="j2", namespace="default", image="busybox"))
        jobs = store.list_jobs("default")
        assert len(jobs) == 2

    def test_delete_job(self, store):
        store.save_job(Job(name="j1", namespace="default", image="busybox"))
        store.delete_job("j1", "default")
        assert store.get_job("j1", "default") is None


# ── Event tests ──────────────────────────────────────────────

class TestEvents:
    def test_emit_event(self, store):
        store.emit_event("app", "web", "default", "App web created")
        events = store.list_events()
        assert len(events) >= 1
        found = [e for e in events if e.resource_name == "web" and "created" in e.message]
        assert len(found) >= 1

    def test_event_limit(self, store):
        for i in range(10):
            store.emit_event("app", f"app-{i}", "default", f"App {i}")
        events = store.list_events(limit=5)
        assert len(events) == 5

    def test_event_namespace_filter(self, store):
        store.save_namespace(Namespace(name="prod"))
        store.emit_event("app", "web", "default", "msg")
        store.emit_event("app", "api", "prod", "msg")
        
        default_events = store.list_events(namespace="default")
        prod_events = store.list_events(namespace="prod")
        assert all(e.namespace == "default" for e in default_events)
        assert all(e.namespace == "prod" for e in prod_events)


# ── Stats tests ──────────────────────────────────────────────

class TestStats:
    def test_stats_empty(self, store):
        stats = store.get_stats()
        assert stats["apps"] == 0
        assert stats["instances"] == 0
        assert stats["namespaces"] >= 1  # default

    def test_stats_with_data(self, store):
        store.save_app(App(name="web", namespace="default", image="nginx", replicas=1, status=AppStatus.RUNNING))
        store.save_instance(Instance(name="web-001", app_name="web", namespace="default", image="nginx", status=InstanceStatus.RUNNING))
        store.save_service(Service(name="svc", namespace="default", app_name="web", port=80, target_port=80))
        stats = store.get_stats()
        assert stats["apps"] == 1
        assert stats["instances"] == 1
        assert stats["services"] == 1
