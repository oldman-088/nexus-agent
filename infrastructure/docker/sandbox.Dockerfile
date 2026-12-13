# The only image agent code runs in. No secrets, no host mounts, no network at run time.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir mcp==2.3.0 pytest==9.2.0 \
    && useradd --uid 10001 --create-home --shell /bin/bash sandbox
USER 10001:10001
WORKDIR /workspace
