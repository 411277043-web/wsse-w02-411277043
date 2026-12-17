"""LAB 10（W12）：SQLite 路徑環境變數與跨行程資料持久性驗證（CI 不需 Docker daemon 也能執行）。"""

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def run_separate_python(code: str, datafile: Path) -> str:
    env = os.environ.copy()
    env["SQLITE_DB_PATH"] = str(datafile)
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    return result.stdout.strip()


def test_sqlite_path_environment_creates_nested_file(tmp_path: Path):
    """設定 SQLITE_DB_PATH 指向不存在的子目錄時，會自動建立目錄並產生 SQLite 檔案。"""
    db_file = tmp_path / "data" / "unitprice.db"
    code = (
        "from app.database import Base, engine; "
        "import app.models; "
        "Base.metadata.create_all(bind=engine)"
    )
    run_separate_python(code, db_file)
    assert db_file.is_file()


def test_sqlite_data_survives_separate_process(tmp_path: Path):
    """在行程 1 寫入比較與商品後，於全新行程 2 以同一 SQLITE_DB_PATH 啟動仍可讀回完整比價結果。"""
    db_file = tmp_path / "volume" / "unitprice.db"
    write_code = (
        "from decimal import Decimal; "
        "from app import service; "
        "from app.database import Base, SessionLocal, engine; "
        "from app.schemas import ComparisonCreate, ItemCreate, Unit; "
        "Base.metadata.create_all(bind=engine); "
        "db = SessionLocal(); "
        "c = service.create_comparison(db, ComparisonCreate(name='Drink Compare')); "
        "service.add_item(db, c.id, ItemCreate(name='A', price=Decimal('30'), quantity=Decimal('600'), unit=Unit.mL)); "
        "service.add_item(db, c.id, ItemCreate(name='B', price=Decimal('45'), quantity=Decimal('1'), unit=Unit.L)); "
        "print(c.id); "
        "db.close()"
    )
    comparison_id = int(run_separate_python(write_code, db_file))

    read_code = (
        f"from app import service; "
        f"from app.database import SessionLocal; "
        f"db = SessionLocal(); "
        f"res = service.get_result(db, {comparison_id}); "
        f"best = [i.name for i in res.items if i.item_id in res.best_choice_item_ids]; "
        f"print(','.join(best)); "
        f"db.close()"
    )
    assert run_separate_python(read_code, db_file) == "B"


def test_docker_files_present_and_safe():
    """確認 Dockerfile 與 .dockerignore 存在且符合 W12 安全與持久化設定。"""
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert "FROM python:3.12-slim" in dockerfile
    assert "SQLITE_DB_PATH=/data/unitprice.db" in dockerfile
    assert "USER appuser" in dockerfile
    assert "0.0.0.0" in dockerfile
    assert "*.db" in dockerignore
    assert ".env" in dockerignore
    assert ".git" in dockerignore
