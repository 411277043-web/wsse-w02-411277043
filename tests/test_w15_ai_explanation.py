"""LAB 12（W15）：比價 AI 解說端點整合測試——驗證事實保留、priority 切換、權限保護與故障隔離。"""

import logging

from app import ai_service
from app.main import operation_log
from tests.conftest import EDITOR, VIEWER

BASE = "/api/v1/comparisons"


class ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def _create_drink_comparison(api) -> tuple[int, dict[str, int]]:
    cid = api.post(BASE, json={"name": "飲料容量與單價比較"}, headers=EDITOR).json()["id"]
    id_a = api.post(
        f"{BASE}/{cid}/items",
        json={"name": "A飲料", "price": 30, "quantity": 600, "unit": "mL"},
        headers=EDITOR,
    ).json()["id"]
    id_b = api.post(
        f"{BASE}/{cid}/items",
        json={"name": "B飲料", "price": 45, "quantity": 1, "unit": "L"},
        headers=EDITOR,
    ).json()["id"]
    return cid, {"A": id_a, "B": id_b}


def test_ai_explanation_requires_editor_auth(anonymous):
    assert anonymous.get(f"{BASE}/1/ai-explanation").status_code == 401
    assert anonymous.get(f"{BASE}/1/ai-explanation", headers=VIEWER).status_code == 403


def test_missing_or_insufficient_comparison_never_calls_gemini(anonymous, monkeypatch):
    called = False

    def should_not_be_called(_prompt: str):
        nonlocal called
        called = True
        return "fake", "nope"

    monkeypatch.setattr(ai_service, "request_ai_text", should_not_be_called)

    # 1. 不存在的比較 → 404，不應先耗用 Gemini 配額
    missing = anonymous.get(f"{BASE}/999999/ai-explanation", headers=EDITOR)
    assert missing.status_code == 404
    assert not called

    # 2. 商品不足 2 件 → 400 INSUFFICIENT_ITEMS，不應呼叫 Gemini
    cid = anonymous.post(BASE, json={"name": "單一商品"}, headers=EDITOR).json()["id"]
    anonymous.post(
        f"{BASE}/{cid}/items",
        json={"name": "A", "price": 30, "quantity": 600, "unit": "mL"},
        headers=EDITOR,
    )
    insuff = anonymous.get(f"{BASE}/{cid}/ai-explanation", headers=EDITOR)
    assert insuff.status_code == 400
    assert insuff.json()["code"] == "INSUFFICIENT_ITEMS"
    assert not called


def test_ai_explanation_preserves_ranking_and_changes_prompt_by_priority(anonymous, monkeypatch):
    cid, ids = _create_drink_comparison(anonymous)
    seen_prompts: list[str] = []

    def fake_gemini(prompt: str):
        seen_prompts.append(prompt)
        if "【使用者重點】unit_price" in prompt:
            return "gemini-3.5-flash-lite", "若重視每毫升單價，B飲料 0.045 元/mL 較划算。"
        return "gemini-3.5-flash-lite", "若重視本次結帳支出，A飲料只需 30 元負擔較低。"

    monkeypatch.setattr(ai_service, "request_ai_text", fake_gemini)

    r_unit = anonymous.get(f"{BASE}/{cid}/ai-explanation?priority=unit_price", headers=EDITOR)
    r_spend = anonymous.get(f"{BASE}/{cid}/ai-explanation?priority=total_spend", headers=EDITOR)

    assert r_unit.status_code == 200
    assert r_spend.status_code == 200
    assert "X-Request-ID" in r_unit.headers
    assert "X-Request-ID" in r_spend.headers

    body_unit = r_unit.json()
    body_spend = r_spend.json()

    # 兩種 priority 算出的數學排名與 best_choice 完全一致，AI 沒有修改事實
    assert body_unit["ranking"] == body_spend["ranking"]
    assert [i["name"] for i in body_unit["ranking"]] == ["B飲料", "A飲料"]
    assert [i["rank"] for i in body_unit["ranking"]] == [1, 2]
    assert body_unit["best_choice_item_ids"] == [ids["B"]]
    assert body_unit["provider"] == "gemini"
    assert body_unit["advice"] != body_spend["advice"]

    # Prompt 必須同時帶入「單價排名事實」與「原始售價與容量事實」
    assert "0.0450" in seen_prompts[0] and "0.0500" in seen_prompts[0]
    assert '"price": "30"' in seen_prompts[0] and '"price": "45"' in seen_prompts[0]
    assert "total_spend" in seen_prompts[1]


def test_missing_key_degrades_to_503_while_core_endpoints_and_ready_stay_200(anonymous, monkeypatch):
    cid, ids = _create_drink_comparison(anonymous)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    recorder = ListHandler()
    operation_log.addHandler(recorder)
    try:
        resp = anonymous.get(f"{BASE}/{cid}/ai-explanation?priority=unit_price", headers=EDITOR)
        assert resp.status_code == 503
        body = resp.json()
        assert body["status"] == "degraded"
        assert body["code"] == "SERVICE_UNAVAILABLE"
        req_id = resp.headers["X-Request-ID"]
        captured = "\n".join(recorder.messages)
        assert f"ai_unavailable request_id={req_id} provider=gemini feature=comparison_explanation reason=missing_api_key" in captured

        # 故障隔離：原有比價結果、資料查詢、/ready 全部維持 200
        res = anonymous.get(f"{BASE}/{cid}/result")
        assert res.status_code == 200
        assert res.json()["best_choice_item_ids"] == [ids["B"]]
        assert anonymous.get(f"{BASE}/{cid}").status_code == 200
        assert anonymous.get("/ready").status_code == 200
    finally:
        operation_log.removeHandler(recorder)
