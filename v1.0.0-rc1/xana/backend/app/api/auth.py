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
"""Sign-in on the identity provider's page, one session per operator and browser. Responses never hold a token, other
than the ID token in the sign-out's end-session address, and only the session cookie holds the session's identifier.

`GET /login` sends the browser to the provider (authorization code flow with PKCE); `GET /callback` is where the
provider sends it back, and starts the session. Both are browser navigations and open, like the configuration and the
status; the sign-out needs a session, like every other route.
"""

import logging

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

from app.api.operator import (
    OPEN,
    SESSION,
    clear_session_cookie,
    session_cookie,
    session_of,
    set_session_cookie,
    sign_in_on,
)
from app.auth import SIGN_IN_TTL_S, SignInFailed, current_operator
from app.errors import conflict

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])
SIGN_IN_COOKIE_PATH = "/api/auth"


@router.get("/config", dependencies=[OPEN])
async def config(request: Request) -> dict:
    return request.app.state.session.config()


@router.get("/status", dependencies=[OPEN])
async def status(request: Request) -> dict:
    """The status of this browser's session; not valid without one, saying which limit ended it, if one did. Asking
    is no activity: the UI asks every minute, so an open tab would otherwise keep a session alive for ever."""
    operator = session_of(request, active=False)
    if operator is not None:
        return operator.status()
    sessions = request.app.state.session
    ended_by_limit = getattr(sessions, "ended_by_limit", None)
    return sessions.no_session(ended_by_limit(session_cookie(request)) if ended_by_limit else None)


def _sign_in_cookie(response: Response, request: Request, value: str | None) -> None:
    """Sets (or, without a value, clears) the sign-in cookie: HttpOnly, SameSite=Lax so that it comes back from the
    provider's site, for `/api/auth` only, 10 minutes; Secure and `__Secure-xana_signin` when PUBLIC_URL is https."""
    sessions = request.app.state.session
    options = {"path": SIGN_IN_COOKIE_PATH, "httponly": True, "samesite": "lax", "secure": sessions.https}
    if value is None:
        response.delete_cookie(sessions.sign_in_cookie, **options)
    else:
        response.set_cookie(sessions.sign_in_cookie, value, max_age=SIGN_IN_TTL_S, **options)


@router.get("/login", dependencies=[OPEN])
async def login(request: Request, return_to: str | None = Query(None)) -> Response:
    """Sends the browser to the identity provider's sign-in page. The pending sign-in goes into the browser's sign-in
    cookie, encrypted; nothing is kept here. The session this browser holds, whose Strict cookie comes with this
    navigation from XANA's own page but not with the return from the provider's site, ends once the new one is
    granted."""
    sessions = request.app.state.session
    if not sign_in_on(request):
        raise conflict("Sign-in is not enabled on this backend.")
    sealed, address = sessions.begin_sign_in(return_to, replacing=session_cookie(request))
    response = RedirectResponse(address, status_code=302)
    _sign_in_cookie(response, request, sealed)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/callback", dependencies=[OPEN])
async def callback(
    request: Request,
    code: str | None = Query(None),
    state: str | None = Query(None),
    error: str | None = Query(None),
) -> Response:
    """Where the identity provider sends the browser back: completes the sign-in this browser started, and sends it
    to the requested screen, or to the sign-in screen with the kind of failure. Never logs the code or a token."""
    sessions = request.app.state.session
    if not sign_in_on(request):
        raise conflict("Sign-in is not enabled on this backend.")
    cookie = request.cookies.get(sessions.sign_in_cookie)
    try:
        operator, return_to = await sessions.complete_sign_in(cookie, state, code, error)
    except SignInFailed as failed:
        log.warning("A sign-in failed (%s): %s.", failed.kind, failed)
        response = RedirectResponse(f"/?signin_error={failed.kind}", status_code=302)
    else:
        response = RedirectResponse(return_to, status_code=302)
        set_session_cookie(response, request, operator.id)
    _sign_in_cookie(response, request, None)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/logout", dependencies=[SESSION])
async def logout(request: Request) -> Response:
    """Ends this browser's session, at the backend and at the provider, and answers the provider's end-session
    address (`end_session_url`), where the browser goes so that the provider's own session ends there too. Other
    operators stay signed in. The answer holds the session's ID token (`id_token_hint`), so no cache keeps it."""
    sessions = request.app.state.session
    operator = current_operator()
    end_session_url = None
    if operator is not None:
        end_session_url = sessions.end_session_url(operator)
        await sessions.logout(operator)
    response = JSONResponse({"end_session_url": end_session_url})
    response.headers["Cache-Control"] = "no-store"
    clear_session_cookie(response, request)
    return response
