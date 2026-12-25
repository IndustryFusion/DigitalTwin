# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
#
# Build context is the repo root (rag-tool-microservice/) so this Dockerfile
# can pull in the shared `common_lib` package alongside the service's own
# `src`:
#   docker build -f ingestion-service/Dockerfile -t ingestion-service .

# ── builder: resolve the locked dependencies into a self-contained venv ──────
# poetry and the C toolchain only live in this stage; the runtime image
# gets just the venv.
FROM python:3.12-slim@sha256:b18b261e1b4974b4f321451ad5251ded85abb22c2b8b262da527dda1d031ab30 AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    POETRY_VERSION=1.8.5 \
    POETRY_VIRTUALENVS_CREATE=false \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH

# C/C++ toolchain for any dependency without a prebuilt wheel (build only).
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir "poetry==${POETRY_VERSION}" \
    && python -m venv /opt/venv

WORKDIR /build
COPY ingestion-service/pyproject.toml ingestion-service/poetry.lock ./
RUN poetry install --no-root --only main --no-interaction \
    && rm -rf /root/.cache

# ── runtime ───────────────────────────────────────────────────────────────────
FROM python:3.12-slim@sha256:b18b261e1b4974b4f321451ad5251ded85abb22c2b8b262da527dda1d031ab30

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH

# Runtime libs for pypdfium2 / pdfplumber / pillow / docling (OpenCV); curl for
# the health check.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app

COPY common_lib ./common_lib
COPY ingestion-service/src ./src

RUN useradd -m -u 10001 -U appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --retries=5 \
    CMD curl -fsS http://localhost:8000/health || exit 1

CMD ["python", "-m", "src.main"]
