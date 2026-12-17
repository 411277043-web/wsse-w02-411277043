"""LAB 11（W13）：正式環境設定保護、PostgreSQL URL 轉換、DDL 相容性與 /health 驗證。

全程不連真實 Neon 或 Render，避免消耗免費額度或洩漏憑證。
"""

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError
from sqlalchemy.schema import CreateTable

from app.database import get_db, normalize_url
from app.main import app
from app.models import Comparison, Item

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_neon_url_normalizes_to_psycopg3():
    assert (
        normalize_url("postgresql://u:p@host/neondb?sslmode=require")
        == "postgresql+psycopg://u:p@host/neondb?sslmode=require"
    )
    assert (
        normalize_url("postgres://u:p@host/neondb?sslmode=require")
        == "postgresql+psycopg://u:p@host/neondb?sslmode=require"
    )
    assert (
        normalize_url("postgresql+psycopg://u:p@host/neondb?sslmode=require")
        == "postgresql+psycopg://u:p@host/neondb?sslmode=require"
    )


def test_production_requires_postgresql_database_url():
    env = os.environ.copy()
    env["APP_ENV"] = "production"
    env.pop("DATABASE_URL", None)
    proc = subprocess.run(
        [sys.executable, "-c", "import app.database"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode != 0
    assert "Production needs PostgreSQL DATABASE_URL" in proc.stderr


def test_production_rejects_sqlite_database_url():
    env = os.environ.copy()
    env["APP_ENV"] = "production"
    env["DATABASE_URL"] = "sqlite:///tmp/sample.db"
    proc = subprocess.run(
        [sys.executable, "-c", "import app.database"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode != 0
    assert "Production needs PostgreSQL DATABASE_URL" in proc.stderr


def test_production_requires_sslmode_parameter():
    env = os.environ.copy()
    env["APP_ENV"] = "production"
    env["DATABASE_URL"] = "postgresql://u:p@host/neondb"
    proc = subprocess.run(
        [sys.executable, "-c", "import app.database"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode != 0
    assert "SSL parameter" in proc.stderr


def test_production_requires_valid_users_json():
    env = os.environ.copy()
    env["APP_ENV"] = "production"
    env["DATABASE_URL"] = "postgresql://u:p@host/neondb?sslmode=require"
    env.pop("W09_USERS_JSON", None)
    proc = subprocess.run(
        [sys.executable, "-c", "from app.database import validate_runtime_config; validate_runtime_config()"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode != 0
    assert "W09_USERS_JSON" in proc.stderr


def test_models_compile_cleanly_for_postgresql():
    """確認 Comparison 與 Item 的 ORM Model（含 ExactDecimal 與 CheckConstraint）可正確產生 PostgreSQL DDL。"""
    pg = postgresql.dialect()
    comparisons_ddl = str(CreateTable(Comparison.__table__).compile(dialect=pg))
    items_ddl = str(CreateTable(Item.__table__).compile(dialect=pg))
    assert "CREATE TABLE comparisons" in comparisons_ddl
    assert "CREATE TABLE items" in items_ddl
    assert "ck_items_unit" in items_ddl


def test_health_endpoint_ok_and_failure_hides_details(anonymous):
    ok = anonymous.get("/health")
    assert ok.status_code == 200
    assert ok.json() == {"status": "ok", "database": "reachable"}

    class BrokenSession:
        def execute(self, statement):
            raise OperationalError("SELECT 1", {}, Exception("secret-password-do-not-leak"))

    def broken_db():
        yield BrokenSession()

    prev = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = broken_db
    try:
        down = anonymous.get("/health")
        assert down.status_code == 503
        assert down.json() == {"status": "unavailable", "database": "unreachable"}
        assert "secret-password-do-not-leak" not in down.text
    finally:
        if prev is not None:
            app.dependency_overrides[get_db] = prev
        else:
            app.dependency_overrides.pop(get_db, None)


def test_dockerfile_uses_dynamic_port():
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "${PORT:-8000}" in dockerfile
