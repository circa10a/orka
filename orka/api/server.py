"""
Orka REST API Server — FastAPI-powered API.

This provides the HTTP API that the CLI, Web Dashboard, and external
integrations use to interact with Orka. It auto-generates OpenAPI/Swagger
docs at /docs.

The API follows RESTful conventions with a clean, intuitive design.
All endpoints are under /api/v1/.
"""

from __future__ import annotations

import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from orka import __version__
from orka.controller import Controller
from orka.engine import Engine
from orka.models import (
    App,
    AppStatus,
    Config,
    Job,
    Namespace,
    Secret,
    Service,
    Volume,
)
from orka.runtime import ContainerRuntime
from orka.store import Store

logger = logging.getLogger("orka.api")

# Singleton instances (initialized during startup)
_engine: Engine | None = None
_controller: Controller | None = None


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("Engine not initialized")
    return _engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown lifecycle."""
    global _engine, _controller
    
    logger.info("Starting Orka API server...")
    
    store = Store()
    runtime = ContainerRuntime()
    _engine = Engine(store=store, runtime=runtime)
    _engine.start()
    
    _controller = Controller(_engine)
    _controller.start()
    
    # Save daemon PID
    store.save_daemon_state(pid=os.getpid(), started_at=datetime.utcnow())
    
    logger.info("Orka API server ready.")
    yield
    
    logger.info("Shutting down Orka API server...")
    if _controller:
        _controller.stop()
    if _engine:
        _engine.stop()


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="Orka API",
        description=(
            "Container orchestration for humans. "
            "Orka is a functional Kubernetes alternative that's simple, "
            "powerful, and a pleasure to use."
        ),
        version=__version__,
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    # CORS — allow everything for development
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Request timing middleware
    @app.middleware("http")
    async def timing_middleware(request: Request, call_next):
        start = time.time()
        response = await call_next(request)
        duration = time.time() - start
        response.headers["X-Response-Time"] = f"{duration:.3f}s"
        return response

    # Mount static files for web dashboard
    ui_dir = Path(__file__).parent.parent / "ui"
    static_dir = ui_dir / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    # Register all routes
    _register_routes(app)

    return app


# ---------------------------------------------------------------------------
# Request/Response schemas
# ---------------------------------------------------------------------------

class ApplyRequest(BaseModel):
    manifest: str

class ScaleRequest(BaseModel):
    replicas: int

class QuickDeployRequest(BaseModel):
    name: str
    image: str
    namespace: str = "default"
    replicas: int = 1
    ports: list[int] = []
    env: dict[str, str] = {}

class ExecRequest(BaseModel):
    command: list[str]
    instance: str | None = None

class SecretData(BaseModel):
    data: dict[str, str]
    labels: dict[str, str] = {}

class ConfigData(BaseModel):
    data: dict[str, str]
    labels: dict[str, str] = {}

class NamespaceData(BaseModel):
    labels: dict[str, str] = {}
    annotations: dict[str, str] = {}


# ---------------------------------------------------------------------------
# Route registration
# ---------------------------------------------------------------------------

def _register_routes(app: FastAPI):
    """Register all API routes."""

    # ---------------------------------------------------------------
    # Health & Status
    # ---------------------------------------------------------------

    @app.get("/api/v1/status", tags=["System"])
    async def get_status():
        """Get cluster status and health."""
        engine = get_engine()
        return engine.get_cluster_status()

    @app.get("/api/v1/health", tags=["System"])
    async def health_check():
        """Simple health check endpoint."""
        return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}

    @app.get("/api/v1/version", tags=["System"])
    async def get_version():
        """Get Orka version info."""
        return {"version": __version__, "name": "Orka"}

    @app.get("/api/v1/stats", tags=["System"])
    async def get_stats():
        """Get cluster statistics."""
        engine = get_engine()
        return engine.store.get_stats()

    @app.get("/api/v1/resources", tags=["System"])
    async def get_resources():
        """Get resource usage across all instances."""
        engine = get_engine()
        return engine.get_resource_stats()

    # ---------------------------------------------------------------
    # Apply (declarative)
    # ---------------------------------------------------------------

    @app.post("/api/v1/apply", tags=["Declarative"])
    async def apply_manifest(req: ApplyRequest):
        """
        Apply a YAML manifest (create or update resources).
        
        Supports multi-document YAML (separated by ---).
        This is the primary declarative interface.
        """
        engine = get_engine()
        results = engine.apply_manifest(req.manifest)
        
        errors = [r for r in results if r.get("status") == "error"]
        if errors:
            return JSONResponse(
                status_code=207,
                content={"results": results, "errors": len(errors)},
            )
        return {"results": results}

    # ---------------------------------------------------------------
    # Apps
    # ---------------------------------------------------------------

    @app.get("/api/v1/apps", tags=["Apps"])
    async def list_apps(namespace: str | None = Query(None)):
        """List all apps, optionally filtered by namespace."""
        engine = get_engine()
        apps = engine.store.list_apps(namespace=namespace)
        return {
            "kind": "AppList",
            "items": [a.model_dump() for a in apps],
            "total": len(apps),
        }

    @app.get("/api/v1/apps/{namespace}/{name}", tags=["Apps"])
    async def get_app(name: str, namespace: str = "default"):
        """Get a specific app by name and namespace."""
        engine = get_engine()
        app = engine.store.get_app(name, namespace)
        if not app:
            raise HTTPException(404, f"App {namespace}/{name} not found")
        
        instances = engine.store.list_instances(app_name=name, namespace=namespace)
        return {
            "app": app.model_dump(),
            "instances": [i.model_dump() for i in instances],
        }

    @app.post("/api/v1/apps", tags=["Apps"])
    async def quick_deploy(req: QuickDeployRequest):
        """
        Quick imperative deployment.
        
        Deploy a container image with minimal configuration.
        Perfect for quick prototyping or simple services.
        """
        engine = get_engine()
        app = engine.quick_deploy(
            name=req.name,
            image=req.image,
            namespace=req.namespace,
            replicas=req.replicas,
            ports=req.ports,
            env=req.env,
        )
        return {"status": "ok", "app": app.model_dump()}

    @app.put("/api/v1/apps/{namespace}/{name}/scale", tags=["Apps"])
    async def scale_app(name: str, namespace: str, req: ScaleRequest):
        """Scale an app to a specific number of replicas."""
        engine = get_engine()
        try:
            app = engine.scale_app(name, namespace, req.replicas)
            return {"status": "ok", "app": app.model_dump()}
        except ValueError as e:
            raise HTTPException(404, str(e))

    @app.post("/api/v1/apps/{namespace}/{name}/restart", tags=["Apps"])
    async def restart_app(name: str, namespace: str):
        """Restart all instances of an app."""
        engine = get_engine()
        try:
            app = engine.restart_app(name, namespace)
            return {"status": "ok", "app": app.model_dump()}
        except ValueError as e:
            raise HTTPException(404, str(e))

    @app.delete("/api/v1/apps/{namespace}/{name}", tags=["Apps"])
    async def delete_app(name: str, namespace: str = "default"):
        """Delete an app and all its instances."""
        engine = get_engine()
        if engine.delete_app(name, namespace):
            return {"status": "ok", "message": f"App {namespace}/{name} deleted"}
        raise HTTPException(404, f"App {namespace}/{name} not found")

    @app.get("/api/v1/apps/{namespace}/{name}/logs", tags=["Apps"])
    async def get_app_logs(name: str, namespace: str,
                           tail: int = Query(100),
                           instance: str | None = Query(None)):
        """Get logs for an app (all instances or a specific one)."""
        engine = get_engine()
        logs = engine.get_app_logs(name, namespace, tail=tail, instance_name=instance)
        return {"logs": logs}

    @app.post("/api/v1/apps/{namespace}/{name}/exec", tags=["Apps"])
    async def exec_in_app(name: str, namespace: str, req: ExecRequest):
        """Execute a command inside an app instance."""
        engine = get_engine()
        try:
            exit_code, output = engine.exec_in_app(
                name, namespace, req.command, instance_name=req.instance
            )
            return {"exit_code": exit_code, "output": output}
        except ValueError as e:
            raise HTTPException(404, str(e))

    # ---------------------------------------------------------------
    # Instances
    # ---------------------------------------------------------------

    @app.get("/api/v1/instances", tags=["Instances"])
    async def list_instances(
        namespace: str | None = Query(None),
        app: str | None = Query(None),
    ):
        """List all container instances."""
        engine = get_engine()
        instances = engine.store.list_instances(app_name=app, namespace=namespace)
        return {
            "kind": "InstanceList",
            "items": [i.model_dump() for i in instances],
            "total": len(instances),
        }

    @app.get("/api/v1/instances/{namespace}/{name}", tags=["Instances"])
    async def get_instance(name: str, namespace: str = "default"):
        """Get a specific instance."""
        engine = get_engine()
        inst = engine.store.get_instance(name, namespace)
        if not inst:
            raise HTTPException(404, f"Instance {namespace}/{name} not found")
        
        # Include live stats if running
        stats = None
        if inst.container_id and inst.is_running:
            stats = engine.runtime.get_stats(inst.container_id)
        
        return {"instance": inst.model_dump(), "stats": stats}

    # ---------------------------------------------------------------
    # Services
    # ---------------------------------------------------------------

    @app.get("/api/v1/services", tags=["Services"])
    async def list_services(namespace: str | None = Query(None)):
        """List all services."""
        engine = get_engine()
        services = engine.store.list_services(namespace=namespace)
        return {
            "kind": "ServiceList",
            "items": [s.model_dump() for s in services],
            "total": len(services),
        }

    @app.get("/api/v1/services/{namespace}/{name}", tags=["Services"])
    async def get_service(name: str, namespace: str = "default"):
        """Get a specific service."""
        engine = get_engine()
        svc = engine.store.get_service(name, namespace)
        if not svc:
            raise HTTPException(404, f"Service {namespace}/{name} not found")
        return svc.model_dump()

    @app.delete("/api/v1/services/{namespace}/{name}", tags=["Services"])
    async def delete_service(name: str, namespace: str = "default"):
        """Delete a service."""
        engine = get_engine()
        if engine.store.delete_service(name, namespace):
            return {"status": "ok", "message": f"Service {namespace}/{name} deleted"}
        raise HTTPException(404, f"Service {namespace}/{name} not found")

    # ---------------------------------------------------------------
    # Namespaces
    # ---------------------------------------------------------------

    @app.get("/api/v1/namespaces", tags=["Namespaces"])
    async def list_namespaces():
        """List all namespaces."""
        engine = get_engine()
        namespaces = engine.store.list_namespaces()
        return {
            "kind": "NamespaceList",
            "items": [n.model_dump() for n in namespaces],
            "total": len(namespaces),
        }

    @app.post("/api/v1/namespaces/{name}", tags=["Namespaces"])
    async def create_namespace(name: str, body: NamespaceData | None = None):
        """Create a namespace."""
        engine = get_engine()
        ns = Namespace(
            name=name,
            labels=body.labels if body else {},
            annotations=body.annotations if body else {},
        )
        engine.store.save_namespace(ns)
        return {"status": "ok", "namespace": ns.model_dump()}

    @app.delete("/api/v1/namespaces/{name}", tags=["Namespaces"])
    async def delete_namespace(name: str):
        """Delete a namespace and all its resources."""
        engine = get_engine()
        try:
            if engine.store.delete_namespace(name):
                return {"status": "ok", "message": f"Namespace {name} deleted"}
            raise HTTPException(404, f"Namespace {name} not found")
        except ValueError as e:
            raise HTTPException(400, str(e))

    # ---------------------------------------------------------------
    # Secrets
    # ---------------------------------------------------------------

    @app.get("/api/v1/secrets", tags=["Secrets"])
    async def list_secrets(namespace: str | None = Query(None)):
        """List all secrets (values are redacted)."""
        engine = get_engine()
        secrets = engine.store.list_secrets(namespace=namespace)
        # Redact values
        items = []
        for s in secrets:
            d = s.model_dump()
            d["data"] = {k: "***" for k in s.data}
            items.append(d)
        return {"kind": "SecretList", "items": items, "total": len(items)}

    @app.get("/api/v1/secrets/{namespace}/{name}", tags=["Secrets"])
    async def get_secret(name: str, namespace: str = "default"):
        """Get a secret (values redacted unless ?reveal=true)."""
        engine = get_engine()
        secret = engine.store.get_secret(name, namespace)
        if not secret:
            raise HTTPException(404, f"Secret {namespace}/{name} not found")
        d = secret.model_dump()
        d["data"] = {k: "***" for k in secret.data}
        return d

    @app.post("/api/v1/secrets/{namespace}/{name}", tags=["Secrets"])
    async def create_secret(name: str, namespace: str, body: SecretData):
        """Create or update a secret."""
        engine = get_engine()
        engine._ensure_namespace(namespace)
        existing = engine.store.get_secret(name, namespace)
        if existing:
            existing.data = {**existing.data, **body.data}
            existing.labels = {**existing.labels, **body.labels}
            engine.store.save_secret(existing)
            return {"status": "ok", "action": "updated"}
        secret = Secret(name=name, namespace=namespace, data=body.data, labels=body.labels)
        engine.store.save_secret(secret)
        return {"status": "ok", "action": "created"}

    @app.delete("/api/v1/secrets/{namespace}/{name}", tags=["Secrets"])
    async def delete_secret(name: str, namespace: str = "default"):
        """Delete a secret."""
        engine = get_engine()
        if engine.store.delete_secret(name, namespace):
            return {"status": "ok", "message": f"Secret {namespace}/{name} deleted"}
        raise HTTPException(404, f"Secret {namespace}/{name} not found")

    # ---------------------------------------------------------------
    # Configs
    # ---------------------------------------------------------------

    @app.get("/api/v1/configs", tags=["Configs"])
    async def list_configs(namespace: str | None = Query(None)):
        """List all configs."""
        engine = get_engine()
        configs = engine.store.list_configs(namespace=namespace)
        return {
            "kind": "ConfigList",
            "items": [c.model_dump() for c in configs],
            "total": len(configs),
        }

    @app.get("/api/v1/configs/{namespace}/{name}", tags=["Configs"])
    async def get_config(name: str, namespace: str = "default"):
        """Get a specific config."""
        engine = get_engine()
        config = engine.store.get_config(name, namespace)
        if not config:
            raise HTTPException(404, f"Config {namespace}/{name} not found")
        return config.model_dump()

    @app.post("/api/v1/configs/{namespace}/{name}", tags=["Configs"])
    async def create_config(name: str, namespace: str, body: ConfigData):
        """Create or update a config."""
        engine = get_engine()
        engine._ensure_namespace(namespace)
        existing = engine.store.get_config(name, namespace)
        if existing:
            existing.data = {**existing.data, **body.data}
            existing.labels = {**existing.labels, **body.labels}
            engine.store.save_config(existing)
            return {"status": "ok", "action": "updated"}
        config = Config(name=name, namespace=namespace, data=body.data, labels=body.labels)
        engine.store.save_config(config)
        return {"status": "ok", "action": "created"}

    @app.delete("/api/v1/configs/{namespace}/{name}", tags=["Configs"])
    async def delete_config(name: str, namespace: str = "default"):
        """Delete a config."""
        engine = get_engine()
        if engine.store.delete_config(name, namespace):
            return {"status": "ok", "message": f"Config {namespace}/{name} deleted"}
        raise HTTPException(404, f"Config {namespace}/{name} not found")

    # ---------------------------------------------------------------
    # Volumes
    # ---------------------------------------------------------------

    @app.get("/api/v1/volumes", tags=["Volumes"])
    async def list_volumes(namespace: str | None = Query(None)):
        """List all volumes."""
        engine = get_engine()
        volumes = engine.store.list_volumes(namespace=namespace)
        return {
            "kind": "VolumeList",
            "items": [v.model_dump() for v in volumes],
            "total": len(volumes),
        }

    @app.delete("/api/v1/volumes/{namespace}/{name}", tags=["Volumes"])
    async def delete_volume(name: str, namespace: str = "default"):
        """Delete a volume."""
        engine = get_engine()
        if engine.store.delete_volume(name, namespace):
            return {"status": "ok", "message": f"Volume {namespace}/{name} deleted"}
        raise HTTPException(404, f"Volume {namespace}/{name} not found")

    # ---------------------------------------------------------------
    # Jobs
    # ---------------------------------------------------------------

    @app.get("/api/v1/jobs", tags=["Jobs"])
    async def list_jobs(namespace: str | None = Query(None)):
        """List all jobs."""
        engine = get_engine()
        jobs = engine.store.list_jobs(namespace=namespace)
        return {
            "kind": "JobList",
            "items": [j.model_dump() for j in jobs],
            "total": len(jobs),
        }

    @app.get("/api/v1/jobs/{namespace}/{name}", tags=["Jobs"])
    async def get_job(name: str, namespace: str = "default"):
        """Get a specific job."""
        engine = get_engine()
        job = engine.store.get_job(name, namespace)
        if not job:
            raise HTTPException(404, f"Job {namespace}/{name} not found")
        return job.model_dump()

    @app.post("/api/v1/jobs/{namespace}/{name}/run", tags=["Jobs"])
    async def run_job(name: str, namespace: str = "default"):
        """Manually trigger a job run."""
        engine = get_engine()
        try:
            job = engine.run_job(name, namespace)
            return {"status": "ok", "job": job.model_dump()}
        except ValueError as e:
            raise HTTPException(404, str(e))

    @app.delete("/api/v1/jobs/{namespace}/{name}", tags=["Jobs"])
    async def delete_job(name: str, namespace: str = "default"):
        """Delete a job."""
        engine = get_engine()
        if engine.store.delete_job(name, namespace):
            return {"status": "ok", "message": f"Job {namespace}/{name} deleted"}
        raise HTTPException(404, f"Job {namespace}/{name} not found")

    # ---------------------------------------------------------------
    # Events
    # ---------------------------------------------------------------

    @app.get("/api/v1/events", tags=["Events"])
    async def list_events(
        namespace: str | None = Query(None),
        resource_type: str | None = Query(None),
        resource_name: str | None = Query(None),
        limit: int = Query(100),
    ):
        """Get cluster events (audit trail)."""
        engine = get_engine()
        events = engine.store.list_events(
            namespace=namespace,
            resource_type=resource_type,
            resource_name=resource_name,
            limit=limit,
        )
        return {
            "kind": "EventList",
            "items": [e.model_dump() for e in events],
            "total": len(events),
        }

    # ---------------------------------------------------------------
    # Web Dashboard
    # ---------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def dashboard():
        """Serve the web dashboard."""
        template_path = Path(__file__).parent.parent / "ui" / "templates" / "index.html"
        if template_path.exists():
            return HTMLResponse(template_path.read_text())
        return HTMLResponse(
            "<html><body><h1>Orka Dashboard</h1>"
            "<p>Dashboard files not found. Run from the orka package directory.</p>"
            "</body></html>"
        )

    # ---------------------------------------------------------------
    # Cleanup
    # ---------------------------------------------------------------

    @app.post("/api/v1/system/cleanup", tags=["System"])
    async def cleanup():
        """Remove all Orka-managed containers and clean up."""
        engine = get_engine()
        count = engine.runtime.cleanup_all()
        return {"status": "ok", "containers_removed": count}

    @app.post("/api/v1/system/prune", tags=["System"])
    async def prune():
        """Prune stopped containers and unused resources."""
        engine = get_engine()
        result = engine.runtime.prune()
        return {"status": "ok", **result}
