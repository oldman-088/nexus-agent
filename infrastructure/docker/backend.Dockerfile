# NEXUS backend. Used by docker-compose.yml with host networking, so it still listens on 127.0.0.1 only.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv==0.5.9 \
    && useradd --uid 10001 --create-home nexus && mkdir -p /data && chown nexus /data
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY apps/backend apps/backend
COPY integrations/browser-bridge integrations/browser-bridge
COPY packages/contracts packages/contracts
COPY infrastructure/docker/sandbox.Dockerfile infrastructure/docker/sandbox.Dockerfile
# slow networks: wait longer for each download than uv's 30 s default
RUN UV_HTTP_TIMEOUT=180 uv sync --frozen --no-dev --all-packages
ENV NEXUS_BACKEND_STATE_DIR=/data PATH=/app/.venv/bin:$PATH
USER nexus
CMD ["python", "-m", "app"]
