"""LAB 12（W15）：Gemini Adapter 單元測試（以 httpx mock 驗證真實請求結構與錯誤分類，不消耗配額）。"""

import httpx
import pytest

from app import ai_service


def _fake_ok(url, **kwargs):
    assert url == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent"
    assert kwargs["headers"]["x-goog-api-key"] == "fake-test-key"
    assert kwargs["follow_redirects"] is False
    assert kwargs["json"]["contents"][0]["parts"][0]["text"]
    return httpx.Response(
        200,
        request=httpx.Request("POST", url),
        json={"candidates": [{"content": {"parts": [{"text": "這是測試中模擬的模型回應"}]}}]},
    )


def test_ai_provider_real_request_shape(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setattr(ai_service.httpx, "post", _fake_ok)
    model, answer = ai_service.request_ai_text("提供一句話比價建議")
    assert model == "gemini-3.5-flash-lite"
    assert "測試中模擬" in answer


@pytest.mark.parametrize("bad_key", ["", "   ", "PUT_YOUR_KEY_HERE", "YOUR_API_KEY", "REPLACE_ME"])
def test_missing_or_placeholder_key_is_never_fake_ai(monkeypatch, bad_key):
    monkeypatch.setenv("GEMINI_API_KEY", bad_key)
    with pytest.raises(ai_service.AIUnavailable) as exc:
        ai_service.request_ai_text("測試")
    assert exc.value.reason == "missing_api_key"


def test_invalid_model_name_rejected(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    monkeypatch.setenv("GEMINI_MODEL", "../evil/path")
    with pytest.raises(ai_service.AIUnavailable) as exc:
        ai_service.request_ai_text("測試")
    assert exc.value.reason == "invalid_model_config"


def test_timeout_is_controlled(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")

    def raise_timeout(*_a, **_kw):
        raise httpx.ConnectTimeout("internal network details")

    monkeypatch.setattr(ai_service.httpx, "post", raise_timeout)
    with pytest.raises(ai_service.AIUnavailable) as exc:
        ai_service.request_ai_text("測試")
    assert exc.value.reason == "timeout"


@pytest.mark.parametrize(
    ("status_code", "expected_reason"),
    [
        (401, "auth_or_permission"),
        (403, "auth_or_permission"),
        (404, "model_not_found"),
        (429, "quota_or_rate_limit"),
        (500, "provider_http_error"),
    ],
)
def test_http_errors_classified_safely(monkeypatch, status_code, expected_reason):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")

    def fake_err(url, **_kw):
        return httpx.Response(status_code, request=httpx.Request("POST", url), json={"error": "upstream-secret"})

    monkeypatch.setattr(ai_service.httpx, "post", fake_err)
    with pytest.raises(ai_service.AIUnavailable) as exc:
        ai_service.request_ai_text("測試")
    assert exc.value.reason == expected_reason
    assert "upstream-secret" not in str(exc.value)


def test_google_400_api_key_invalid_classified_as_auth_or_permission(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "bad-key")

    def fake_400(url, **_kw):
        return httpx.Response(
            400,
            request=httpx.Request("POST", url),
            json={"error": {"code": 400, "details": [{"reason": "API_KEY_INVALID"}]}},
        )

    monkeypatch.setattr(ai_service.httpx, "post", fake_400)
    with pytest.raises(ai_service.AIUnavailable) as exc:
        ai_service.request_ai_text("測試")
    assert exc.value.reason == "auth_or_permission"


def test_empty_or_malformed_response_classified_as_invalid_response(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")

    def fake_empty(url, **_kw):
        return httpx.Response(200, request=httpx.Request("POST", url), json={"candidates": []})

    monkeypatch.setattr(ai_service.httpx, "post", fake_empty)
    with pytest.raises(ai_service.AIUnavailable) as exc:
        ai_service.request_ai_text("測試")
    assert exc.value.reason == "invalid_response"
