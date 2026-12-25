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
"""User management for a tenant superuser (`tenant-user-management`).

The guards, in their order (design 6): the routes' class `superuser`, before any of this runs: no session → 401, not
a tenant superuser → 403, recorded by the audit log as every refused request; user management off → `conflict` (`GET`
answers `configured: false`); a change by a caller whose token names no `sub` → `conflict`; then, in
`app.users.service`, an unknown role set → `invalid`, a service account → `not_found`, a tenant superuser, a holder of
a `realm-management` role or the caller → `conflict`. Every change and every refusal of a superuser's change is
recorded here; the answer never waits for the record's row.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Body, Request
from starlette.background import BackgroundTask
from starlette.responses import JSONResponse, Response

from app.api.errors import refused_response
from app.api.operator import SUPERUSER, Operator
from app.auth import OperatorSession
from app.errors import Refused, conflict, invalid
from app.users.service import MAX_PAGE_SIZE, MAX_SEARCH, NO_SUBJECT, PAGE_SIZE, Act, UserManagement

router = APIRouter(prefix="/api/users", tags=["users"], dependencies=[SUPERUSER])

Work = Callable[[UserManagement, Act], Awaitable[tuple[int, dict[str, Any] | None]]]
OptionalBody = Annotated[Any, Body()]


def _users(request: Request) -> UserManagement:
    return request.app.state.users


def _check_on(users: UserManagement) -> None:
    if users.off_reason:
        raise conflict(users.off_reason)


def _int(value: str | None, name: str, default: int, low: int, high: int | None = None) -> int:
    if value is None or value == "":
        return default
    try:
        number = int(value)
    except ValueError:
        raise invalid(f"{name} must be a whole number.") from None
    if number < low or (high is not None and number > high):
        limit = f"from {low} to {high}" if high is not None else f"at least {low}"
        raise invalid(f"{name} must be {limit}.")
    return number


@router.get("")
async def list_users(request: Request) -> dict:
    """The realm's users with their role sets, a page at a time (`first`, `max` up to 100, `search`)."""
    users = _users(request)
    if users.off_reason:
        return users.not_configured()
    query = request.query_params
    first = _int(query.get("first"), "first", 0, 0)
    most = _int(query.get("max"), "max", PAGE_SIZE, 1, MAX_PAGE_SIZE)
    search = (query.get("search") or "").strip() or None
    if search and len(search) > MAX_SEARCH:
        raise invalid(f"The search text may be at most {MAX_SEARCH} characters long.")
    return await users.list(first, most, search)


@router.get("/actions")
async def actions(request: Request) -> dict:
    """The latest 50 entries of the record, newest first."""
    users = _users(request)
    _check_on(users)
    return await users.record.recent()


def _outcome(refused: Refused, act: Act) -> str:
    return "failed" if act.changed or refused.kind == "unavailable" else "refused"


async def _change(
    request: Request, operator: OperatorSession | None, action: str, target_id: str | None, work: Work
) -> Response:
    users = _users(request)
    act = Act(action, target_id)

    def note(outcome: str, message: str | None = None) -> dict[str, Any]:
        return users.record.note(
            operator_id=operator.subject if operator else None,
            operator_username=operator.username if operator else None,
            action=act.action,
            target_id=act.target_id,
            target_username=act.target_username,
            sets_before=act.sets_before,
            sets_after=act.sets_after,
            roles_granted=act.granted,
            roles_removed=act.removed,
            outcome=outcome,
            message=message,
        )

    try:
        _check_on(users)
        if operator is not None and not operator.subject:
            # Without the caller's id XANA couldn't keep them from changing themselves.
            raise conflict(NO_SUBJECT)
        status, answer = await work(users, act)
    except Refused as refused:
        response = refused_response(refused)
        response.background = BackgroundTask(users.record.store, note(_outcome(refused, act), refused.message))
        return response
    except asyncio.CancelledError:
        users.record.store_later(note("failed", "The request was cancelled, e.g. by a shutdown."))
        raise
    except Exception as error:
        users.record.store_later(note("failed", type(error).__name__))
        raise
    stored = BackgroundTask(users.record.store, note("succeeded", act.notice))
    if answer is None:
        return Response(status_code=status, background=stored)
    # A temporary password may be in it: nothing on the way may keep the answer.
    return JSONResponse(answer, status_code=status, background=stored, headers={"Cache-Control": "no-store"})


def _caller(operator: OperatorSession | None) -> str | None:
    return operator.subject if operator else None


@router.post("", status_code=201)
async def create_user(request: Request, operator: Operator, body: OptionalBody = None) -> Response:
    """Creates an enabled user with a temporary password, answered once, and the chosen role sets."""

    async def work(users: UserManagement, act: Act) -> tuple[int, dict[str, Any] | None]:
        return 201, await users.create(act, body)

    return await _change(request, operator, "create", None, work)


@router.put("/{user_id}/roles")
async def set_roles(user_id: str, request: Request, operator: Operator, body: OptionalBody = None) -> Response:
    """Makes the user hold exactly the chosen role sets; other roles stay."""

    async def work(users: UserManagement, act: Act) -> tuple[int, dict[str, Any] | None]:
        return 200, await users.set_roles(act, user_id, body, _caller(operator))

    return await _change(request, operator, "roles", user_id, work)


@router.post("/{user_id}/disable")
async def disable_user(user_id: str, request: Request, operator: Operator) -> Response:
    """Disables the user and ends their sessions; their roles stay."""

    async def work(users: UserManagement, act: Act) -> tuple[int, dict[str, Any] | None]:
        return 200, await users.set_enabled(act, user_id, False, _caller(operator))

    return await _change(request, operator, "disable", user_id, work)


@router.post("/{user_id}/enable")
async def enable_user(user_id: str, request: Request, operator: Operator) -> Response:
    async def work(users: UserManagement, act: Act) -> tuple[int, dict[str, Any] | None]:
        return 200, await users.set_enabled(act, user_id, True, _caller(operator))

    return await _change(request, operator, "enable", user_id, work)


@router.post("/{user_id}/reset-password")
async def reset_password(user_id: str, request: Request, operator: Operator) -> Response:
    """A new temporary password, answered once; the user's sessions end."""

    async def work(users: UserManagement, act: Act) -> tuple[int, dict[str, Any] | None]:
        return 200, await users.reset_password(act, user_id, _caller(operator))

    return await _change(request, operator, "reset_password", user_id, work)


@router.delete("/{user_id}", status_code=204)
async def delete_user(user_id: str, request: Request, operator: Operator, body: OptionalBody = None) -> Response:
    """Deletes the user when the body's `confirm` is its username."""

    async def work(users: UserManagement, act: Act) -> tuple[int, dict[str, Any] | None]:
        await users.delete(act, user_id, body, _caller(operator))
        return 204, None

    return await _change(request, operator, "delete", user_id, work)
