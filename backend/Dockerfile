# OpenFlow AI backend image (Phase 10, D44).
# Build from the repository root so `backend/` and `ai-engine/` share one context:
#   docker build -f backend/Dockerfile -t openflow-backend .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN groupadd --system openflow \
    && useradd --system --gid openflow --home-dir /app --shell /usr/sbin/nologin openflow

# AI engine dependencies (OpenCV, NumPy, Pillow) come first and are cached separately.
COPY ai-engine/requirements.txt /app/ai-engine/requirements.txt
RUN pip install --no-cache-dir -r /app/ai-engine/requirements.txt

COPY backend /app/backend
COPY ai-engine /app/ai-engine

# `storage` adds boto3 for MinIO; `redis` shares the login throttle across workers.
RUN pip install --no-cache-dir "/app/backend[storage,redis]"

ENV OPENFLOW_AI_ENGINE_DIR=/app/ai-engine \
    OPENFLOW_STORAGE_LOCAL_DIR=/app/backend/var/forms

RUN mkdir -p /app/backend/var/forms && chown -R openflow:openflow /app

USER openflow
WORKDIR /app/backend

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"

# Nginx terminates TLS and overwrites X-Forwarded-For with the real client address.
# Trust proxy headers only from the pinned compose subnet (D45), not from arbitrary peers.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--proxy-headers", "--forwarded-allow-ips", "172.28.0.0/24"]
