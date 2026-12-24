# Docker Hub official python:3.11.16-slim-bookworm OCI index, verified 2026-12-24.
FROM python:3.11.16-slim-bookworm@sha256:a36c24f9cbdf4fd0f52d67f0823eeac19c2028c637cecc392d97f980d4fec56b

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
RUN python -m pip install --no-cache-dir uv==0.12.13
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-dev
COPY allowlist.json ./
COPY configs ./configs
COPY scripts ./scripts
ENV PATH="/app/.venv/bin:$PATH"
ENTRYPOINT ["dockseal"]
