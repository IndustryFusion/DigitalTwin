#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

"""Stream processing, read-only: Flink, its jobs' backpressure and exceptions, and Kafka consumer lag. Only GET."""

from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api.operator import READ
from app.streaming import EXCEPTIONS_LIMIT, EXCEPTIONS_MAX

router = APIRouter(prefix="/api/streaming", tags=["streaming"])


@router.get("/flink", dependencies=[READ])
async def flink(request: Request, fresh: bool = False) -> dict:
    """The Flink cluster, its jobs and statement sets, and the health of stream processing."""
    return await request.app.state.streaming.overview(fresh=fresh)


@router.get("/flink/jobs/{job_id}/backpressure", dependencies=[READ])
async def backpressure(job_id: str, request: Request, fresh: bool = False) -> dict:
    """Backpressure of every vertex of one job, the most backpressured first."""
    return await request.app.state.streaming.backpressure(job_id, fresh=fresh)


@router.get("/flink/jobs/{job_id}/exceptions", dependencies=[READ])
async def exceptions(
    job_id: str,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=EXCEPTIONS_MAX)] = EXCEPTIONS_LIMIT,
    fresh: bool = False,
) -> dict:
    """One job's exceptions, newest first (at most `limit`), and how often Flink restarted it."""
    return await request.app.state.streaming.exceptions(job_id, limit, fresh=fresh)


@router.get("/kafka/lag", dependencies=[READ])
async def kafka_lag(request: Request, fresh: bool = False) -> dict:
    """Per KafkaTopic resource of the platform's namespace: end offsets and the lag of each consumer."""
    return await request.app.state.streaming.lag(fresh=fresh)
