# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Process entrypoint for the ingestion microservice REST API."""

from __future__ import annotations

import uvicorn

from common_lib.logger import get_logger
from common_lib.settings import settings

logger = get_logger("ingestion.main")


def main() -> None:
    """Run the FastAPI app with uvicorn."""
    logger.info(
        "Starting ingestion-service on http://%s:%d", settings.HOST, settings.PORT
    )
    uvicorn.run(
        "src.api:app",
        host=settings.HOST,
        port=settings.PORT,
        log_level=settings.LOG_LEVEL.lower(),
    )


if __name__ == "__main__":
    main()
