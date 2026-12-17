"""W15（LAB 12）真實 AI Provider Adapter：Gemini Developer API (generateContent)。

此模組真正向 Google Gemini API 傳送 HTTPS 請求，絕不在缺少金鑰時偽造成功回應。
安全原則：
- 固定官方主機 generativelanguage.googleapis.com，禁止重導向（follow_redirects=False）。
- GEMINI_API_KEY 只從伺服器環境變數讀取，絕不輸出於 Log、例外或 HTTP 回應。
- 逾時、驗證失敗、配額限制、回應格式異常一律轉為受控的 AIUnavailable(reason)。
"""

import os
import re

import httpx

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
_PLACEHOLDER_KEYS = {"PUT_YOUR_KEY_HERE", "YOUR_API_KEY", "REPLACE_ME"}


class AIUnavailable(Exception):
    """可預期的外部 AI 故障；reason 只保留安全的分類代碼，不含任何金鑰或上游原文。"""

    def __init__(self, reason: str = "provider_error"):
        self.reason = reason
        super().__init__(reason)


def get_model() -> str:
    model = os.getenv("GEMINI_MODEL", DEFAULT_MODEL).strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,80}", model):
        raise AIUnavailable("invalid_model_config")
    return model


def request_ai_text(prompt: str) -> tuple[str, str]:
    """送出已去除敏感資訊的 Prompt 給 Gemini；回傳 (model, 真實模型生成的文字)。"""
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key or key in _PLACEHOLDER_KEYS:
        raise AIUnavailable("missing_api_key")

    model = get_model()
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt[:4500]}]}],
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 350},
    }

    try:
        response = httpx.post(
            API_URL.format(model=model),
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json=payload,
            timeout=httpx.Timeout(12.0, connect=5.0),
            follow_redirects=False,
        )
        response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise AIUnavailable("timeout") from exc
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code in (401, 403):
            reason = "auth_or_permission"
        elif code == 400 and "API_KEY_INVALID" in exc.response.text:
            reason = "auth_or_permission"
        elif code == 429:
            reason = "quota_or_rate_limit"
        elif code == 404:
            reason = "model_not_found"
        else:
            reason = "provider_http_error"
        raise AIUnavailable(reason) from exc
    except httpx.RequestError as exc:
        raise AIUnavailable("network_error") from exc

    try:
        obj = response.json()
        parts = obj["candidates"][0]["content"]["parts"]
        answer = "\n".join(
            p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str)
        ).strip()
        if not answer:
            raise ValueError("empty model response")
        return model, answer[:1800]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise AIUnavailable("invalid_response") from exc
