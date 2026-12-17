#!/usr/bin/env bash
# W12（LAB 10）自動化驗收腳本：建置 Docker Image、啟動容器、測試 API 與權限、
# 強制移除容器並以同一個具名 Volume 重建，驗證相同 comparison_id 的資料完整保存。
# 可於本機終端直接執行，也會由 GitHub Actions 的 Docker job 自動執行。

set -euo pipefail

IMAGE_TAG="${IMAGE_TAG:-unitpricecompare-w12:1.0}"
VOLUME_NAME="${VOLUME_NAME:-unitpricecompare-w12-data}"
HOST_PORT="${HOST_PORT:-18080}"
RUN1_NAME="unitprice-w12-run1"
RUN2_NAME="unitprice-w12-run2"
BASE_URL="http://127.0.0.1:${HOST_PORT}"
USERS_JSON='{"alice":{"key":"w12-demo-editor","role":"editor"},"bob":{"key":"w12-demo-viewer","role":"viewer"}}'

cleanup() {
  docker rm -f "$RUN1_NAME" "$RUN2_NAME" >/dev/null 2>&1 || true
  docker volume rm "$VOLUME_NAME" >/dev/null 2>&1 || true
}
trap cleanup EXIT

wait_for_health() {
  for _ in $(seq 1 30); do
    if curl --noproxy '*' -sf "${BASE_URL}/health" >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.5
  done
  echo "[FAIL] Container did not become healthy in time" >&2
  docker logs "$1" || true
  return 1
}

cleanup

echo "=== 1. docker build -t ${IMAGE_TAG} . ==="
docker build -t "$IMAGE_TAG" .

echo "=== 2. verify non-root user & clean image layout ==="
docker run --rm --entrypoint sh "$IMAGE_TAG" -c 'id && ls -la /app /data'

echo "=== 3. create named volume & run container #1 ==="
docker volume create "$VOLUME_NAME"
docker run -d --name "$RUN1_NAME" \
  -p "${HOST_PORT}:8000" \
  -e "W09_USERS_JSON=${USERS_JSON}" \
  --mount "type=volume,source=${VOLUME_NAME},target=/data" \
  "$IMAGE_TAG"

wait_for_health "$RUN1_NAME"
echo "Health #1: $(curl --noproxy '*' -sf "${BASE_URL}/health")"

echo "=== 4. POST comparison + items A (30/600mL) & B (45/1L) + verify ranking & 403 ==="
CMP_JSON=$(curl --noproxy '*' -sf -X POST "${BASE_URL}/api/v1/comparisons" \
  -H "X-API-Key: w12-demo-editor" -H "Content-Type: application/json" \
  -d '{"name":"Drink Compare"}')
CMP_ID=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["id"])' "$CMP_JSON")
echo "Created comparison_id=${CMP_ID}"

curl --noproxy '*' -sf -X POST "${BASE_URL}/api/v1/comparisons/${CMP_ID}/items" \
  -H "X-API-Key: w12-demo-editor" -H "Content-Type: application/json" \
  -d '{"name":"A","price":30,"quantity":600,"unit":"mL"}' >/dev/null

curl --noproxy '*' -sf -X POST "${BASE_URL}/api/v1/comparisons/${CMP_ID}/items" \
  -H "X-API-Key: w12-demo-editor" -H "Content-Type: application/json" \
  -d '{"name":"B","price":45,"quantity":1,"unit":"L"}' >/dev/null

VIEWER_STATUS=$(curl --noproxy '*' -s -o /dev/null -w "%{http_code}" \
  -X POST "${BASE_URL}/api/v1/comparisons/${CMP_ID}/items" \
  -H "X-API-Key: w12-demo-viewer" -H "Content-Type: application/json" \
  -d '{"name":"C","price":20,"quantity":500,"unit":"mL"}')
test "$VIEWER_STATUS" = "403"
echo "Viewer POST status=${VIEWER_STATUS} (expected 403)"

RESULT_BEFORE=$(curl --noproxy '*' -sf "${BASE_URL}/api/v1/comparisons/${CMP_ID}/result")
echo "Result BEFORE docker rm -f: ${RESULT_BEFORE}"

python3 -c '
import json, sys
body = json.loads(sys.argv[1])
prices = {i["name"]: i["unit_price"] for i in body["items"]}
best = [i["name"] for i in body["items"] if i["item_id"] in body["best_choice_item_ids"]]
assert prices == {"A": 0.05, "B": 0.045}, prices
assert best == ["B"], best
' "$RESULT_BEFORE"

echo "=== 5. docker rm -f ${RUN1_NAME} & recreate ${RUN2_NAME} with SAME volume ==="
docker rm -f "$RUN1_NAME"

docker run -d --name "$RUN2_NAME" \
  -p "${HOST_PORT}:8000" \
  -e "W09_USERS_JSON=${USERS_JSON}" \
  --mount "type=volume,source=${VOLUME_NAME},target=/data" \
  "$IMAGE_TAG"

wait_for_health "$RUN2_NAME"
RESULT_AFTER=$(curl --noproxy '*' -sf "${BASE_URL}/api/v1/comparisons/${CMP_ID}/result")
echo "Result AFTER container recreate (same comparison_id=${CMP_ID}): ${RESULT_AFTER}"
test "$RESULT_BEFORE" = "$RESULT_AFTER"

echo "=== 6. inspect /data inside recreated container ==="
docker exec "$RUN2_NAME" ls -la /data

echo "=== [OK] W12 Docker build, API ranking, and Volume persistence ALL PASSED ==="
