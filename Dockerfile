# Default backend Dockerfile at the repository root (Render and similar hosts that
# look for `Dockerfile` at the repo root by default). Keep in step with
# `backend/Dockerfile`, which Docker Compose/Nginx uses from the same root context.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN groupadd --system openflow \
    && useradd --system --gid openflow --home-dir /app --shell /usr/sbin/nologin openflow

# AI engine dependencies (OpenCV, NumPy, Pillow) come first and are cached separately.
# `requirements-onnx.txt` adds onnxruntime for the English-only ONNX handwriting model (D57).
COPY ai-engine/requirements.txt /app/ai-engine/requirements.txt
COPY ai-engine/requirements-onnx.txt /app/ai-engine/requirements-onnx.txt
RUN pip install --no-cache-dir -r /app/ai-engine/requirements.txt \
    && pip install --no-cache-dir -r /app/ai-engine/requirements-onnx.txt

COPY backend /app/backend
COPY ai-engine /app/ai-engine
COPY scripts/smoke-handwriting.py /app/scripts/smoke-handwriting.py

# `storage` adds boto3 for MinIO; `redis` shares the login throttle across workers.
RUN pip install --no-cache-dir "/app/backend[storage,redis]"

ENV OPENFLOW_AI_ENGINE_DIR=/app/ai-engine \
    OPENFLOW_STORAGE_LOCAL_DIR=/app/backend/var/forms \
    PORT=8000 \
    UVICORN_WORKERS=2 \
    OPENFLOW_FORWARDED_ALLOW_IPS=172.28.0.0/24

RUN mkdir -p /app/backend/var/forms && chown -R openflow:openflow /app

USER openflow
WORKDIR /app/backend

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; port = os.environ.get('PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=4)"

# Nginx (compose) terminates TLS and overwrites X-Forwarded-For with the real client
# address. Trust only the pinned compose subnet by default (D45). A separate-frontend
# host such as Render injects PORT and may override OPENFLOW_FORWARDED_ALLOW_IPS and
# UVICORN_WORKERS through environment variables without changing the image.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${UVICORN_WORKERS:-2} --proxy-headers --forwarded-allow-ips ${OPENFLOW_FORWARDED_ALLOW_IPS:-172.28.0.0/24}"]
