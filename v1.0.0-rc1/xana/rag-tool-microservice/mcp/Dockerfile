# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

# ── builder: resolve the locked dependencies into a self-contained venv ──────
# poetry only lives in this stage; the runtime image gets just the venv.
FROM python:3.12-slim@sha256:b18b261e1b4974b4f321451ad5251ded85abb22c2b8b262da527dda1d031ab30 AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    POETRY_VERSION=1.8.5 \
    POETRY_VIRTUALENVS_CREATE=false \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH

RUN pip install --no-cache-dir "poetry==${POETRY_VERSION}" \
    && python -m venv /opt/venv

WORKDIR /build
COPY pyproject.toml poetry.lock ./
RUN poetry install --no-root --only main --no-interaction \
    && rm -rf /root/.cache

# ── runtime ───────────────────────────────────────────────────────────────────
FROM python:3.12-slim@sha256:b18b261e1b4974b4f321451ad5251ded85abb22c2b8b262da527dda1d031ab30

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app

COPY src ./src

RUN useradd -m -u 10001 -U appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# /mcp requires a bearer token, so probe the listening socket instead (no
# curl in this image).
HEALTHCHECK --interval=30s --timeout=5s --retries=5 \
    CMD python -c "import socket; socket.create_connection(('localhost', 8000), 3).close()" || exit 1

CMD ["python", "-m", "src.main"]
