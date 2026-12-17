# 資料庫設定（Database Configuration）：SQLite 連線，以及每次 Request 使用的 Session。
# W12（LAB 10）起支援透過 SQLITE_DB_PATH 指定檔案位置：
# - 本機開發與 pytest 預設 ./unitprice.db（已列入 .gitignore，不提交到 GitHub）
# - Docker 容器中設為 /data/unitprice.db，搭配具名 Volume 保存資料

import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

SQLITE_DB_PATH = os.getenv("SQLITE_DB_PATH", "./unitprice.db")
Path(SQLITE_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
DATABASE_URL = f"sqlite:///{SQLITE_DB_PATH}"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    with SessionLocal() as db:
        yield db
