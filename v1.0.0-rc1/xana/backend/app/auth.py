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
"""The operators' sessions with the identity provider.

Operators sign in on the identity provider's own page: the OpenID Connect authorization code flow with PKCE, on the
confidential operator client (`KEYCLOAK_OPERATOR_CLIENT_ID`). `begin_sign_in` puts the pending sign-in (state, nonce,
PKCE verifier, return address, the browser's session) into the browser's sign-in cookie, encrypted and authenticated
with a key made at start, and keeps nothing itself; `complete_sign_in` decodes it, checks the return, exchanges the
code for tokens and verifies them (`app.tokens`). The backend never sees a password.

One session per operator and browser, held in memory only, under a random identifier that only that browser holds,
in a cookie. At most 5 per operator and 200 in all. Each session keeps its own tokens fresh. See
`gh-36-operator-sessions`' design for why, and what it means.

A request's operator is in a context variable, set for each request under `/api` (see `app.api.operator`). The
token callables handed to the platform's clients read it, so every call a request makes carries the token of the
operator who made it. Code outside a request (startup, the machine watch, live updates, triggered runs) has no
operator, and so no operator's token.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import contextvars
import hashlib
import hmac
import json
import logging
import secrets
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken

from app.audit import audit
from app.config import Settings
from app.errors import conflict
from app.tokens import (
    ACCESS_TOKEN,
    ID_TOKEN,
    KeyCache,
    KeysUnavailable,
    TokenRejected,
    TokenVerifier,
    certs_url,
    realm_issuers,
)

log = logging.getLogger(__name__)

REFRESH_MARGIN_S = 60
# A refresh that can't reach the provider is tried again this often while the access token is still valid.
REFRESH_RETRY_S = 12
PROVIDER_TIMEOUT_S = 10
PROVIDER = "Keycloak"
# At most this many sessions per operator (`sub`), whose sixth sign-in ends their own least recently used one, and
# in all, beyond which a sign-in that would add one is refused as `busy` (design decision 12).
MAX_SESSIONS_PER_SUBJECT = 5
MAX_SESSIONS = 200
# The cookies' names follow PUBLIC_URL's scheme (design decision 11): with the prefixes on https, which browsers
# accept only from a secure page, and `__Host-` only without a Domain and for the path /.
SESSION_COOKIE_HTTPS = "__Host-xana_session"
SESSION_COOKIE_HTTP = "xana_session"
SIGN_IN_COOKIE_HTTPS = "__Secure-xana_signin"
SIGN_IN_COOKIE_HTTP = "xana_signin"
# 256 bits.
SESSION_ID_BYTES = 32
# Why a session ended by itself, as the next request with its cookie is told (details.reason), and the status.
SESSION_IDLE = "session_idle"
SESSION_EXPIRED = "session_expired"
# The background refresh wakes at least this long after it last looked; also for a limit already near.
MIN_WAKE_S = 1.0
# A sign-in started and not yet returned from the identity provider: how long it may take.
SIGN_IN_TTL_S = 600
# Completed sign-ins remembered against a replay of their return, until they expire.
MAX_COMPLETED_SIGN_INS = 1000
# At most this many code exchanges with the provider at once; a return beyond ends on `unavailable`.
MAX_EXCHANGES = 8
# The longest return address accepted.
MAX_RETURN_TO = 1024
# Where the identity provider sends the browser back, under PUBLIC_URL.
CALLBACK_PATH = "/api/auth/callback"
# Why a sign-in failed, as the UI is told (`/?signin_error=<kind>`); the UI words them, never the provider.
SIGN_IN_DENIED = "denied"
SIGN_IN_STATE = "state"
SIGN_IN_UNAVAILABLE = "unavailable"
SIGN_IN_BUSY = "busy"
SIGN_IN_FAILED = "failed"

SignInHook = Callable[[], Awaitable[None]]


# The roles that may read, and the one that may change, the factory's data: the context broker's check, which takes
# them on the platform's client or as realm roles. The broker knows no writer role.
READ_ROLES = ("Factory-Admin", "Factory-Reader")
WRITE_ROLE = "Factory-Admin"
# The role the context broker asks, besides Factory-Admin, to create, renew and delete a subscription. Factory-Reader
# may list subscriptions but not keep one.
SUBSCRIBE_ROLE = "Subscriber"


def subscription_roles(client_id: str) -> str:
    """What the service client needs for the subscriptions it keeps: to read and to subscribe, on the platform's
    client. On the platform, its client `xana` holds both."""
    return f"Factory-Reader and {SUBSCRIBE_ROLE}, or {WRITE_ROLE}, on client {client_id}"


@dataclass
class _Tokens:
    access: str
    refresh: str | None
    expires_at: float
    # The ID token, for the provider's end-session address (`id_token_hint`); a refresh may bring a new one.
    id_token: str | None = None


class SignInFailed(Exception):
    """A sign-in that ends on the sign-in screen, with one of the SIGN_IN_* kinds. The message names no value."""

    def __init__(self, kind: str, why: str) -> None:
        super().__init__(why)
        self.kind = kind


class RefreshRefused(Exception):
    """The provider refused a refresh (`invalid_grant`, 401, `invalid_client`, any 4xx): the session is over."""


class ProviderUnreachable(Exception):
    """The provider could not be reached, or answered with a 5xx: worth another try while the token lasts."""


def pkce_challenge(verifier: str) -> str:
    """The S256 code challenge of a PKCE verifier (RFC 7636): base64url of its SHA-256, without padding."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _fully_decoded(value: str) -> str:
    """The value percent-decoded until nothing changes (bounded, as each round shortens it)."""
    for _ in range(len(value)):
        decoded = unquote(value)
        if decoded == value:
            break
        value = decoded
    return value


