ARG PYTHON_IMAGE=python:3.11-slim

# Stage 1: install locked runtime dependencies with uv
FROM ${PYTHON_IMAGE} AS builder

COPY --from=ghcr.io/astral-sh/uv:0.12.21 /uv /uvx /usr/local/bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /build

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project


# Stage 2: minimal non-root runtime image
FROM ${PYTHON_IMAGE} AS runtime

# LightGBM requires the OpenMP runtime library on Linux.
# Strip unused base-image packaging tools (pip/setuptools/wheel); runtime uses /opt/venv only.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
              /usr/local/lib/python3.11/site-packages/pip* \
              /usr/local/lib/python3.11/site-packages/setuptools* \
              /usr/local/lib/python3.11/site-packages/wheel* \
              /usr/local/bin/pip* \
              /usr/local/bin/wheel

RUN groupadd --gid 1001 vaxreach \
    && useradd --uid 1001 --gid 1001 --no-create-home --shell /usr/sbin/nologin vaxreach

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app:/app/backend" \
    HOME="/tmp" \
    HAYSTACK_TELEMETRY_ENABLED="False"

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY backend/app ./backend/app
COPY ml ./ml
COPY kb/manifest.json ./kb/manifest.json
COPY kb/build ./kb/build

USER vaxreach

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=12 \
    CMD python -c "import json, sys, urllib.request; r = urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4); d = json.loads(r.read()); ok = r.status == 200 and d['checks']['model']['status'] == 'ok' and (d['status'] == 'ok' or d['checks']['knowledge_base']['status'] == 'rebuilding'); sys.exit(0 if ok else 1)"

CMD ["uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
