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
"""Verified tokens: every token whose claims the backend reads is checked against the realm's published keys first
(design decision 10).

- The header's `alg` must be exactly `RS256`; `none`, every `HS*` and any other algorithm are refused before a key is
  looked up, so a public key can never serve as an HMAC secret.
- The key is chosen by the header's `kid` among the realm's published RSA signing keys.
- `exp`, `nbf` and `iat` hold with 30 seconds' leeway; `iss` is `KEYCLOAK_URL` or `KEYCLOAK_PUBLIC_URL` followed by
  `/realms/<realm>`.
- `typ` and `azp` as the caller asks; for an ID token also `aud` and the sign-in's `nonce`.

The keys are cached here, fetched on the backend's asynchronous HTTP client (never a blocking call): at first need,
again on an unknown `kid` at most once per 60 seconds, and when they are older than an hour. A failed fetch keeps the
known keys. PyJWT (MIT) does the signature and claim checks; its own `PyJWKClient` isn't used, as it fetches
synchronously and refetches on every unknown `kid` without a limit.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import time
from collections.abc import Callable
from typing import Any

import httpx
import jwt
from jwt import PyJWK

log = logging.getLogger(__name__)

ALGORITHM = "RS256"
LEEWAY_S = 30
# An unknown `kid` fetches the keys again at most this often; known keys are fetched again after this long.
REFETCH_S = 60
MAX_AGE_S = 3600
TIMEOUT_S = 10

# The `typ` claims of Keycloak's ID and access tokens: names, not secrets.
ID_TOKEN = "ID"  # noqa: S105
ACCESS_TOKEN = "Bearer"  # noqa: S105


class TokenRejected(Exception):
    """A token that failed a check. The message names the check, never the token or a claim's value (except an
    issuer, which is no secret and is what an administrator needs to fix the settings)."""


class KeysUnavailable(Exception):
    """No published key is known, and the keys could not be fetched."""


def _plain(value: Any, limit: int = 200) -> str:
    text = value if isinstance(value, str) else type(value).__name__
    kept = "".join(c for c in text if c.isalnum() or c in "_-.:/")[:limit]
    return kept or "(nothing usable)"


class KeyCache:
    """The realm's published signing keys, by `kid`."""

    def __init__(
        self,
        certs_url: str,
        client: Callable[[], httpx.AsyncClient],
        clock: Callable[[], float] = time.time,
        refetch_s: float = REFETCH_S,
        max_age_s: float = MAX_AGE_S,
    ) -> None:
        self._url = certs_url
        self._client = client
        self._clock = clock
        self._refetch_s = refetch_s
        self._max_age_s = max_age_s
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at: float | None = None  # the last successful fetch
        self._tried_at: float | None = None  # the last attempt, successful or not
        self._lock = asyncio.Lock()
        self.fetches = 0

    @property
    def known(self) -> int:
        return len(self._keys)

    async def key(self, kid: str) -> PyJWK | None:
        """The published key with this `kid`, or None when it is unknown after the fetch the rules allow. Raises
        KeysUnavailable when no key at all is known and the keys can't be fetched."""
        async with self._lock:
            now = self._clock()
            stale = self._fetched_at is None or now - self._fetched_at >= self._max_age_s
            tried_lately = self._tried_at is not None and now - self._tried_at < self._refetch_s
            if (stale or kid not in self._keys) and not tried_lately:
                await self._fetch()
            if not self._keys:
                raise KeysUnavailable("the identity provider's keys could not be fetched")
            return self._keys.get(kid)

    async def _fetch(self) -> None:
        self._tried_at = self._clock()
        self.fetches += 1
        try:
            response = await self._client().get(self._url, timeout=TIMEOUT_S)
            if response.status_code != 200:
                raise ValueError(f"HTTP {response.status_code}")
            published = response.json().get("keys")
            if not isinstance(published, list):
                raise ValueError("no key list")
        except (httpx.HTTPError, ValueError, AttributeError) as error:
            # The known keys stay: a provider that is down for a moment doesn't end every session.
            log.warning("The identity provider's keys could not be fetched (%s).", _plain(str(error), 60))
            return
        keys: dict[str, PyJWK] = {}
        for item in published:
            if not isinstance(item, dict) or item.get("kty") != "RSA" or item.get("use", "sig") != "sig":
                continue
            kid = item.get("kid")
            if not isinstance(kid, str) or item.get("alg", ALGORITHM) != ALGORITHM:
                continue
            try:
                keys[kid] = PyJWK(item, algorithm=ALGORITHM)
            except (jwt.PyJWTError, ValueError, TypeError, KeyError):
                continue
        self._keys = keys
        self._fetched_at = self._tried_at


