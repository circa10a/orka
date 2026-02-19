"""
Orka State Store — SQLite-backed persistence layer.

All cluster state is stored in a single SQLite database. This replaces
etcd from Kubernetes with something that requires zero configuration.

The store supports both sync and async operations and handles all
serialization/deserialization of Orka resources.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, TypeVar

from orka.models import (
    App,
    Config,
    Event,
    EventSeverity,
    Instance,
    Job,
    Namespace,
    Secret,
    Service,
    Volume,
)

T = TypeVar("T")

# Default data directory
ORKA_HOME = Path(os.environ.get("ORKA_HOME", os.path.expanduser("~/.orka")))
DB_PATH = ORKA_HOME / "orka.db"


def _ensure_home():
    """Create the Orka home directory if it doesn't exist."""
    ORKA_HOME.mkdir(parents=True, exist_ok=True)


class Store:
    """
    Thread-safe SQLite state store for all Orka resources.
    
    Usage:
        store = Store()
        store.init()
        store.save_app(app)
        app = store.get_app("my-app", "default")
        apps = store.list_apps(namespace="default")
    """

    def __init__(self, db_path: str | Path | None = None):
        self.db_path = str(db_path or DB_PATH)
        self._local = threading.local()
        _ensure_home()

    def _get_conn(self) -> sqlite3.Connection:
        """Get a thread-local database connection."""
        if not hasattr(self._local, "conn") or self._local.conn is None:
            self._local.conn = sqlite3.connect(self.db_path)
            self._local.conn.row_factory = sqlite3.Row
            self._local.conn.execute("PRAGMA journal_mode=WAL")
            self._local.conn.execute("PRAGMA foreign_keys=ON")
        return self._local.conn

    @contextmanager
    def _transaction(self):
        """Context manager for database transactions."""
        conn = self._get_conn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def init(self):
        """Initialize the database schema."""
        with self._transaction() as conn:
            conn.executescript(SCHEMA)
            # Ensure default namespace exists
            conn.execute(
                "INSERT OR IGNORE INTO namespaces (name, labels, annotations, created_at) "
                "VALUES (?, ?, ?, ?)",
                ("default", "{}", "{}", datetime.utcnow().isoformat()),
            )

    def close(self):
        """Close the database connection."""
        if hasattr(self._local, "conn") and self._local.conn:
            self._local.conn.close()
            self._local.conn = None

    # -------------------------------------------------------------------
    # Namespaces
    # -------------------------------------------------------------------

    def save_namespace(self, ns: Namespace) -> Namespace:
        with self._transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO namespaces (name, labels, annotations, created_at) "
                "VALUES (?, ?, ?, ?)",
                (ns.name, _json(ns.labels), _json(ns.annotations), ns.created_at.isoformat()),
            )
        self._emit_event(conn, "namespace", ns.name, ns.name, "Namespace created/updated")
        return ns

    def get_namespace(self, name: str) -> Namespace | None:
        row = self._get_conn().execute(
            "SELECT * FROM namespaces WHERE name = ?", (name,)
        ).fetchone()
        return _to_namespace(row) if row else None

    def list_namespaces(self) -> list[Namespace]:
        rows = self._get_conn().execute("SELECT * FROM namespaces ORDER BY name").fetchall()
        return [_to_namespace(r) for r in rows]

    def delete_namespace(self, name: str) -> bool:
        if name == "default":
            raise ValueError("Cannot delete the default namespace")
        with self._transaction() as conn:
            cur = conn.execute("DELETE FROM namespaces WHERE name = ?", (name,))
            if cur.rowcount > 0:
                # Cascade delete all resources in namespace
                for table in ["apps", "instances", "services", "secrets", "configs", "volumes", "jobs"]:
                    conn.execute(f"DELETE FROM {table} WHERE namespace = ?", (name,))
                return True
        return False

    # -------------------------------------------------------------------
    # Apps
    # -------------------------------------------------------------------

    def save_app(self, app: App) -> App:
        app.updated_at = datetime.utcnow()
        with self._transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO apps "
                "(id, name, namespace, data, status, replicas, ready_replicas, revision, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    app.id, app.name, app.namespace, app.model_dump_json(),
                    app.status.value, app.replicas, app.ready_replicas,
                    app.revision, app.created_at.isoformat(), app.updated_at.isoformat(),
                ),
            )
            self._emit_event(conn, "app", app.name, app.namespace, f"App {app.name} saved (status={app.status.value})")
        return app

    def get_app(self, name: str, namespace: str = "default") -> App | None:
        row = self._get_conn().execute(
            "SELECT data FROM apps WHERE name = ? AND namespace = ?", (name, namespace)
        ).fetchone()
        return App.model_validate_json(row["data"]) if row else None

    def list_apps(self, namespace: str | None = None) -> list[App]:
        if namespace:
            rows = self._get_conn().execute(
                "SELECT data FROM apps WHERE namespace = ? ORDER BY name", (namespace,)
            ).fetchall()
        else:
            rows = self._get_conn().execute(
                "SELECT data FROM apps ORDER BY namespace, name"
            ).fetchall()
        return [App.model_validate_json(r["data"]) for r in rows]

    def delete_app(self, name: str, namespace: str = "default") -> bool:
        with self._transaction() as conn:
            cur = conn.execute(
                "DELETE FROM apps WHERE name = ? AND namespace = ?", (name, namespace)
            )
            if cur.rowcount > 0:
                conn.execute(
                    "DELETE FROM instances WHERE app_name = ? AND namespace = ?", (name, namespace)
                )
                self._emit_event(conn, "app", name, namespace, f"App {name} deleted")
                return True
        return False

    # -------------------------------------------------------------------
    # Instances
    # -------------------------------------------------------------------

    def save_instance(self, instance: Instance) -> Instance:
        with self._transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO instances "
                "(id, name, app_name, namespace, container_id, data, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    instance.id, instance.name, instance.app_name, instance.namespace,
                    instance.container_id, instance.model_dump_json(),
                    instance.status.value, instance.created_at.isoformat(),
                ),
            )
        return instance

    def get_instance(self, name: str, namespace: str = "default") -> Instance | None:
        row = self._get_conn().execute(
            "SELECT data FROM instances WHERE name = ? AND namespace = ?", (name, namespace)
        ).fetchone()
        return Instance.model_validate_json(row["data"]) if row else None

    def get_instance_by_container_id(self, container_id: str) -> Instance | None:
        row = self._get_conn().execute(
            "SELECT data FROM instances WHERE container_id = ?", (container_id,)
        ).fetchone()
        return Instance.model_validate_json(row["data"]) if row else None

    def list_instances(self, app_name: str | None = None, namespace: str | None = None) -> list[Instance]:
        query = "SELECT data FROM instances WHERE 1=1"
        params: list[Any] = []
        if app_name:
            query += " AND app_name = ?"
            params.append(app_name)
        if namespace:
            query += " AND namespace = ?"
            params.append(namespace)
        query += " ORDER BY name"
        rows = self._get_conn().execute(query, params).fetchall()
        return [Instance.model_validate_json(r["data"]) for r in rows]

    def delete_instance(self, name: str, namespace: str = "default") -> bool:
        with self._transaction() as conn:
            cur = conn.execute(
                "DELETE FROM instances WHERE name = ? AND namespace = ?", (name, namespace)
            )
            return cur.rowcount > 0

    def delete_instances_for_app(self, app_name: str, namespace: str = "default") -> int:
        with self._transaction() as conn:
            cur = conn.execute(
                "DELETE FROM instances WHERE app_name = ? AND namespace = ?", (app_name, namespace)
            )
            return cur.rowcount

    # -------------------------------------------------------------------
    # Services
    # -------------------------------------------------------------------

    def save_service(self, svc: Service) -> Service:
        with self._transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO services "
                "(id, name, namespace, app_name, data, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (svc.id, svc.name, svc.namespace, svc.app_name,
                 svc.model_dump_json(), svc.created_at.isoformat()),
            )
            self._emit_event(conn, "service", svc.name, svc.namespace, f"Service {svc.name} saved")
        return svc

    def get_service(self, name: str, namespace: str = "default") -> Service | None:
        row = self._get_conn().execute(
            "SELECT data FROM services WHERE name = ? AND namespace = ?", (name, namespace)
        ).fetchone()
        return Service.model_validate_json(row["data"]) if row else None

    def list_services(self, namespace: str | None = None) -> list[Service]:
        if namespace:
            rows = self._get_conn().execute(
                "SELECT data FROM services WHERE namespace = ? ORDER BY name", (namespace,)
            ).fetchall()
        else:
            rows = self._get_conn().execute("SELECT data FROM services ORDER BY namespace, name").fetchall()
        return [Service.model_validate_json(r["data"]) for r in rows]

    def delete_service(self, name: str, namespace: str = "default") -> bool:
        with self._transaction() as conn:
            cur = conn.execute(
                "DELETE FROM services WHERE name = ? AND namespace = ?", (name, namespace)
            )
            if cur.rowcount > 0:
                self._emit_event(conn, "service", name, namespace, f"Service {name} deleted")
                return True
        return False

    # -------------------------------------------------------------------
    # Secrets
    # -------------------------------------------------------------------

    def save_secret(self, secret: Secret) -> Secret:
        secret.updated_at = datetime.utcnow()
        with self._transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO secrets "
                "(id, name, namespace, data, labels, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    secret.id, secret.name, secret.namespace,
                    _json(secret.data), _json(secret.labels),
                    secret.created_at.isoformat(), secret.updated_at.isoformat(),
                ),
            )
        return secret

    def get_secret(self, name: str, namespace: str = "default") -> Secret | None:
        row = self._get_conn().execute(
            "SELECT * FROM secrets WHERE name = ? AND namespace = ?", (name, namespace)
        ).fetchone()
        return _to_secret(row) if row else None

    def list_secrets(self, namespace: str | None = None) -> list[Secret]:
        if namespace:
            rows = self._get_conn().execute(
                "SELECT * FROM secrets WHERE namespace = ? ORDER BY name", (namespace,)
            ).fetchall()
        else:
            rows = self._get_conn().execute("SELECT * FROM secrets ORDER BY namespace, name").fetchall()
        return [_to_secret(r) for r in rows]

    def delete_secret(self, name: str, namespace: str = "default") -> bool:
        with self._transaction() as conn:
            cur = conn.execute("DELETE FROM secrets WHERE name = ? AND namespace = ?", (name, namespace))
            return cur.rowcount > 0

    # -------------------------------------------------------------------
    # Configs
    # -------------------------------------------------------------------

    def save_config(self, config: Config) -> Config:
        config.updated_at = datetime.utcnow()
        with self._transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO configs "
                "(id, name, namespace, data, labels, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    config.id, config.name, config.namespace,
                    _json(config.data), _json(config.labels),
                    config.created_at.isoformat(), config.updated_at.isoformat(),
                ),
            )
        return config

    def get_config(self, name: str, namespace: str = "default") -> Config | None:
        row = self._get_conn().execute(
            "SELECT * FROM configs WHERE name = ? AND namespace = ?", (name, namespace)
        ).fetchone()
        return _to_config(row) if row else None

    def list_configs(self, namespace: str | None = None) -> list[Config]:
        if namespace:
            rows = self._get_conn().execute(
                "SELECT * FROM configs WHERE namespace = ? ORDER BY name", (namespace,)
            ).fetchall()
        else:
            rows = self._get_conn().execute("SELECT * FROM configs ORDER BY namespace, name").fetchall()
        return [_to_config(r) for r in rows]

    def delete_config(self, name: str, namespace: str = "default") -> bool:
        with self._transaction() as conn:
            cur = conn.execute("DELETE FROM configs WHERE name = ? AND namespace = ?", (name, namespace))
            return cur.rowcount > 0

    # -------------------------------------------------------------------
    # Volumes
    # -------------------------------------------------------------------

    def save_volume(self, vol: Volume) -> Volume:
        with self._transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO volumes "
                "(id, name, namespace, data, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (vol.id, vol.name, vol.namespace, vol.model_dump_json(), vol.created_at.isoformat()),
            )
        return vol

    def get_volume(self, name: str, namespace: str = "default") -> Volume | None:
        row = self._get_conn().execute(
            "SELECT data FROM volumes WHERE name = ? AND namespace = ?", (name, namespace)
        ).fetchone()
        return Volume.model_validate_json(row["data"]) if row else None

    def list_volumes(self, namespace: str | None = None) -> list[Volume]:
        if namespace:
            rows = self._get_conn().execute(
                "SELECT data FROM volumes WHERE namespace = ? ORDER BY name", (namespace,)
            ).fetchall()
        else:
            rows = self._get_conn().execute("SELECT data FROM volumes ORDER BY namespace, name").fetchall()
        return [Volume.model_validate_json(r["data"]) for r in rows]

    def delete_volume(self, name: str, namespace: str = "default") -> bool:
        with self._transaction() as conn:
            cur = conn.execute("DELETE FROM volumes WHERE name = ? AND namespace = ?", (name, namespace))
            return cur.rowcount > 0

    # -------------------------------------------------------------------
    # Jobs
    # -------------------------------------------------------------------

    def save_job(self, job: Job) -> Job:
        with self._transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO jobs "
                "(id, name, namespace, data, status, schedule, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    job.id, job.name, job.namespace, job.model_dump_json(),
                    job.status.value, job.schedule, job.created_at.isoformat(),
                ),
            )
        return job

    def get_job(self, name: str, namespace: str = "default") -> Job | None:
        row = self._get_conn().execute(
            "SELECT data FROM jobs WHERE name = ? AND namespace = ?", (name, namespace)
        ).fetchone()
        return Job.model_validate_json(row["data"]) if row else None

    def list_jobs(self, namespace: str | None = None) -> list[Job]:
        if namespace:
            rows = self._get_conn().execute(
                "SELECT data FROM jobs WHERE namespace = ? ORDER BY name", (namespace,)
            ).fetchall()
        else:
            rows = self._get_conn().execute("SELECT data FROM jobs ORDER BY namespace, name").fetchall()
        return [Job.model_validate_json(r["data"]) for r in rows]

    def delete_job(self, name: str, namespace: str = "default") -> bool:
        with self._transaction() as conn:
            cur = conn.execute("DELETE FROM jobs WHERE name = ? AND namespace = ?", (name, namespace))
            return cur.rowcount > 0

    # -------------------------------------------------------------------
    # Events
    # -------------------------------------------------------------------

    def _emit_event(self, conn: sqlite3.Connection, resource_type: str, resource_name: str,
                    namespace: str, message: str, severity: str = "info",
                    details: dict | None = None):
        event = Event(
            resource_type=resource_type,
            resource_name=resource_name,
            namespace=namespace,
            message=message,
            severity=EventSeverity(severity),
            details=details or {},
        )
        conn.execute(
            "INSERT INTO events (id, timestamp, severity, resource_type, resource_name, namespace, message, details) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                event.id, event.timestamp.isoformat(), event.severity.value,
                event.resource_type, event.resource_name, event.namespace,
                event.message, _json(event.details),
            ),
        )

    def emit_event(self, resource_type: str, resource_name: str, namespace: str,
                   message: str, severity: str = "info", details: dict | None = None):
        with self._transaction() as conn:
            self._emit_event(conn, resource_type, resource_name, namespace,
                             message, severity, details)

    def list_events(self, namespace: str | None = None, resource_type: str | None = None,
                    resource_name: str | None = None, limit: int = 100) -> list[Event]:
        query = "SELECT * FROM events WHERE 1=1"
        params: list[Any] = []
        if namespace:
            query += " AND namespace = ?"
            params.append(namespace)
        if resource_type:
            query += " AND resource_type = ?"
            params.append(resource_type)
        if resource_name:
            query += " AND resource_name = ?"
            params.append(resource_name)
        query += " ORDER BY timestamp DESC LIMIT ?"
        params.append(limit)
        rows = self._get_conn().execute(query, params).fetchall()
        return [_to_event(r) for r in rows]

    # -------------------------------------------------------------------
    # Daemon state
    # -------------------------------------------------------------------

    def save_daemon_state(self, pid: int, started_at: datetime):
        with self._transaction() as conn:
            conn.execute("DELETE FROM daemon_state")
            conn.execute(
                "INSERT INTO daemon_state (pid, started_at) VALUES (?, ?)",
                (pid, started_at.isoformat()),
            )

    def get_daemon_state(self) -> dict | None:
        row = self._get_conn().execute("SELECT * FROM daemon_state").fetchone()
        if row:
            return {"pid": row["pid"], "started_at": row["started_at"]}
        return None

    def clear_daemon_state(self):
        with self._transaction() as conn:
            conn.execute("DELETE FROM daemon_state")

    # -------------------------------------------------------------------
    # Stats
    # -------------------------------------------------------------------

    def get_stats(self) -> dict:
        conn = self._get_conn()
        return {
            "apps": conn.execute("SELECT COUNT(*) FROM apps").fetchone()[0],
            "instances": conn.execute("SELECT COUNT(*) FROM instances").fetchone()[0],
            "services": conn.execute("SELECT COUNT(*) FROM services").fetchone()[0],
            "namespaces": conn.execute("SELECT COUNT(*) FROM namespaces").fetchone()[0],
            "secrets": conn.execute("SELECT COUNT(*) FROM secrets").fetchone()[0],
            "configs": conn.execute("SELECT COUNT(*) FROM configs").fetchone()[0],
            "volumes": conn.execute("SELECT COUNT(*) FROM volumes").fetchone()[0],
            "jobs": conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],
            "events": conn.execute("SELECT COUNT(*) FROM events").fetchone()[0],
            "running_instances": conn.execute(
                "SELECT COUNT(*) FROM instances WHERE status IN ('running', 'healthy')"
            ).fetchone()[0],
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _json(obj: Any) -> str:
    return json.dumps(obj, default=str)