def _a_path_of_ours(value: str) -> bool:
    if not value.startswith("/") or value.startswith("//"):
        return False
    if "\\" in value or any(ord(c) < 0x20 or ord(c) == 0x7F for c in value):
        return False
    parts = urlsplit(value)
    return not parts.scheme and not parts.netloc


def safe_return_to(value: str | None) -> str:
    """Where to send the browser after the sign-in: a path of XANA's own origin, else `/`, so that the sign-in
    can't be used to send anyone to another site. Checked as given and fully percent-decoded: a browser strips tabs
    and line breaks from an address, and a later hop may decode `%2F` once more."""
    if not value or len(value) > MAX_RETURN_TO:
        return "/"
    if not _a_path_of_ours(value) or not _a_path_of_ours(_fully_decoded(value)):
        return "/"
    return value


def _duration(seconds: int) -> str:
    for unit, size in (("hour", 3600), ("minute", 60), ("second", 1)):
        if seconds % size == 0:
            count = seconds // size
            return f"{count} {unit}{'' if count == 1 else 's'}"
    return f"{seconds} seconds"  # pragma: no cover - every whole number is a whole number of seconds


def limit_message(reason: str, after_s: int) -> str:
    """What the operator reads when a limit has ended their session."""
    if reason == SESSION_IDLE:
        return f"Your session ended after {_duration(after_s)} without activity. Sign in again."
    return f"Your session ended {_duration(after_s)} after you signed in. Sign in again."


def _same_user(subject: str, claims: dict[str, Any]) -> None:
    """The tokens of one session name one user (OpenID Connect Core 3.1.3.7 and 12.2)."""
    if str(claims.get("sub") or "") != subject:
        raise TokenRejected("it names another user than the session's other tokens")


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _roles(holder: Any) -> list[str]:
    roles = holder.get("roles") if isinstance(holder, dict) else None
    return [role for role in roles if isinstance(role, str)] if isinstance(roles, list) else []


# The requesting operator ----------------------------------------------------------------------------------------

_current: contextvars.ContextVar[OperatorSession | None] = contextvars.ContextVar("xana_operator", default=None)


def current_operator() -> OperatorSession | None:
    """The session of the operator whose request this is, or None: outside a request, or with sign-in off."""
    return _current.get()


def set_current_operator(operator: OperatorSession | None) -> None:
    """For the rest of this request. Only `app.api.operator` sets it this way."""
    _current.set(operator)


@contextlib.contextmanager
def acting_as(operator: OperatorSession | None) -> Iterator[None]:
    """Runs a block as `operator`: what it calls on the platform carries that operator's token while their session
    lasts, and none after it ends."""
    token = _current.set(operator)
    try:
        yield
    finally:
        _current.reset(token)


