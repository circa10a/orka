"""Tests for the Orka orchestration engine (non-Docker, unit-level)."""
import os
import tempfile
import pytest
import yaml

from orka.store import Store
from orka.models import (
    App, AppStatus, Namespace, Config, Secret, Service,
)
from orka.engine import Engine, _parse_memory


@pytest.fixture
def store(tmp_path):
    """Create a temporary store."""
    db_path = str(tmp_path / "test.db")
    s = Store(db_path)
    s.init()
    return s


class TestManifestParsing:
    """Test YAML manifest parsing without actually deploying."""

    def test_parse_single_app(self):
        manifest = """
kind: App
name: web
namespace: default
spec:
  image: nginx:latest
  replicas: 2
"""
        docs = list(yaml.safe_load_all(manifest))
        assert len(docs) == 1
        assert docs[0]["kind"] == "App"
        assert docs[0]["spec"]["replicas"] == 2

    def test_parse_multi_document(self):
        manifest = """---
kind: Namespace
name: prod
---
kind: App
name: api
namespace: prod
spec:
  image: node:20
  replicas: 3
---
kind: Service
name: api-svc
namespace: prod
spec:
  app_name: api
  port: 80
"""
        docs = [d for d in yaml.safe_load_all(manifest) if d]
        assert len(docs) == 3
        kinds = [d["kind"] for d in docs]
        assert "Namespace" in kinds
        assert "App" in kinds
        assert "Service" in kinds


class TestMemoryParsing:
    """Test memory string parsing (returns MB)."""

    def test_parse_megabytes(self):
        assert _parse_memory("256M") == 256

    def test_parse_gigabytes(self):
        assert _parse_memory("1G") == 1024

    def test_parse_mebibytes(self):
        assert _parse_memory("512MI") == 512

    def test_parse_gibibytes(self):
        assert _parse_memory("2GI") == 2048

    def test_parse_none_returns_zero(self):
        assert _parse_memory(None) == 0

    def test_parse_plain_number(self):
        assert _parse_memory("1024") == 1024

    def test_parse_int(self):
        assert _parse_memory(512) == 512


class TestStoreIntegration:
    """Test engine interactions with the store layer."""

    def test_namespace_creation_via_store(self, store):
        store.save_namespace(Namespace(name="test-ns"))
        ns = store.get_namespace("test-ns")
        assert ns is not None
        assert ns.name == "test-ns"

    def test_config_creation_via_store(self, store):
        store.save_config(Config(
            name="test-cfg", namespace="default",
            data={"KEY": "value", "NUM": "42"},
        ))
        cfg = store.get_config("test-cfg", "default")
        assert cfg is not None
        assert cfg.data["KEY"] == "value"

    def test_secret_creation_via_store(self, store):
        store.save_secret(Secret(
            name="test-secret", namespace="default",
            data={"PASSWORD": "hunter2"},
        ))
        sec = store.get_secret("test-secret", "default")
        assert sec is not None
        assert sec.data["PASSWORD"] == "hunter2"
