# LAB 10（W12）：將既有 FastAPI UnitPriceCompare 服務封裝成可重複啟動的 Docker Image。
FROM python:3.12-slim

# 不產生 .pyc；Log 即時輸出；SQLite 資料放在獨立的 /data 目錄以搭配具名 Volume 掛載。
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SQLITE_DB_PATH=/data/unitprice.db

WORKDIR /app

# 先複製並安裝執行期依賴，讓只修改 app/ 程式碼時能命中 Docker Build Cache。
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

# 只複製執行 API 所需的應用程式碼；測試、文件與本機資料庫不放進 Image。
COPY app/ ./app/

# 使用非 root 帳號執行，並確保對 /data 與 /app 具有存取權限。
RUN useradd --uid 10001 --create-home appuser \
    && mkdir -p /data \
    && chown -R appuser:appuser /data /app
USER appuser

# 宣告容器內監聽的埠號；實際對外公開由 docker run -p 8000:8000 指定。
EXPOSE 8000

# Render 預設提供 PORT=10000；本機容器未設定時維持 8000。
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