def _to_namespace(row: sqlite3.Row) -> Namespace:
    return Namespace(
        name=row["name"],
        labels=json.loads(row["labels"]),
        annotations=json.loads(row["annotations"]),
        created_at=datetime.fromisoformat(row["created_at"]),
    )


def _to_secret(row: sqlite3.Row) -> Secret:
    return Secret(
        id=row["id"],
        name=row["name"],
        namespace=row["namespace"],
        data=json.loads(row["data"]),
        labels=json.loads(row["labels"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


def _to_config(row: sqlite3.Row) -> Config:
    return Config(
        id=row["id"],
        name=row["name"],
        namespace=row["namespace"],
        data=json.loads(row["data"]),
        labels=json.loads(row["labels"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


def _to_event(row: sqlite3.Row) -> Event:
    return Event(
        id=row["id"],
        timestamp=datetime.fromisoformat(row["timestamp"]),
        severity=EventSeverity(row["severity"]),
        resource_type=row["resource_type"],
        resource_name=row["resource_name"],
        namespace=row["namespace"],
        message=row["message"],
        details=json.loads(row["details"]),
    )


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS namespaces (
    name TEXT PRIMARY KEY,
    labels TEXT NOT NULL DEFAULT '{}',
    annotations TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS apps (
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    namespace TEXT NOT NULL DEFAULT 'default',
    data TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    replicas INTEGER NOT NULL DEFAULT 1,
    ready_replicas INTEGER NOT NULL DEFAULT 0,
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (name, namespace)
);

CREATE TABLE IF NOT EXISTS instances (
    id TEXT NOT NULL,
    name TEXT PRIMARY KEY,
    app_name TEXT NOT NULL,
    namespace TEXT NOT NULL DEFAULT 'default',
    container_id TEXT,
    data TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS services (
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    namespace TEXT NOT NULL DEFAULT 'default',
    app_name TEXT NOT NULL,
    data TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (name, namespace)
);

CREATE TABLE IF NOT EXISTS secrets (
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    namespace TEXT NOT NULL DEFAULT 'default',
    data TEXT NOT NULL,
    labels TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (name, namespace)
);

CREATE TABLE IF NOT EXISTS configs (
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    namespace TEXT NOT NULL DEFAULT 'default',
    data TEXT NOT NULL,
    labels TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (name, namespace)
);

CREATE TABLE IF NOT EXISTS volumes (
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    namespace TEXT NOT NULL DEFAULT 'default',
    data TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (name, namespace)
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    namespace TEXT NOT NULL DEFAULT 'default',
    data TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    schedule TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (name, namespace)
);

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'info',
    resource_type TEXT NOT NULL,
    resource_name TEXT NOT NULL,
    namespace TEXT NOT NULL DEFAULT 'default',
    message TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS daemon_state (
    pid INTEGER NOT NULL,
    started_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_instances_app ON instances(app_name, namespace);
CREATE INDEX IF NOT EXISTS idx_instances_status ON instances(status);
CREATE INDEX IF NOT EXISTS idx_events_timestamp ON events(timestamp);
CREATE INDEX IF NOT EXISTS idx_events_resource ON events(resource_type, resource_name);
CREATE INDEX IF NOT EXISTS idx_apps_status ON apps(status);
CREATE INDEX IF NOT EXISTS idx_apps_namespace ON apps(namespace);
"""