class OperatorSession:
    """One operator's session in one browser: their tokens, kept fresh until it ends.

    The identifier is only for the cookie. Neither it nor a token is in the session's text, so neither reaches a log
    line by accident. The claims are those of the verified access token.
    """

    def __init__(self, store: KeycloakSession, tokens: _Tokens, claims: dict[str, Any]) -> None:
        self.id = secrets.token_urlsafe(SESSION_ID_BYTES)
        self._store = store
        self._tokens: _Tokens | None = tokens
        self._claims: dict[str, Any] = {}
        self._task: asyncio.Task[None] | None = None
        self._changing = asyncio.Lock()  # refresh and ending, one at a time
        self._ended = asyncio.Event()
        self._reading_lost = asyncio.Event()  # a refresh showed no read role any more
        # The limits on the session's life (design 8): sign-in, and the last request that counts as activity.
        self.signed_in_at = self.last_active = store.clock()
        self._learn(claims)

    def __repr__(self) -> str:
        return f"OperatorSession(username={self.username!r})"

    __str__ = __repr__

    def _learn(self, claims: dict[str, Any]) -> None:
        self._claims = claims
        self.subject = str(claims.get("sub") or "")
        self.username = str(claims.get("preferred_username") or "")
        # Whose session it is, for the limit per operator.
        self.subject_key = self.subject or self.username
        # The provider's own session in the browser, which every sign-in there shares until a sign-out.
        self.provider_session = _text(claims.get("sid"))
        if self.may_read_data():
            self._reading_lost.clear()
        else:
            self._reading_lost.set()

    @property
    def ended(self) -> bool:
        return self._ended.is_set()

    @property
    def no_longer_reading(self) -> bool:
        """The session has ended, or a refresh showed no read role any more."""
        return self._ended.is_set() or self._reading_lost.is_set()

    async def wait_no_longer_reading(self) -> None:
        """Returns once the session has ended or a refresh shows no read role any more: what a stream lasts for."""
        waits = {asyncio.ensure_future(event.wait()) for event in (self._ended, self._reading_lost)}
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for wait in waits:
                wait.cancel()

    def token(self) -> str | None:
        """The current access token, or None once the session has ended or the token has run out."""
        tokens = self._tokens
        if self.ended or tokens is None or tokens.expires_at <= self._store.clock():
            return None
        return tokens.access

    @property
    def valid(self) -> bool:
        return self.token() is not None

    def _deadlines(self) -> tuple[float, float]:
        """When the session reaches its idle limit, and its absolute one, on the store's clock."""
        return self.last_active + self._store.idle_s, self.signed_in_at + self._store.max_s

    def limit_reached(self) -> str | None:
        """Which limit the session is past, the one it reached first, or None."""
        idle_at, max_at = self._deadlines()
        now = self._store.clock()
        if now <= min(idle_at, max_at):
            return None
        return SESSION_EXPIRED if max_at <= idle_at else SESSION_IDLE

    def next_limit_at(self) -> float:
        return min(self._deadlines())

    def claims(self) -> dict[str, Any]:
        """The verified claims of the current access token; none once the session has ended."""
        return self._claims if self.valid else {}

    def realm_roles(self) -> list[str]:
        return _roles(self.claims().get("realm_access"))

    def client_roles(self) -> list[str]:
        """The operator's roles on the platform's client."""
        access = self.claims().get("resource_access")
        return _roles(access.get(self._store.client_id) if isinstance(access, dict) else None)

    def data_roles(self) -> list[str]:
        """The operator's roles that the broker checks: on the platform's client and in the realm."""
        return [*self.client_roles(), *self.realm_roles()]

    def may_read_data(self) -> bool:
        return any(role in READ_ROLES for role in self.data_roles())

    def may_write_data(self) -> bool:
        return WRITE_ROLE in self.data_roles()

    def may_manage_users(self) -> bool:
        """Whether the operator is a tenant superuser: the realm role only, never a client role of that name. It
        gives no right on the factory's data."""
        return self._store.tenant_admin_role in self.realm_roles()

    def company_id(self) -> str | None:
        return _text(self.claims().get("ifric_company_id"))

    def data_rights(self) -> dict[str, Any] | None:
        if not self.valid:
            return None
        return {
            # Who it is, so that the health report never gives one operator another's access.
            "operator": self.subject or self.username,
            "read": self.may_read_data(),
            "write": self.may_write_data(),
            "read_role": self._store.read_role(),
            "write_role": self._store.write_role(),
        }

    def status(self) -> dict[str, Any]:
        tokens = self._tokens
        if not self.valid or tokens is None:
            return self._store.no_session()
        claims = self.claims()
        return {
            "valid": True,
            "user": {
                "username": str(claims.get("preferred_username", "")),
                "name": str(claims.get("name") or claims.get("preferred_username", "")),
                "email": str(claims.get("email", "")),
            },
            "factory_id": _text(claims.get("ifric_factory_id")) or self._store.factory_id,
            "company_id": self.company_id(),
            "token_expires_in_s": max(0, round(tokens.expires_at - self._store.clock())),
            # When the session ends without activity, and at the latest (design 8). The status is no activity.
            "session_idle_expires_in_s": max(0, round(self._deadlines()[0] - self._store.clock())),
            "session_expires_in_s": max(0, round(self._deadlines()[1] - self._store.clock())),
            # Whether the operator may read the factory's data: the broker refuses everyone else.
            "may_read_data": self.may_read_data(),
            "read_role": self._store.read_role(),
            "may_write_data": self.may_write_data(),
            "write_role": self._store.write_role(),
            # Whether the operator may manage the realm's users (tenant-user-management).
            "may_manage_users": self.may_manage_users(),
            "manage_users_role": self._store.manage_users_role(),
        }

    # Keeping it fresh ---------------------------------------------------------------------------

    def _start(self) -> None:
        # In a context of its own: the refresh belongs to no request.
        self._task = asyncio.create_task(self._keep_fresh(), name="operator session", context=contextvars.Context())

    async def _stop_refresh(self) -> None:
        task, self._task = self._task, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            await asyncio.wait({task})

    async def _keep_fresh(self) -> None:
        """Refreshes the token before it runs out, while the session is within its limits (design 14). The refresh
        is no activity: once a limit is reached, the session ends here instead of being refreshed again. A refusal
        ends the session at once; a provider that can't be reached is tried again every `retry_s` while the access
        token is still valid, and the session ends when it runs out."""
        retrying = False
        while (tokens := self._tokens) is not None and not self.ended:
            now = self._store.clock()
            if retrying:
                refresh_in = min(self._store.retry_s, max(0.0, tokens.expires_at - now))
            else:
                refresh_in = max(MIN_WAKE_S, tokens.expires_at - now - REFRESH_MARGIN_S)
            limit_in = max(MIN_WAKE_S, self.next_limit_at() - now)
            await self._store.sleep(min(refresh_in, limit_in))
            if (reason := self.limit_reached()) is not None:
                log.info("A session ended: %s.", "idle for too long" if reason == SESSION_IDLE else "its longest")
                await self._store.expire(self, reason)
                return
            if limit_in < refresh_in:
                continue  # woke for a limit that activity has moved on; the refresh isn't due yet
            if retrying and (current := self._tokens) is not None and current.expires_at <= self._store.clock():
                log.warning("A session ended: its token ran out while the identity provider could not be reached.")
                await self._store.end(self, outcome="provider_unreachable")
                return
            outcome = await self._refresh()
            if outcome == "granted":
                retrying = False
            elif outcome == "unreachable":
                retrying = True
            else:
                await self._store.end(self, at_provider=outcome == "rejected", outcome=f"refresh_{outcome}")
                return

    async def _refresh(self) -> str:
        """`granted`, `refused` (by the provider), `rejected` (a token failed its checks) or `unreachable`."""
        async with self._changing:
            if self._tokens is None or self.ended:
                return "granted"  # signed out in the meantime: nothing to do
            try:
                tokens, claims = await self._store.refresh(self._tokens.refresh or "", self.subject)
            except RefreshRefused as refused:
                log.warning("A session ended: the identity provider refused its refresh (%s).", refused)
                return "refused"
            except TokenRejected as rejected:
                log.warning("A session ended: its refreshed token failed a check (%s).", rejected)
                return "rejected"
            except (httpx.HTTPError, ProviderUnreachable, KeysUnavailable) as error:
                log.warning("Token refresh failed, tried again shortly: %s.", type(error).__name__)
                return "unreachable"
            if self.ended:
                return "granted"  # a limit ended it meanwhile
            if tokens.id_token is None:
                tokens.id_token = self._tokens.id_token
            # Always the new refresh token: with rotation on, the provider has revoked the old one.
            self._tokens = tokens
            self._learn(claims)
            return "granted"


