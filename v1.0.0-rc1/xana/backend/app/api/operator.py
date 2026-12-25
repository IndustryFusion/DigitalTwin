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
"""The requesting operator and each route's class (design decisions 2, 4 and 13).

Every route under `/api` and both WebSockets carry exactly one class, as a dependency: `OPEN`, `SESSION`, `READ`,
`WRITE`, `ADMIN`, `KMS` or `KMS_READ` (the KMS area's reads: a read role, or the KMS deployer's role). With sign-in on,
each but `OPEN` resolves the session cookie to the operator's session, refuses a request without a valid one with 401
(clearing a cookie that names no valid session, and saying which limit ended it, if one did), refuses a change
without the UI's request header with 403 `forbidden`, refuses an operator without the class's role with 403
`unauthorized` naming the roles that may, and makes the operator the current one for the rest of the request, so that
every call it makes to the platform carries their token. All of it before the route does anything. With sign-in off,
no class checks anything.

The WebSockets check the page's `Origin` first, before the handshake is accepted: with sign-in on it must be
PUBLIC_URL's origin or one listed in WS_ALLOWED_ORIGINS, and a missing one is refused; with sign-in off, the live
stream's earlier rule (the `Host` header, or the list).

A route that needs to know who asks declares `operator: Operator` (or reads `current_operator()`): an
`OperatorSession` (subject, username, `realm_roles()`, `client_roles()`, `token()`), or None with sign-in off. See
the backend README, "Sign-in".
`tests/test_route_classes.py` enumerates the app's routes and fails for one without exactly one class.
"""

from __future__ import annotations

from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Depends, WebSocketException
from fastapi.params import Depends as DependsParam
from starlette.requests import HTTPConnection, Request
from starlette.responses import Response

from app.audit import OPERATOR_KEY
from app.auth import (
    READ_ROLES,
    WRITE_ROLE,
    KeycloakSession,
    OperatorSession,
    _current,
    current_operator,
    limit_message,
    set_current_operator,
)
from app.errors import Refused, forbidden, unauthorized
from app.ngsi.contexts import ADMIN_ROLE
from app.ngsi.stream import origin_allowed

REQUEST_HEADER = "X-XANA-Request"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
NO_SESSION = "Sign in first: this needs a valid session."
NO_HEADER = f"A change needs the request header {REQUEST_HEADER}: 1, which the UI sends."
# Closing a WebSocket before it is accepted refuses its handshake; the code is for clients that see it.
NO_SESSION_CODE = 4401
REFUSED_CODE = 4403

OPEN_CLASS = "open"
SESSION_CLASS = "session"
READ_CLASS = "read"
WRITE_CLASS = "write"
ADMIN_CLASS = "admin"
KMS_CLASS = "kms"
KMS_READ_CLASS = "kms_read"
SUPERUSER_CLASS = "superuser"
MANUALS_CLASS = "manuals"
MANUALS_READ_CLASS = "manuals_read"
CLASSES = (
    OPEN_CLASS, SESSION_CLASS, READ_CLASS, WRITE_CLASS, ADMIN_CLASS, KMS_CLASS, KMS_READ_CLASS, SUPERUSER_CLASS,
    MANUALS_CLASS, MANUALS_READ_CLASS,
)  # fmt: skip


def _sessions(connection: HTTPConnection) -> KeycloakSession | None:
    return getattr(connection.app.state, "session", None)


def sign_in_on(connection: HTTPConnection) -> bool:
    sessions = _sessions(connection)
    return bool(sessions is not None and getattr(sessions, "enabled", False))


def session_cookie_name(connection: HTTPConnection) -> str:
    """The session cookie's name, from PUBLIC_URL's scheme; a cookie under the other name is no session."""
    return getattr(_sessions(connection), "session_cookie", "xana_session")


def session_cookie(connection: HTTPConnection) -> str | None:
    return connection.cookies.get(session_cookie_name(connection))


