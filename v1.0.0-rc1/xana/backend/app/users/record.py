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
"""The record of user management, as the record of bulk deletions (#166).

Every change and every refusal writes one log line, `user_admin {json}`, and, with a memory database, one row of
`user_admin_actions`. A change never waits for the row: when it can't be written, the log line is the record.
`note` takes no field that could hold a password or a token.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from psycopg.types.json import Jsonb

from app.memory.store import Database

log = logging.getLogger(__name__)
# Without a memory database the log line is the record: it is written whatever level the backend logs at.
log.setLevel(logging.INFO)

RECENT = 50
NO_DATABASE = "There is no memory database: user management is only written to the backend's log."
UNREADABLE = "The record of user management can't be read right now."
ACTIONS = ("create", "roles", "disable", "enable", "reset_password", "delete")
OUTCOMES = ("succeeded", "failed", "refused")


async def _always_ready() -> None:
    return None


class UserAdminLog:
    def __init__(self, db: Database | None, ready: Callable[[], Awaitable[None]] = _always_ready) -> None:
        self._db = db
        self._ready = ready
        self._pending: set[asyncio.Task[None]] = set()

    def note(
        self,
        *,
        operator_id: str | None,
        operator_username: str | None,
        action: str,
        target_id: str | None,
        target_username: str | None,
        sets_before: list[str] | None,
        sets_after: list[str] | None,
        outcome: str,
        message: str | None = None,
        roles_granted: list[str] | None = None,
        roles_removed: list[str] | None = None,
    ) -> dict[str, Any]:
        """Writes the log line at once and returns the entry for `store`."""
        entry = {
            "operatorId": operator_id,
            "operatorUsername": operator_username,
            "action": action,
            "targetId": target_id,
            "targetUsername": target_username,
            "setsBefore": sets_before,
            "setsAfter": sets_after,
            # Every role mapped and unmapped, as it reads, also of a change that failed half way.
            "rolesGranted": list(roles_granted or []),
            "rolesRemoved": list(roles_removed or []),
            "outcome": outcome,
            "message": message,
        }
        log.info("user_admin %s", json.dumps(entry))
        return entry

    def store_later(self, entry: dict[str, Any]) -> None:
        """Stores the entry without anyone waiting for it, e.g. while a request is being cancelled."""
        task = asyncio.get_running_loop().create_task(self.store(entry))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def settled(self) -> None:
        """Waits for what `store_later` started (for shutdown and tests)."""
        while self._pending:
            await asyncio.gather(*self._pending, return_exceptions=True)

    async def store(self, entry: dict[str, Any]) -> None:
        """The row of the memory database; a failure to write it is logged, the log line is the record then."""
        if self._db is None:
            return
        before, after = entry["setsBefore"], entry["setsAfter"]
        try:
            await self._ready()
            async with self._db.transaction() as conn:
                await conn.execute(
                    "INSERT INTO user_admin_actions (operator_id, operator_username, target_id, target_username,"
                    " action, sets_before, sets_after, roles_granted, roles_removed, outcome, message)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        entry["operatorId"],
                        entry["operatorUsername"],
                        entry["targetId"],
                        entry["targetUsername"],
                        entry["action"],
                        None if before is None else Jsonb(before),
                        None if after is None else Jsonb(after),
                        Jsonb(entry["rolesGranted"]),
                        Jsonb(entry["rolesRemoved"]),
                        entry["outcome"],
                        entry["message"],
                    ),
                )
        except Exception as error:  # noqa: BLE001 - the log line above is the record then
            log.warning("A user management action could not be stored: %s", type(error).__name__)

    async def recent(self, limit: int = RECENT) -> dict[str, Any]:
        """The latest entries, newest first, and why there are none when they can't be read."""
        if self._db is None:
            return {"actions": [], "detail": NO_DATABASE}
        try:
            await self._ready()
            async with self._db.transaction() as conn:
                cur = await conn.execute(
                    "SELECT at, operator_id, operator_username, target_id, target_username, action, sets_before,"
                    " sets_after, roles_granted, roles_removed, outcome, message FROM user_admin_actions"
                    " ORDER BY at DESC, id DESC LIMIT %s",
                    (limit,),
                )
                rows = await cur.fetchall()
        except Exception as error:  # noqa: BLE001 - the page says so instead
            log.warning("The record of user management could not be read: %s", type(error).__name__)
            return {"actions": [], "detail": UNREADABLE}
        return {
            "actions": [
                {
                    "at": row["at"].isoformat(),
                    "operatorId": row["operator_id"],
                    "operatorUsername": row["operator_username"],
                    "action": row["action"],
                    "targetId": row["target_id"],
                    "targetUsername": row["target_username"],
                    "setsBefore": row["sets_before"],
                    "setsAfter": row["sets_after"],
                    "rolesGranted": row["roles_granted"] or [],
                    "rolesRemoved": row["roles_removed"] or [],
                    "outcome": row["outcome"],
                    "message": row["message"],
                }
                for row in rows
            ],
            "detail": None,
        }
