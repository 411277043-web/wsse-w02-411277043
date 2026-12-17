# 資料庫設定（Database Configuration）：同一套 SQLAlchemy Model，依環境設定切換 SQLite／PostgreSQL。
# - 本機開發／測試（APP_ENV=development）：預設使用 SQLITE_DB_PATH（./unitprice.db），也可手動指定 DATABASE_URL
# - 正式部署（APP_ENV=production）：強制要求含 SSL 參數的 PostgreSQL DATABASE_URL（如 Neon），不允許退回 SQLite

import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker


def normalize_url(url: str) -> str:
    """將 Neon / Render 常見的 postgres:// 或 postgresql:// 轉成 SQLAlchemy psycopg3 驅動格式。"""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    env = os.getenv("APP_ENV", "development").strip().lower()

    if env == "production":
        if not url or not url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
            raise RuntimeError("Production needs PostgreSQL DATABASE_URL; check Render Environment")
        if "sslmode=" not in url.lower():
            raise RuntimeError("PostgreSQL DATABASE_URL needs SSL parameter (e.g. sslmode=require)")
        return normalize_url(url)

    if url:
        if url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
            return normalize_url(url)
        if url.startswith("sqlite:///"):
            return url
        raise RuntimeError("DATABASE_URL must use SQLite or PostgreSQL")

    path = os.getenv("SQLITE_DB_PATH", "./unitprice.db")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{path}"


def validate_runtime_config() -> None:
    """正式環境啟動前檢查必要設定；缺少或無效的 W09_USERS_JSON 時直接拒絕啟動。"""
    if os.getenv("APP_ENV", "development").strip().lower() == "production":
        from .security import load_users

        try:
            load_users()
        except Exception as exc:
            raise RuntimeError("Production needs valid W09_USERS_JSON in environment") from exc


DATABASE_URL = get_database_url()
IS_SQLITE = DATABASE_URL.startswith("sqlite:")

ENGINE_OPTIONS: dict = {"pool_pre_ping": True}
if IS_SQLITE:
    ENGINE_OPTIONS["connect_args"] = {"check_same_thread": False}
else:
    # Neon 免費方案連線數有限，使用精簡的連線池設定並定期回收閒置連線
    ENGINE_OPTIONS.update(pool_size=2, max_overflow=1, pool_recycle=300, pool_timeout=15)

engine = create_engine(DATABASE_URL, **ENGINE_OPTIONS)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    with SessionLocal() as db:
        yield db