class KeycloakSession:
    """The sessions of every signed-in operator, and the requesting operator's view of them.

    `token`, `status`, `client_roles`, `data_roles`, `may_write_data` and `data_rights` answer for the operator whose
    request is being handled, and as nobody signed in outside a request.
    """

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.time,
        retry_s: float = REFRESH_RETRY_S,
    ) -> None:
        self._s = settings
        self._transport = transport
        self._http: httpx.AsyncClient | None = None
        self.clock = clock
        self.retry_s = retry_s
        # How the refreshes wait; a test's clock may wait its own way.
        self.sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
        # Least recently used first.
        self._sessions: OrderedDict[str, OperatorSession] = OrderedDict()
        self.on_sign_in: list[SignInHook] = []
        self.idle_s = settings.session_idle_timeout_s
        self.max_s = settings.session_max_lifespan_s
        # Which limit ended the latest sessions that ended by one, by identifier, so that the next request with that
        # cookie, or the status, can say why. As many as there can be sessions.
        self._ended_by_limit: OrderedDict[str, str] = OrderedDict()
        # The provider calls of sessions a request found past a limit, which end after the request.
        self._ending: set[asyncio.Task[None]] = set()
        # The pending sign-ins live in the browsers' cookies, under this process's key; a restart makes them unusable,
        # as it ends the sessions anyway. Remembered here are only the completed ones, until they expire.
        self._sealer = Fernet(Fernet.generate_key())
        self._completed: OrderedDict[str, float] = OrderedDict()
        self._exchanging = 0
        self.verifier: TokenVerifier | None = None
        if settings.keycloak_url:
            keys = KeyCache(certs_url(settings.keycloak_url, settings.keycloak_realm), self.http, clock)
            self.verifier = TokenVerifier(
                keys, realm_issuers(settings.keycloak_url, settings.keycloak_public_url, settings.keycloak_realm)
            )

    def http(self) -> httpx.AsyncClient:
        """The backend's client for the provider: certificates are always verified."""
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(timeout=PROVIDER_TIMEOUT_S, transport=self._transport)
        return self._http

    @property
    def enabled(self) -> bool:
        return bool(self._s.keycloak_url)

    @property
    def client_id(self) -> str:
        return self._s.keycloak_client_id

    @property
    def factory_id(self) -> str | None:
        return self._s.factory_id

    @property
    def operator_client_id(self) -> str:
        """The client operators sign in through; `client_id` is the platform's, whose roles are read."""
        return self._s.keycloak_operator_client_id

    @property
    def redirect_uri(self) -> str:
        return f"{(self._s.public_url or '').rstrip('/')}{CALLBACK_PATH}"

    @property
    def https(self) -> bool:
        """Whether browsers reach XANA over HTTPS, as PUBLIC_URL says, and never a forwarded header."""
        return (self._s.public_url or "").lower().startswith("https://")

    @property
    def session_cookie(self) -> str:
        return SESSION_COOKIE_HTTPS if self.https else SESSION_COOKIE_HTTP

    @property
    def sign_in_cookie(self) -> str:
        return SIGN_IN_COOKIE_HTTPS if self.https else SIGN_IN_COOKIE_HTTP

    def _realm_path(self, base: str | None) -> str:
        return f"{(base or '').rstrip('/')}/realms/{self._s.keycloak_realm}"

    def _browser_endpoint(self, endpoint: str) -> str:
        """An endpoint the browser is sent to: under the provider's address as browsers reach it."""
        return f"{self._realm_path(self._s.keycloak_browser_url)}/protocol/openid-connect/{endpoint}"

    def config(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "provider": PROVIDER}

    def read_role(self) -> str:
        """The roles that may read the factory's data, as operators read them."""
        return f"{' or '.join(READ_ROLES)} on client {self.client_id}"

    def write_role(self) -> str:
        """The role that may change the factory's data, as operators read it."""
        return f"{WRITE_ROLE} on client {self.client_id}"

    @property
    def tenant_admin_role(self) -> str:
        return self._s.tenant_admin_role

    def manage_users_role(self) -> str:
        """The role that may manage users, as operators read it."""
        return f"realm role {self.tenant_admin_role}"

    def no_session(self, ended: dict[str, Any] | None = None) -> dict[str, Any]:
        """The status without a valid session; `ended` says which limit ended the session the cookie names, if one
        did (see `ended_by_limit`)."""
        return {
            "valid": False,
            "user": None,
            "factory_id": None,
            "company_id": None,
            "token_expires_in_s": None,
            "session_idle_expires_in_s": None,
            "session_expires_in_s": None,
            "ended": ended,
            "may_read_data": None,
            "read_role": self.read_role(),
            "may_write_data": None,
            "write_role": self.write_role(),
            "may_manage_users": False,
            "manage_users_role": self.manage_users_role(),
        }

    @property
    def count(self) -> int:
        """How many sessions there are. (Not `len`: a store without sessions is still a store.)"""
        return len(self._sessions)

    # The requesting operator ----------------------------------------------------------------------

    def token(self) -> str | None:
        """The requesting operator's access token, or None outside a request or once their session has ended."""
        operator = current_operator()
        return operator.token() if operator else None

    def claims(self) -> dict[str, Any]:
        """The requesting operator's verified claims; none outside a request."""
        operator = current_operator()
        return operator.claims() if operator else {}

    def status(self) -> dict[str, Any]:
        operator = current_operator()
        return operator.status() if operator else self.no_session()

    def client_roles(self) -> list[str]:
        operator = current_operator()
        return operator.client_roles() if operator else []

    def data_roles(self) -> list[str]:
        operator = current_operator()
        return operator.data_roles() if operator else []

    def may_write_data(self) -> bool:
        operator = current_operator()
        return operator.may_write_data() if operator else False

    def data_rights(self) -> dict[str, Any] | None:
        operator = current_operator()
        return operator.data_rights() if operator else None

    def company_id(self) -> str | None:
        """Within a request, the requesting operator's own company or none, never another operator's. Outside one, as
        the shared dataspace connection asks at its start and when it connects again, that of the session used most
        recently that has one."""
        operator = current_operator()
        if operator is not None:
            return operator.company_id()
        for session in reversed(self._sessions.values()):
            if company := session.company_id():
                return company
        return None

    # Sessions ---------------------------------------------------------------------------------------

    def resolve(self, session_id: str | None, active: bool = True) -> OperatorSession | None:
        """The valid session with this identifier, now the most recently used one; None for any other. A session
        past one of its limits ends here. `active`: the request counts as the operator's activity, which every
        request that needs a session does, and the status doesn't."""
        session = self._sessions.get(session_id) if session_id else None
        if session is None:
            return None
        if (reason := session.limit_reached()) is not None:
            self._expire_now(session, reason)
            return None
        if not session.valid:
            return None
        if active:
            session.last_active = self.clock()
        self._sessions.move_to_end(session.id)
        return session

    def ended_reason(self, session_id: str | None) -> str | None:
        """`session_idle` or `session_expired` when a limit ended the session with this identifier, else None."""
        return self._ended_by_limit.get(session_id) if session_id else None

    def ended_by_limit(self, session_id: str | None) -> dict[str, Any] | None:
        """Which limit ended the session with this identifier, and after how many seconds, or None."""
        reason = self.ended_reason(session_id)
        if reason is None:
            return None
        return {"reason": reason, "after_s": self.idle_s if reason == SESSION_IDLE else self.max_s}

    def _remember(self, session: OperatorSession, reason: str) -> None:
        self._ended_by_limit[session.id] = reason
        while len(self._ended_by_limit) > MAX_SESSIONS:
            self._ended_by_limit.popitem(last=False)

    def _expire_now(self, session: OperatorSession, reason: str) -> None:
        """Ends a session past a limit at once, as a request found it; the provider is told after the request."""
        self._remember(session, reason)
        if self._sessions.get(session.id) is session:
            del self._sessions[session.id]
        if session.ended:
            return
        tokens, session._tokens = session._tokens, None
        session._ended.set()
        audit("session_end", session, outcome=reason)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no event loop: its refresh task, if any, sees it has ended
        task = loop.create_task(self._after_end(session, tokens), context=contextvars.Context())
        self._ending.add(task)
        task.add_done_callback(self._ending.discard)

    async def _after_end(self, session: OperatorSession, tokens: _Tokens | None) -> None:
        await session._stop_refresh()
        if not self._shares_provider_session(session):
            await self._end_at_provider(tokens)

    async def expire(self, session: OperatorSession, reason: str) -> None:
        """Ends a session past a limit as a sign-out does, at the backend and at the provider."""
        self._remember(session, reason)
        await self.end(session, outcome=reason)

    # Sign-in through the identity provider's page ------------------------------------------------------

    def begin_sign_in(self, return_to: str | None = None, replacing: str | None = None) -> tuple[str, str]:
        """Starts a sign-in: answers the value of the browser's sign-in cookie, which holds the pending sign-in
        (state, nonce, PKCE verifier, return address, the browser's session, encrypted and authenticated, with its
        time), and the provider's authorization address to send the browser to. Keeps nothing here. `replacing` is the
        session this browser holds, which ends once the new one is granted."""
        if not self.enabled:
            raise conflict("Sign-in is not enabled on this backend.")
        pending = {
            "id": secrets.token_urlsafe(16),
            "state": secrets.token_urlsafe(32),
            "nonce": secrets.token_urlsafe(32),
            "verifier": secrets.token_urlsafe(64),  # 86 characters, within RFC 7636's 43 to 128
            "return_to": safe_return_to(return_to),
            "replacing": replacing,
        }
        sealed = self._sealer.encrypt_at_time(json.dumps(pending).encode(), int(self.clock())).decode("ascii")
        query = {
            "response_type": "code",
            "client_id": self.operator_client_id,
            "redirect_uri": self.redirect_uri,
            # No offline_access: the refresh token stays bound to the provider's single sign-on session.
            "scope": "openid",
            "state": pending["state"],
            "nonce": pending["nonce"],
            "code_challenge": pkce_challenge(pending["verifier"]),
            "code_challenge_method": "S256",
        }
        return sealed, f"{self._browser_endpoint('auth')}?{urlencode(query)}"

    def _unseal(self, cookie: str | None) -> tuple[dict[str, Any], float]:
        """The pending sign-in in a sign-in cookie made by this process at most 10 minutes ago, and when it started."""
        if not cookie:
            raise SignInFailed(SIGN_IN_STATE, "no sign-in of this browser is pending")
        try:
            token = cookie.encode("ascii")
            data = self._sealer.decrypt_at_time(token, SIGN_IN_TTL_S, int(self.clock()))
            started = float(self._sealer.extract_timestamp(token))
            pending = json.loads(data)
        except (InvalidToken, UnicodeEncodeError, ValueError):
            raise SignInFailed(SIGN_IN_STATE, "no sign-in of this browser is pending, or it took too long") from None
        if not isinstance(pending, dict) or not all(
            isinstance(pending.get(name), str) for name in ("id", "state", "nonce", "verifier", "return_to")
        ):
            raise SignInFailed(SIGN_IN_STATE, "the pending sign-in is not usable")  # pragma: no cover - sealed by us
        return pending, started

    def _completed_before(self, pending_id: str) -> bool:
        now = self.clock()
        while self._completed and next(iter(self._completed.values())) < now:
            self._completed.popitem(last=False)
        return pending_id in self._completed

    def _complete(self, pending_id: str, started: float) -> None:
        self._completed[pending_id] = started + SIGN_IN_TTL_S
        while len(self._completed) > MAX_COMPLETED_SIGN_INS:
            self._completed.popitem(last=False)

    @property
    def completed_sign_ins(self) -> int:
        return len(self._completed)

    async def complete_sign_in(
        self, cookie: str | None, state: str | None, code: str | None, error: str | None = None
    ) -> tuple[OperatorSession, str]:
        """Completes the sign-in the browser's cookie holds, with what the provider sent back: the new session and
        where to send the browser. Raises SignInFailed. Writes the audit line either way."""
        try:
            session, return_to = await self._complete_sign_in(cookie, state, code, error)
        except SignInFailed as failed:
            audit("sign_in", None, outcome=failed.kind)
            raise
        audit("sign_in", session, outcome="ok")
        return session, return_to

    async def _complete_sign_in(
        self, cookie: str | None, state: str | None, code: str | None, error: str | None
    ) -> tuple[OperatorSession, str]:
        # The order is fixed (design 9): the cookie, `state`, a replay, then `error`, then the code, then the exchange.
        pending, started = self._unseal(cookie)
        if not state or not hmac.compare_digest(state.encode(), pending["state"].encode()):
            raise SignInFailed(SIGN_IN_STATE, "the state does not match the sign-in of this browser")
        if self._completed_before(pending["id"]):
            raise SignInFailed(SIGN_IN_STATE, "this sign-in has completed already")
        if error:
            # The provider's own description is never passed on; the UI words the kind.
            if error == "access_denied":
                raise SignInFailed(SIGN_IN_DENIED, "the identity provider denied the sign-in")
            raise SignInFailed(SIGN_IN_FAILED, f"the identity provider answered {_plain(error)}")
        if not code:
            raise SignInFailed(SIGN_IN_FAILED, "the identity provider sent no code")
        if self._exchanging >= MAX_EXCHANGES:
            raise SignInFailed(SIGN_IN_UNAVAILABLE, f"{MAX_EXCHANGES} sign-ins are being completed already")
        self._exchanging += 1
        try:
            tokens = await self._exchange(code, pending["verifier"])
            claims = await self._verify_sign_in(tokens, pending["nonce"])
        finally:
            self._exchanging -= 1
        session = await self.open_session(tokens, claims, replacing=_text(pending.get("replacing")))
        self._complete(pending["id"], started)
        return session, safe_return_to(pending["return_to"])

    async def _exchange(self, code: str, verifier: str) -> _Tokens:
        grant = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
            "code_verifier": verifier,
        }
        try:
            response = await self._post("token", grant)
        except httpx.HTTPError as error:
            raise SignInFailed(
                SIGN_IN_UNAVAILABLE, f"the identity provider could not be reached ({type(error).__name__})"
            ) from None
        if response.status_code >= 500:
            raise SignInFailed(SIGN_IN_UNAVAILABLE, f"the identity provider answered HTTP {response.status_code}")
        if response.status_code != 200:
            raise SignInFailed(
                SIGN_IN_FAILED,
                f"the identity provider refused the code: HTTP {response.status_code} {_oauth_error(response)}",
            )
        try:
            return self._tokens_from(response)
        except ValueError as error:
            raise SignInFailed(SIGN_IN_FAILED, f"the identity provider sent an unexpected answer ({error})") from None

    async def _verify_sign_in(self, tokens: _Tokens, nonce: str) -> dict[str, Any]:
        """The verified claims of the sign-in's access token, once its ID token has passed too (design 10)."""
        if not tokens.id_token:
            raise SignInFailed(SIGN_IN_FAILED, "the identity provider sent no ID token")
        try:
            named = await self._verify_id_token(tokens.id_token, nonce)
            claims = await self._verify_access_token(tokens.access)
            _same_user(str(claims.get("sub") or ""), named)
            return claims
        except KeysUnavailable as error:
            raise SignInFailed(SIGN_IN_UNAVAILABLE, str(error)) from None
        except TokenRejected as rejected:
            raise SignInFailed(SIGN_IN_FAILED, str(rejected)) from None

    async def _verify_id_token(self, id_token: str, nonce: str | None = None) -> dict[str, Any]:
        assert self.verifier is not None  # only with sign-in on
        client = self.operator_client_id
        return await self.verifier.verify(id_token, typ=ID_TOKEN, azp=client, audience=client, nonce=nonce)

    async def _verify_access_token(self, access: str) -> dict[str, Any]:
        assert self.verifier is not None  # only with sign-in on
        return await self.verifier.verify(access, typ=ACCESS_TOKEN, azp=self.operator_client_id)

    async def open_session(
        self, tokens: _Tokens, claims: dict[str, Any], replacing: str | None = None
    ) -> OperatorSession:
        """Starts a session with the verified tokens of a completed sign-in, within the limits on sessions (design
        12). `replacing` is the session this browser held, which ends now that the new one is granted. At the subject's
        cap their own least recently used session ends too. A sign-in that would add a session while all are taken is
        refused as `busy`, and nobody's session ends for it."""
        earlier = self._sessions.get(replacing) if replacing else None
        subject = str(claims.get("sub") or claims.get("preferred_username") or "")
        own = [s for s in self._sessions.values() if s.subject_key == subject and s is not earlier]
        evicted = own[0] if len(own) >= MAX_SESSIONS_PER_SUBJECT else None
        remaining = len(self._sessions) - (earlier is not None) - (evicted is not None)
        if remaining >= MAX_SESSIONS:
            log.warning("A sign-in was refused: XANA holds its limit of %d sessions.", MAX_SESSIONS)
            raise SignInFailed(SIGN_IN_BUSY, "all sessions are taken")
        session = OperatorSession(self, tokens, claims)
        self._sessions[session.id] = session
        session._start()
        if earlier is not None:
            await self.end(earlier, outcome="replaced")
        if evicted is not None:
            await self.end(evicted, outcome="evicted")
        with acting_as(session):
            await self._run_hooks()
        return session

    def end_session_url(self, session: OperatorSession) -> str | None:
        """The provider's end-session address for the browser of this session, so that the provider's own single
        sign-on session ends there too; None without an ID token."""
        tokens = session._tokens
        if tokens is None or not tokens.id_token:
            return None
        query = {
            "id_token_hint": tokens.id_token,
            "post_logout_redirect_uri": f"{(self._s.public_url or '').rstrip('/')}/",
            "client_id": self.operator_client_id,
        }
        return f"{self._browser_endpoint('logout')}?{urlencode(query)}"

    async def logout(self, session: OperatorSession) -> None:
        """Ends one operator's session, at the backend and at the provider. Other sessions go on."""
        await self.end(session, outcome="signed_out")

    async def end(self, session: OperatorSession, at_provider: bool = True, outcome: str = "ended") -> None:
        if self._sessions.get(session.id) is session:
            del self._sessions[session.id]
        async with session._changing:
            if session.ended:
                return
            tokens, session._tokens = session._tokens, None
            session._ended.set()
        audit("sign_out" if outcome == "signed_out" else "session_end", session, outcome=outcome)
        await session._stop_refresh()
        if at_provider and (outcome == "signed_out" or not self._shares_provider_session(session)):
            await self._end_at_provider(tokens)

    async def end_sessions_of(self, subject: str) -> None:
        """Ends every session of this user here, for a user who was disabled, deleted or whose password was reset. The
        caller ends those at the provider."""
        for session in [s for s in self._sessions.values() if s.subject == subject]:
            await self.end(session, at_provider=False, outcome="ended_by_superuser")

    def _shares_provider_session(self, session: OperatorSession) -> bool:
        """Whether another live session belongs to the same session of the provider, as those of one browser do. Ending
        it there would end that one's tokens too, so only a sign-out, which means the whole browser, does."""
        return session.provider_session is not None and any(
            other is not session and not other.ended and other.provider_session == session.provider_session
            for other in self._sessions.values()
        )

    async def close(self) -> None:
        """At shutdown: every session ends here; the provider ends them by itself."""
        for session in list(self._sessions.values()):
            await self.end(session, at_provider=False, outcome="shutdown")
        if self._ending:
            await asyncio.wait(set(self._ending))
        if self._http is not None:
            await self._http.aclose()

    # The provider ---------------------------------------------------------------------------------------

    async def refresh(self, refresh_token: str, subject: str) -> tuple[_Tokens, dict[str, Any]]:
        """New, verified tokens for `subject`'s session, and the access token's claims. Raises RefreshRefused when the
        provider refuses, ProviderUnreachable or httpx.HTTPError when it can't be reached, TokenRejected when a new
        token fails its checks or names another user, and KeysUnavailable without keys. Names no value."""
        response = await self._post("token", {"grant_type": "refresh_token", "refresh_token": refresh_token})
        if response.status_code >= 500:
            raise ProviderUnreachable(f"HTTP {response.status_code}")
        if response.status_code != 200:
            raise RefreshRefused(f"HTTP {response.status_code} {_oauth_error(response)}")
        try:
            tokens = self._tokens_from(response)
        except ValueError as error:
            raise TokenRejected(f"an unexpected answer ({error})") from None
        if tokens.id_token is not None:
            _same_user(subject, await self._verify_id_token(tokens.id_token))
        claims = await self._verify_access_token(tokens.access)
        _same_user(subject, claims)
        return tokens, claims

    async def _post(self, endpoint: str, form: dict[str, str]) -> httpx.Response:
        """A call of the operator client to the provider, under the address the backend reaches it at."""
        s = self._s
        url = f"{self._realm_path(s.keycloak_url)}/protocol/openid-connect/{endpoint}"
        secret = s.keycloak_operator_client_secret.get_secret_value() if s.keycloak_operator_client_secret else ""
        client_auth = {"client_id": self.operator_client_id, "client_secret": secret}
        return await self.http().post(url, data={**client_auth, **form})

    def _tokens_from(self, response: httpx.Response) -> _Tokens:
        """The tokens in a provider's answer. Anything unexpected raises a ValueError, naming no value."""
        answer = response.json()
        if not isinstance(answer, dict):
            raise ValueError("not an object")
        access, refresh, expires_in = answer.get("access_token"), answer.get("refresh_token"), answer.get("expires_in")
        id_token = answer.get("id_token")
        if not access or not isinstance(access, str):
            raise ValueError("no access token")
        if refresh is not None and not isinstance(refresh, str):
            raise ValueError("unusable refresh token")
        if id_token is not None and not isinstance(id_token, str):
            raise ValueError("unusable ID token")
        if isinstance(expires_in, bool) or not isinstance(expires_in, int | float) or expires_in <= 0:
            raise ValueError("unusable expiry")
        return _Tokens(access, refresh, self.clock() + expires_in, id_token)

    async def _end_at_provider(self, tokens: _Tokens | None) -> None:
        """Tells the provider a session is over, if it can be told. The session has ended here either way."""
        if tokens is None or not tokens.refresh:
            return
        try:
            response = await self._post("logout", {"refresh_token": tokens.refresh})
            if response.status_code >= 400:
                log.warning("The identity provider refused to end a session: HTTP %d.", response.status_code)
        except httpx.HTTPError as error:
            log.warning("The identity provider was not told about the sign-out (%s).", type(error).__name__)

    async def _run_hooks(self) -> None:
        for hook in self.on_sign_in:
            try:
                await hook()
            except Exception:
                log.exception("A step after sign-in failed")


def _plain(value: Any, limit: int = 60) -> str:
    """A value the provider sent, safe for a log line: letters, digits and a few signs only, shortened."""
    text = value if isinstance(value, str) else repr(type(value).__name__)
    kept = "".join(c for c in text if c.isalnum() or c in "_-.:/")[:limit]
    return kept or "(nothing usable)"


def _oauth_error(response: httpx.Response) -> str:
    """The OAuth error code of a refusal, never its description."""
    try:
        answer = response.json()
    except ValueError:
        return "(no error code)"
    return _plain(answer.get("error")) if isinstance(answer, dict) else "(no error code)"
