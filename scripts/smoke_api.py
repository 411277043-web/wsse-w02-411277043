"""W13（LAB 11）正式環境煙霧測試與重部署持久化驗證腳本。

不把任何金鑰寫進程式碼，請由環境變數或命令列參數傳入：
1. 首次寫入與完整驗收（不帶 --comparison-id）：
   SMOKE_EDITOR_KEY=<editor-key> SMOKE_VIEWER_KEY=<viewer-key> \
   python scripts/smoke_api.py --base-url https://<your-service>.onrender.com
2. 重新部署後以同一個 comparison_id 驗證資料持久性：
   python scripts/smoke_api.py --base-url https://<your-service>.onrender.com --comparison-id <ID>
"""

import argparse
import os
import sys

import httpx


def check_health(client: httpx.Client) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200, f"/health expected 200, got {resp.status_code}: {resp.text}"
    body = resp.json()
    assert body.get("status") == "ok" and body.get("database") == "reachable", body
    print(f"[OK] GET /health -> {body}")


def verify_persisted(client: httpx.Client, comparison_id: int) -> None:
    comp = client.get(f"/api/v1/comparisons/{comparison_id}")
    assert comp.status_code == 200, f"GET comparison failed: {comp.status_code} {comp.text}"
    res = client.get(f"/api/v1/comparisons/{comparison_id}/result")
    assert res.status_code == 200, f"GET result failed: {res.status_code} {res.text}"
    body = res.json()
    names = {item["name"]: item["unit_price"] for item in body["items"]}
    best_names = [item["name"] for item in body["items"] if item["item_id"] in body["best_choice_item_ids"]]
    assert best_names == ["B飲料"], f"Expected B飲料 as best choice, got {best_names}"
    print(f"[OK] Persisted comparison_id={comparison_id}: unit_prices={names}, best={best_names}")


def main() -> int:
    parser = argparse.ArgumentParser(description="UnitPriceCompare W13 deployment smoke test")
    parser.add_argument("--base-url", required=True, help="Target service base URL (e.g. https://xxx.onrender.com)")
    parser.add_argument("--comparison-id", type=int, default=None, help="Verify an existing comparison_id after redeploy")
    parser.add_argument("--editor-key", default=os.getenv("SMOKE_EDITOR_KEY", ""), help="Editor X-API-Key")
    parser.add_argument("--viewer-key", default=os.getenv("SMOKE_VIEWER_KEY", ""), help="Viewer X-API-Key (optional)")
    args = parser.parse_args()

    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=20.0) as client:
        check_health(client)
        if args.comparison_id is not None:
            verify_persisted(client, args.comparison_id)
            return 0

        if not args.editor_key:
            print("Error: --editor-key or SMOKE_EDITOR_KEY is required for write verification.", file=sys.stderr)
            return 2

        editor_headers = {"X-API-Key": args.editor_key}
        created = client.post("/api/v1/comparisons", json={"name": "Drink Compare"}, headers=editor_headers)
        assert created.status_code == 201, f"POST /comparisons failed: {created.status_code} {created.text}"
        cid = created.json()["id"]
        print(f"[OK] POST /api/v1/comparisons -> 201 (comparison_id={cid})")

        item_a = client.post(
            f"/api/v1/comparisons/{cid}/items",
            json={"name": "A飲料", "price": 30, "quantity": 600, "unit": "mL"},
            headers=editor_headers,
        )
        assert item_a.status_code == 201, item_a.text
        item_b = client.post(
            f"/api/v1/comparisons/{cid}/items",
            json={"name": "B飲料", "price": 45, "quantity": 1, "unit": "L"},
            headers=editor_headers,
        )
        assert item_b.status_code == 201, item_b.text
        print("[OK] POST items A飲料 (30/600mL) & B飲料 (45/1L) -> 201")

        if args.viewer_key:
            denied = client.post(
                f"/api/v1/comparisons/{cid}/items",
                json={"name": "C飲料", "price": 20, "quantity": 500, "unit": "mL"},
                headers={"X-API-Key": args.viewer_key},
            )
            assert denied.status_code == 403, f"Expected viewer 403, got {denied.status_code}"
            print("[OK] Viewer POST denied -> 403")

        unauth = client.post("/api/v1/comparisons", json={"name": "NoAuth"})
        assert unauth.status_code == 401, f"Expected unauth 401, got {unauth.status_code}"
        print("[OK] Missing X-API-Key denied -> 401")

        verify_persisted(client, cid)
        print(f"\nNext step: redeploy on Render, then run:\n  python scripts/smoke_api.py --base-url {args.base_url} --comparison-id {cid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
