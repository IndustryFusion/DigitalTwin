# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Settings for the MCP proxy container."""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # MCP transport
    # All interfaces is required inside a container; exposure is limited by
    # NetworkPolicies (k8s) or loopback-only port publishing (compose).
    MCP_HOST: str = "0.0.0.0"  # nosec B104
    MCP_PORT: int = 8000
    MCP_PATH: str = "/mcp"
    MCP_SERVER_NAME: str = "machine-manuals-rag"
    STATELESS_HTTP: bool = True
    LOG_LEVEL: str = "INFO"

    # Inbound auth: MCP clients must send ``Authorization: Bearer <key>``.
    # MCP_API_KEY grants all tools; MCP_READ_API_KEY (optional) only the query
    # and list tools, the right one to hand to an LLM agent that just answers
    # questions. The gateway refuses to start with neither configured, unless
    # MCP_AUTH_DISABLED is set explicitly.
    MCP_API_KEY: Optional[str] = None
    MCP_READ_API_KEY: Optional[str] = None
    MCP_AUTH_DISABLED: bool = False
    # Largest request accepted; fits a 100 MB document as base64 in JSON.
    MCP_MAX_REQUEST_BYTES: int = 140 * 1024 * 1024

    # Upstream microservices this proxy forwards to.
    INGESTION_SERVICE_URL: str = "http://ingestion-service:8000"
    RETRIEVAL_SERVICE_URL: str = "http://retrieval-service:8000"
    REQUEST_TIMEOUT_SECONDS: float = 300.0
    # Sent as X-API-Key to ingestion-/retrieval-service (their API_KEY).
    SERVICE_API_KEY: Optional[str] = None


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