def session_of(connection: HTTPConnection, active: bool = True) -> OperatorSession | None:
    """The valid session the request's cookie names, or None. Refuses nothing. `active`: the request counts as the
    operator's activity for the session's idle limit; only the status doesn't."""
    sessions = _sessions(connection)
    resolve = getattr(sessions, "resolve", None)
    return resolve(session_cookie(connection), active=active) if resolve else None


def no_session(connection: HTTPConnection) -> Refused:
    """The refusal of a request without a valid session: why, when a limit ended the cookie's session, and an order
    to clear a cookie that names no valid session (see `app.api.errors`)."""
    cookie = session_cookie(connection)
    sessions = _sessions(connection)
    ended = sessions.ended_by_limit(cookie) if cookie and hasattr(sessions, "ended_by_limit") else None
    if ended:
        refused = unauthorized(limit_message(ended["reason"], ended["after_s"]), details=ended)
    else:
        refused = unauthorized(NO_SESSION)
    refused.clear_session_cookie = bool(cookie)
    return refused


def check_request_header(connection: HTTPConnection) -> None:
    """A change needs the UI's header: a page of another origin can't send it without a CORS preflight, which the
    backend doesn't grant. The sign-in's start and return are GET navigations, and need none."""
    if connection.scope["type"] != "http" or not sign_in_on(connection):
        return
    if Request(connection.scope).method not in SAFE_METHODS and connection.headers.get(REQUEST_HEADER) != "1":
        raise forbidden(NO_HEADER)


