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
"""The audit record: one log line per change, sign-in, sign-out, session end and run round (design decision 16).

Each line goes to the logger `xana.audit` at INFO, whatever `LOG_LEVEL` says, as `audit ` followed by one JSON
object: `time` (UTC), `event` (`request`, `sign_in`, `sign_out`, `session_end`, `round`), `sub` and `username` of
the operator (empty without a session, `service` for rounds of triggered runs), and, where they apply, `method`,
`route` (the path template, never the path), `run_id`, `status` or `outcome`. Nothing else: never a token, code,
cookie, session identifier, query, body or another path parameter's value. The fields are given by name, so a
caller can't add one by accident.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

log = logging.getLogger("xana.audit")
# Written whatever LOG_LEVEL says: the logger's own level decides, and the root handler passes what reaches it.
log.setLevel(logging.INFO)

SERVICE = "service"
# The methods that change nothing, and so write no request line.
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _who(operator: Any) -> tuple[str, str]:
    if operator is None:
        return "", ""
    if operator == SERVICE:
        return SERVICE, SERVICE
    return str(getattr(operator, "subject", "") or ""), str(getattr(operator, "username", "") or "")


def audit(
    event: str,
    operator: Any = None,
    *,
    method: str | None = None,
    route: str | None = None,
    run_id: str | None = None,
    status: int | None = None,
    outcome: str | None = None,
) -> None:
    """Writes one audit line. `operator` is an operator's session, `SERVICE`, or None for nobody."""
    sub, username = _who(operator)
    record: dict[str, Any] = {
        "time": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "event": event,
        "sub": sub,
        "username": username,
    }
    for name, value in (("method", method), ("route", route), ("run_id", run_id)):
        if value is not None:
            record[name] = value
    if status is not None:
        record["status"] = status
    if outcome is not None:
        record["outcome"] = outcome
    log.info("audit %s", json.dumps(record, ensure_ascii=False, separators=(",", ":")))


class AuditRequests:
    """An audit line for every request under `/api` whose method may change something, refusals included: who (as
    the session dependency found them), the method, the route's template, the run ID if the route has one, and the
    status of the answer."""

    def __init__(self, app: Any) -> None:
        self._app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if (
            scope["type"] != "http"
            or scope.get("method", "GET") in SAFE_METHODS
            or not str(scope.get("path", "")).startswith("/api/")
        ):
            await self._app(scope, receive, send)
            return
        status = 500

        async def sending(message: dict[str, Any]) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self._app(scope, receive, sending)
        finally:
            route = scope.get("route")
            template = getattr(route, "path", None) or "(no route)"
            run_id = (scope.get("path_params") or {}).get("run_id")
            audit(
                "request",
                scope.get(OPERATOR_KEY),
                method=scope.get("method"),
                route=template,
                run_id=str(run_id) if run_id is not None else None,
                status=status,
            )


# Where the session dependency leaves the requesting operator in the request's scope, for this record.
OPERATOR_KEY = "xana.operator"
