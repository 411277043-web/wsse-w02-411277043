"""LAB 12（W14）：可觀測性探針（/live、/ready、/health）、X-Request-ID 與安全操作日誌測試。

全程使用 TestClient 與本機記憶體 SQLite，不連真實 Neon 或 Render。
"""

import logging

from sqlalchemy.exc import OperationalError

from app.database import get_db
from app.main import app, operation_log


class ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def test_live_is_process_only(anonymous):
    resp = anonymous.get("/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "alive"}
    assert len(resp.headers["X-Request-ID"]) == 12


def test_ready_checks_database_and_hides_errors_on_failure(anonymous):
    ok = anonymous.get("/ready")
    assert ok.status_code == 200
    assert ok.json() == {"status": "ready", "database": "reachable"}
    assert len(ok.headers["X-Request-ID"]) == 12

    class BrokenSession:
        def execute(self, statement):
            raise OperationalError("SELECT 1", {}, Exception("simulated-db-secret"))

    def broken_db():
        yield BrokenSession()

    prev = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = broken_db
    recorder = ListHandler()
    operation_log.addHandler(recorder)
    try:
        down = anonymous.get("/ready")
        assert down.status_code == 503
        assert down.json() == {"status": "unavailable", "database": "unreachable"}
        assert "simulated-db-secret" not in down.text
        assert "X-Request-ID" in down.headers
        assert any("readiness_failed dependency=database" in m for m in recorder.messages)
    finally:
        operation_log.removeHandler(recorder)
        if prev is not None:
            app.dependency_overrides[get_db] = prev
        else:
            app.dependency_overrides.pop(get_db, None)


def test_404_logged_with_request_id_and_without_query_secret(anonymous):
    recorder = ListHandler()
    operation_log.addHandler(recorder)
    try:
        resp = anonymous.get("/definitely-not-here?token=do-not-log-secret")
        assert resp.status_code == 404
        req_id = resp.headers["X-Request-ID"]
        captured = "\n".join(recorder.messages)
        assert f"request_id={req_id}" in captured
        assert "status=404" in captured
        assert "route=unmatched" in captured
        assert "do-not-log-secret" not in captured
    finally:
        operation_log.removeHandler(recorder)


def test_validation_error_logged_as_client_error_not_outage(anonymous):
    recorder = ListHandler()
    operation_log.addHandler(recorder)
    try:
        resp = anonymous.get("/api/v1/comparisons/not-an-integer")
        assert resp.status_code == 400
        req_id = resp.headers["X-Request-ID"]
        captured = "\n".join(recorder.messages)
        assert f"request_id={req_id}" in captured
        assert "status=400" in captured
    finally:
        operation_log.removeHandler(recorder)


def test_existing_health_stays_available(anonymous):
    resp = anonymous.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "database": "reachable"}
    assert "X-Request-ID" in resp.headers
