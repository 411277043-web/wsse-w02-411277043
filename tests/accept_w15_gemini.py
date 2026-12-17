"""LAB 12（W15）真實 Gemini 驗收腳本（對應投影片 Slide 112）。

此腳本會使用本機環境變數 GEMINI_API_KEY 實際呼叫 Google Gemini API，
驗證「正常（unit_price / total_spend）→ 故障降級（無 Key 回 503，原比價仍 200）→ 恢復」三個階段，
並在輸出中絕不印出任何 API Key。

執行方式：
  python tests/accept_w15_gemini.py
"""

import json
import logging
import os
import sys
from pathlib import Path

# 允許直接以 `python tests/accept_w15_gemini.py` 執行
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.database import Base, get_db  # noqa: E402
from app.main import app, operation_log  # noqa: E402


class CaptureLogs(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


def main() -> int:
    real_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not real_key:
        print("Error: GEMINI_API_KEY is not set in environment.", file=sys.stderr)
        return 2

    os.environ["W09_USERS_JSON"] = json.dumps(
        {
            "alice": {"key": "accept-w15-editor", "role": "editor"},
            "bob": {"key": "accept-w15-viewer", "role": "viewer"},
        }
    )

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False)

    def override_get_db():
        with TestingSession() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    logs = CaptureLogs()
    operation_log.addHandler(logs)
    editor = {"X-API-Key": "accept-w15-editor"}

    try:
        with TestClient(app) as client:
            assert client.get("/live").status_code == 200
            assert client.get("/ready").status_code == 200

            cid = client.post("/api/v1/comparisons", json={"name": "飲料容量與單價比較"}, headers=editor).json()["id"]
            client.post(
                f"/api/v1/comparisons/{cid}/items",
                json={"name": "A飲料", "price": 30, "quantity": 600, "unit": "mL"},
                headers=editor,
            )
            client.post(
                f"/api/v1/comparisons/{cid}/items",
                json={"name": "B飲料", "price": 45, "quantity": 1, "unit": "L"},
                headers=editor,
            )

            print("=== 1. 正常驗收（真實 Gemini：unit_price 與 total_spend） ===")
            r1 = client.get(f"/api/v1/comparisons/{cid}/ai-explanation?priority=unit_price", headers=editor)
            assert r1.status_code == 200, f"unit_price failed: {r1.status_code} {r1.text}"
            b1 = r1.json()
            print(f"[unit_price] model={b1['model']} X-Request-ID={r1.headers['X-Request-ID']}")
            print(f"  ranking={[ (i['rank'], i['name'], i['unit_price']) for i in b1['ranking'] ]}")
            print(f"  advice={b1['advice']}")

            r2 = client.get(f"/api/v1/comparisons/{cid}/ai-explanation?priority=total_spend", headers=editor)
            assert r2.status_code == 200, f"total_spend failed: {r2.status_code} {r2.text}"
            b2 = r2.json()
            assert b1["ranking"] == b2["ranking"]
            print(f"[total_spend] model={b2['model']} X-Request-ID={r2.headers['X-Request-ID']}")
            print(f"  advice={b2['advice']}")

            print("\n=== 2. 故障驗收（移除 GEMINI_API_KEY → 503，原比價與 /ready 維持 200） ===")
            os.environ.pop("GEMINI_API_KEY", None)
            r_fail = client.get(f"/api/v1/comparisons/{cid}/ai-explanation?priority=balanced", headers=editor)
            fail_req_id = r_fail.headers["X-Request-ID"]
            assert r_fail.status_code == 503, f"expected 503, got {r_fail.status_code}"
            assert r_fail.json()["status"] == "degraded"
            assert client.get(f"/api/v1/comparisons/{cid}/result").status_code == 200
            assert client.get("/ready").status_code == 200
            matched_logs = [line for line in logs.lines if fail_req_id in line]
            print(f"[degraded] status={r_fail.status_code} X-Request-ID={fail_req_id} body={r_fail.json()}")
            for line in matched_logs:
                print(f"  log: {line}")

            print("\n=== 3. 恢復驗收（還原有效 GEMINI_API_KEY → 再次 200） ===")
            os.environ["GEMINI_API_KEY"] = real_key
            r_ok = client.get(f"/api/v1/comparisons/{cid}/ai-explanation?priority=balanced", headers=editor)
            assert r_ok.status_code == 200, f"recovery failed: {r_ok.status_code} {r_ok.text}"
            b_ok = r_ok.json()
            print(f"[recovered] model={b_ok['model']} X-Request-ID={r_ok.headers['X-Request-ID']}")
            print(f"  advice={b_ok['advice']}")

            # 安全確認：所有輸出日誌均不含真實 Key
            assert all(real_key not in line for line in logs.lines)
            print("\n[ALL PASSED] Real Gemini acceptance completed with zero secret leakage.")
            return 0
    finally:
        os.environ["GEMINI_API_KEY"] = real_key
        operation_log.removeHandler(logs)
        app.dependency_overrides.clear()
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