def public_origin(public_url: str | None) -> str | None:
    """PUBLIC_URL's origin as a browser sends it: scheme, host and a port only when it isn't the default."""
    if not public_url:
        return None
    parts = urlsplit(public_url)
    scheme, host = parts.scheme.lower(), (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    port = parts.port
    default = {"http": 80, "https": 443}.get(scheme)
    return f"{scheme}://{host}" if port in (None, default) else f"{scheme}://{host}:{port}"


def stream_origin_allowed(connection: HTTPConnection) -> bool:
    """Whether a WebSocket's page may open it: browsers apply neither the same-origin rule nor CORS to WebSockets,
    and a same-site page's handshake carries the Strict cookie (design 4)."""
    settings = connection.app.state.settings
    origin = connection.headers.get("origin")
    listed = {item.strip() for item in (settings.ws_allowed_origins or "").split(",") if item.strip()}
    if not sign_in_on(connection):
        return origin_allowed(origin, connection.headers.get("host"), settings.ws_allowed_origins)
    if origin is None:
        return False
    return origin == public_origin(settings.public_url) or origin in listed


def _roles_of(operator: OperatorSession) -> list[str]:
    return [*operator.client_roles(), *operator.realm_roles()]


def _needed(kind: str, connection: HTTPConnection) -> tuple[list[str], str] | None:
    """The roles of which the operator needs one for this class, and how to name them; None for no role."""
    sessions = _sessions(connection)
    client = getattr(sessions, "client_id", "scorpio")
    if kind == READ_CLASS:
        return list(READ_ROLES), f"{' or '.join(READ_ROLES)} on client {client}"
    if kind == WRITE_CLASS:
        return [WRITE_ROLE], f"{WRITE_ROLE} on client {client}"
    settings = connection.app.state.settings
    if kind == KMS_CLASS:
        roles = list(dict.fromkeys([settings.kms_admin_role, settings.kms_import_role]))
        return roles, f"the role {' or '.join(roles)}"
    if kind == KMS_READ_CLASS:
        roles = [*READ_ROLES, settings.kms_admin_role]
        return roles, f"{' or '.join(READ_ROLES)} on client {client}, or the role {settings.kms_admin_role}"
    return None


def _may(kind: str, operator: OperatorSession, connection: HTTPConnection) -> tuple[bool, str]:
    if kind == ADMIN_CLASS:
        client = getattr(_sessions(connection), "client_id", "scorpio")
        # On the platform's client only, as the allowed contexts always were.
        return ADMIN_ROLE in operator.client_roles(), f"{ADMIN_ROLE} on client {client}"
    if kind == SUPERUSER_CLASS:
        # The realm role only: a client role of that name is another role.
        role = connection.app.state.settings.tenant_admin_role
        return role in operator.realm_roles(), f"the realm role {role}"
    if kind in (MANUALS_CLASS, MANUALS_READ_CLASS):
        # The manuals: Factory-Admin changes them, Factory-Reader reads them, and a tenant superuser (the realm
        # role only) does both.
        role = connection.app.state.settings.tenant_admin_role
        client = getattr(_sessions(connection), "client_id", "scorpio")
        roles = [WRITE_ROLE] if kind == MANUALS_CLASS else list(READ_ROLES)
        named = f"{' or '.join(roles)} on client {client}, or the realm role {role}"
        return role in operator.realm_roles() or any(r in roles for r in _roles_of(operator)), named
    needed = _needed(kind, connection)
    if needed is None:
        return True, ""
    roles, named = needed
    return any(role in roles for role in _roles_of(operator)), named


async def _check(kind: str, connection: HTTPConnection) -> OperatorSession | None:
    websocket = connection.scope["type"] == "websocket"
    if websocket and not stream_origin_allowed(connection):
        raise WebSocketException(REFUSED_CODE, "This page's origin may not open the stream.")
    if not sign_in_on(connection) or kind == OPEN_CLASS:
        set_current_operator(None)
        return None
    operator = session_of(connection)
    if operator is None:
        if websocket:
            raise WebSocketException(NO_SESSION_CODE, NO_SESSION)
        raise no_session(connection)
    connection.scope[OPERATOR_KEY] = operator
    check_request_header(connection)
    allowed, named = _may(kind, operator, connection)
    if not allowed:
        message = f"Only an operator with {named} can do this."
        if websocket:
            raise WebSocketException(REFUSED_CODE, message)
        raise Refused("unauthorized", message, status=403)
    set_current_operator(operator)
    return operator


def _class(kind: str) -> DependsParam:
    async def check(connection: HTTPConnection) -> OperatorSession | None:
        return await _check(kind, connection)

    check.access_class = kind  # type: ignore[attr-defined]
    check.__name__ = f"{kind}_class"
    return Depends(check)


OPEN = _class(OPEN_CLASS)
SESSION = _class(SESSION_CLASS)
READ = _class(READ_CLASS)
WRITE = _class(WRITE_CLASS)
ADMIN = _class(ADMIN_CLASS)
KMS = _class(KMS_CLASS)
KMS_READ = _class(KMS_READ_CLASS)
SUPERUSER = _class(SUPERUSER_CLASS)
MANUALS = _class(MANUALS_CLASS)
MANUALS_READ = _class(MANUALS_READ_CLASS)


def _requesting_operator() -> OperatorSession | None:
    return current_operator()


# The requesting operator, for a route that needs to know who asks: `operator: Operator`. Its class has found them
# (route dependencies run first); None with sign-in off. Not a class itself: every route still declares one.
Operator = Annotated[OperatorSession | None, Depends(_requesting_operator)]


def access_class(dependency: Any) -> str | None:
    """The class a dependency declares, or None."""
    return getattr(dependency, "access_class", None)


def set_session_cookie(response: Response, connection: HTTPConnection, session_id: str) -> None:
    """HttpOnly, SameSite=Strict, Path=/, no Domain; Secure, and named `__Host-xana_session`, when PUBLIC_URL is
    https (design 11). Never a forwarded header."""
    sessions = _sessions(connection)
    secure = bool(getattr(sessions, "https", False))
    response.set_cookie(
        session_cookie_name(connection), session_id, path="/", httponly=True, samesite="strict", secure=secure
    )


def clear_session_cookie(response: Response, connection: HTTPConnection) -> None:
    secure = bool(getattr(_sessions(connection), "https", False))
    response.delete_cookie(session_cookie_name(connection), path="/", httponly=True, samesite="strict", secure=secure)


class OperatorScope:
    """Every request starts with no operator, and leaves none behind: only a route's class sets one."""

    def __init__(self, app: Any) -> None:
        self._app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self._app(scope, receive, send)
            return
        token = _current.set(None)
        try:
            await self._app(scope, receive, send)
        finally:
            _current.reset(token)