class TokenVerifier:
    """Checks tokens of one realm, under the backend's and the browsers' address of the identity provider."""

    def __init__(self, keys: KeyCache, issuers: set[str]) -> None:
        self.keys = keys
        self._issuers = sorted(issuers)

    async def verify(
        self,
        token: str,
        *,
        typ: str,
        azp: str,
        audience: str | None = None,
        nonce: str | None = None,
    ) -> dict[str, Any]:
        """The token's claims once every check has passed. Raises TokenRejected, or KeysUnavailable when no key is
        known to check it with."""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise TokenRejected("the token is not a signed JWT") from None
        algorithm = header.get("alg")
        if algorithm != ALGORITHM:
            # Before any key is looked up: no key ever serves another algorithm, a public key no HMAC secret.
            raise TokenRejected(f"the token's algorithm {_plain(algorithm, 20)} is not {ALGORITHM}")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise TokenRejected("the token names no key")
        key = await self.keys.key(kid)
        if key is None:
            raise TokenRejected("the token's key is not one the identity provider publishes")
        try:
            claims = jwt.decode(
                token,
                key=key.key,
                algorithms=[ALGORITHM],
                issuer=self._issuers,
                audience=audience,
                leeway=LEEWAY_S,
                options={
                    "require": ["exp", "iat", "iss"],
                    "verify_aud": audience is not None,
                    "verify_signature": True,
                },
            )
        except jwt.InvalidIssuerError:
            issuer = jwt.decode(token, options={"verify_signature": False}).get("iss")
            raise TokenRejected(f"the token's issuer {_plain(issuer)} is not the identity provider's") from None
        except jwt.ExpiredSignatureError:
            raise TokenRejected("the token has expired") from None
        except jwt.ImmatureSignatureError:
            raise TokenRejected("the token is not valid yet (iat or nbf in the future)") from None
        except jwt.InvalidAudienceError:
            raise TokenRejected("the token is not for this client") from None
        except jwt.InvalidSignatureError:
            raise TokenRejected("the token's signature does not verify") from None
        except jwt.PyJWTError as error:
            raise TokenRejected(f"the token is not valid ({type(error).__name__})") from None
        if claims.get("typ") != typ:
            raise TokenRejected(f"the token is not of type {typ}")
        if claims.get("azp") != azp:
            raise TokenRejected("the token was issued to another client")
        if nonce is not None:
            given = claims.get("nonce")
            if not isinstance(given, str) or not hmac.compare_digest(given.encode(), nonce.encode()):
                raise TokenRejected("the ID token's nonce is not this sign-in's")
        return claims


def realm_issuers(keycloak_url: str | None, keycloak_public_url: str | None, realm: str) -> set[str]:
    """Who may have issued a token: the realm under the address the backend reaches the provider at, or the one
    browsers reach it at. Keycloak names itself by the address it was asked at, unless its hostname is fixed."""
    return {f"{base.rstrip('/')}/realms/{realm}" for base in (keycloak_url, keycloak_public_url) if base}


def certs_url(keycloak_url: str, realm: str) -> str:
    return f"{keycloak_url.rstrip('/')}/realms/{realm}/protocol/openid-connect/certs"
