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
"""KMS packages: upload, deploy and undeploy the validation and import the model through the platform's deployer,
and serve packages to it."""

from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Request, Response
from pydantic import BaseModel, Field, ValidationError

from app.api.manuals import capped_body
from app.api.operator import KMS, KMS_READ
from app.errors import invalid
from app.kms import HISTORY_LIMIT, HISTORY_MAX, MAX_UPLOAD_BODY_BYTES, upload_too_large

router = APIRouter(prefix="/api/kms", tags=["kms"])
# Not under /api: neither the frontend's proxy nor the Ingress forward it. Only the deployer's Job calls it.
internal = APIRouter(prefix="/internal/kms", include_in_schema=False)


class Upload(BaseModel):
    name: str = Field("package.kms.zip", max_length=255)
    data_url: str


class Action(BaseModel):
    target: Literal["validation", "model", "package"]
    action: Literal["deploy", "undeploy", "import", "verify"]
    digest: str | None = None
    dry_run: bool = True


@router.get("", dependencies=[KMS_READ])
async def state(request: Request) -> dict:
    """What each target holds, the uploaded packages, the latest actions, and whether the caller may act."""
    return await request.app.state.kms.state()


@router.post("/packages", dependencies=[KMS])
async def upload(request: Request) -> dict:
    """Keeps a `.kms.zip`; answers its name, version and digest.

    The body is no parameter, so that the route's class has checked the caller before anything of it is read; it is
    then read with a cap.
    """
    body = await capped_body(request, MAX_UPLOAD_BODY_BYTES, upload_too_large)
    try:
        upload = Upload.model_validate_json(body)
    except ValidationError as error:
        errors = error.errors(include_url=False, include_input=False)  # the input may be bytes, and is the caller's
        raise invalid("The upload needs a package name and a data URL.", {"errors": errors}) from None
    return await request.app.state.kms.upload(upload.name, upload.data_url)


@router.delete("/packages/{digest}", dependencies=[KMS])
async def remove(digest: str, request: Request) -> dict:
    """Removes an uploaded package from the list; refused while the validation runs it or an action uses it."""
    return await request.app.state.kms.remove(digest)


@router.post("/actions", dependencies=[KMS])
async def start(body: Action, request: Request) -> dict:
    """Starts the deployer's Job; a dry run unless `dry_run` is false."""
    return await request.app.state.kms.start(body.target, body.action, body.digest, body.dry_run)


@router.get("/history", dependencies=[KMS_READ])
async def history(request: Request, limit: Annotated[int, Query(ge=1, le=HISTORY_MAX)] = HISTORY_LIMIT) -> dict:
    """Every deploy, undeploy and import asked for, also refused and failed ones, newest first: when, who, what, the
    package and the result."""
    return await request.app.state.kms.history(limit)


@router.get("/actions/{job}", dependencies=[KMS_READ])
async def progress(job: str, request: Request) -> dict:
    """The action's steps, log and, once ended, its result."""
    return await request.app.state.kms.progress(job)


@internal.put("/packages/{digest}/prepared", status_code=204)
async def put_build(
    digest: str,
    request: Request,
    authorization: str | None = Header(None),
    x_kms_build_key: str | None = Header(None),
) -> Response:
    """The deployer's build of a package, prepared at upload; deploy Jobs fetch it back."""
    await request.app.state.kms.put_build(digest, authorization, x_kms_build_key, request.stream())
    return Response(status_code=204)


@internal.get("/packages/{digest}/prepared")
async def get_build(digest: str, request: Request, authorization: str | None = Header(None)) -> Response:
    content, key = await request.app.state.kms.get_build(digest, authorization)
    return Response(content, media_type="application/gzip", headers={"X-KMS-Build-Key": key})


@internal.get("/packages/{digest}")
async def package(digest: str, request: Request, authorization: str | None = Header(None)) -> Response:
    content = await request.app.state.kms.serve(digest, authorization)
    return Response(content, media_type="application/zip")
