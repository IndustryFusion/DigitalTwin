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
"""The machine manuals of the operator's realm: list, upload, describe, delete and test the search.

Reading (MANUALS_READ): Factory-Admin or Factory-Reader, or a tenant superuser. Changing (MANUALS): Factory-Admin,
or a tenant superuser. The realm is the deployment's; no request names it.
"""

from collections.abc import Callable

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field, ValidationError

from app.api.operator import MANUALS, MANUALS_READ
from app.errors import Refused, invalid
from app.manuals import MAX_BODY_BYTES, body_too_large

router = APIRouter(prefix="/api/manuals", tags=["manuals"])


class Upload(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    data_url: str


class Description(BaseModel):
    description: str = Field(max_length=4000)


class Search(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    limit: int = Field(8, ge=1, le=20)


@router.get("", dependencies=[MANUALS_READ])
async def documents(request: Request) -> list[dict]:
    """The realm's documents: ready, being ingested, or failed with the reason."""
    return await request.app.state.manuals.documents()


@router.post("", dependencies=[MANUALS], status_code=202)
async def upload(request: Request) -> dict:
    """Starts the ingestion of a PDF, Word, PowerPoint, HTML or Markdown file; answers the job to follow.

    The body is no parameter, so that the route's class has checked the caller before anything of it is read; it is
    then read with a cap.
    """
    body = await capped_body(request, MAX_BODY_BYTES)
    try:
        upload = Upload.model_validate_json(body)
    except ValidationError as error:
        errors = error.errors(include_url=False, include_input=False)  # the input may be bytes, and is the caller's
        raise invalid("The upload needs a file name and a data URL.", {"errors": errors}) from None
    return await request.app.state.manuals.upload(upload.name, upload.data_url)


async def capped_body(request: Request, limit: int, too_large: Callable[[], Refused] = body_too_large) -> bytes:
    """The body, refused with `too_large` (413) when its declared length passes `limit`, or once the bytes read do."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise too_large()
    read = bytearray()
    async for chunk in request.stream():
        read.extend(chunk)
        if len(read) > limit:
            raise too_large()
    return bytes(read)


@router.get("/jobs/{job_id}", dependencies=[MANUALS_READ])
async def job(job_id: str, request: Request) -> dict:
    """How an ingestion goes: queued, processing with its progress, done with its chunks, or failed with why."""
    return await request.app.state.manuals.job(job_id)


@router.put("/{name}/description", dependencies=[MANUALS], status_code=204)
async def describe(name: str, body: Description, request: Request) -> Response:
    """What the document covers, for example the machine type; the agent chooses its documents by it."""
    await request.app.state.manuals.describe(name, body.description)
    return Response(status_code=204)


@router.delete("/{name}", dependencies=[MANUALS], status_code=204)
async def delete(name: str, request: Request) -> Response:
    """Removes the document; the agent no longer finds its passages."""
    await request.app.state.manuals.delete(name)
    return Response(status_code=204)


@router.post("/search", dependencies=[MANUALS_READ])
async def search(body: Search, request: Request) -> list[dict]:
    """The passages the agent would find for this text, best first. Reads only."""
    return await request.app.state.manuals.search(body.text, body.limit)
