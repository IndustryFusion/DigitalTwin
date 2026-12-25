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
"""Refused requests: a stable kind the UI maps directly, and a readable message."""

from __future__ import annotations

from typing import Any, Literal

Kind = Literal["not_found", "conflict", "invalid", "unavailable", "unauthorized", "forbidden"]

HTTP_STATUS: dict[Kind, int] = {
    "not_found": 404,
    "conflict": 409,
    "invalid": 422,
    "unavailable": 503,
    "unauthorized": 401,
    # A request the UI would have sent differently, such as a change without its request header.
    "forbidden": 403,
}


class Refused(Exception):
    def __init__(
        self, kind: Kind, message: str, status: int | None = None, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self._status = status
        # Facts for diagnosis, such as the stage that failed: never a secret, a token or a broker's message.
        self.details = details
        # What the service behind answered, when it answered: 403 becomes `unauthorized`, which is 401 here.
        self.upstream_status: int | None = None
        # A refusal for want of a session whose cookie names none: the answer clears the cookie.
        self.clear_session_cookie = False

    @property
    def http_status(self) -> int:
        return self._status or HTTP_STATUS[self.kind]

    def as_dict(self) -> dict[str, Any]:
        answer: dict[str, Any] = {"kind": self.kind, "message": self.message}
        if self.details:
            answer["details"] = self.details
        return answer


def not_found(message: str, details: dict[str, Any] | None = None) -> Refused:
    return Refused("not_found", message, details=details)


def conflict(message: str, details: dict[str, Any] | None = None) -> Refused:
    return Refused("conflict", message, details=details)


def invalid(message: str, details: dict[str, Any] | None = None) -> Refused:
    return Refused("invalid", message, details=details)


def unauthorized(message: str, details: dict[str, Any] | None = None) -> Refused:
    return Refused("unauthorized", message, details=details)


def forbidden(message: str) -> Refused:
    return Refused("forbidden", message)


def unavailable(message: str, details: dict[str, Any] | None = None) -> Refused:
    return Refused("unavailable", message, details=details)


def bad_gateway(message: str) -> Refused:
    """A service behind the backend cannot be used. The message names it, and holds no address or token."""
    return Refused("unavailable", message, status=502)
