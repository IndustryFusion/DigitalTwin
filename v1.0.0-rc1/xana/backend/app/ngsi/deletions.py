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

"""The record of bulk deletions ("Delete by type" in the Data Explorer).

Every bulk deletion writes one log line, `bulk_deletion {json}`, and, with a memory database, one row
of `bulk_deletions`. The deletion never waits for the record: when the row can't be written, the log
line is the record.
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
NO_DATABASE = "There is no memory database: bulk deletions are only written to the backend's log."
UNREADABLE = "The record of bulk deletions can't be read right now."


async def _always_ready() -> None:
    return None


class DeletionLog:
    def __init__(self, db: Database | None, ready: Callable[[], Awaitable[None]] = _always_ready) -> None:
        self._db = db
        self._ready = ready
        self._pending: set[asyncio.Task[None]] = set()

    def note(
        self, requested_by: str | None, types: list[dict[str, Any]], outcome: str, message: str | None = None
    ) -> dict[str, Any]:
        """Writes the log line at once and returns the entry for `store`. `types`: one `{type, expected, count}`
        per type asked for, in order."""
        total = sum(t["count"] or 0 for t in types)
        entry = {"requestedBy": requested_by, "types": types, "total": total, "outcome": outcome, "message": message}
        log.info("bulk_deletion %s", json.dumps(entry, sort_keys=False))
        return entry

    async def record(
        self, requested_by: str | None, types: list[dict[str, Any]], outcome: str, message: str | None = None
    ) -> None:
        await self.store(self.note(requested_by, types, outcome, message))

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
        requested_by, types, total = entry["requestedBy"], entry["types"], entry["total"]
        outcome, message = entry["outcome"], entry["message"]
        try:
            await self._ready()
            async with self._db.transaction() as conn:
                await conn.execute(
                    "INSERT INTO bulk_deletions (requested_by, types, total, outcome, message)"
                    " VALUES (%s, %s, %s, %s, %s)",
                    (requested_by, Jsonb(types), total, outcome, message),
                )
        except Exception as error:  # noqa: BLE001 - the log line above is the record then
            log.warning("A bulk deletion could not be stored: %s", type(error).__name__)

    async def recent(self, limit: int = RECENT) -> dict[str, Any]:
        """The latest bulk deletions, newest first, and why there are none when they can't be read."""
        if self._db is None:
            return {"deletions": [], "detail": NO_DATABASE}
        try:
            await self._ready()
            async with self._db.transaction() as conn:
                cur = await conn.execute(
                    "SELECT at, requested_by, types, total, outcome, message FROM bulk_deletions"
                    " ORDER BY at DESC, id DESC LIMIT %s",
                    (limit,),
                )
                rows = await cur.fetchall()
        except Exception as error:  # noqa: BLE001 - the page says so instead
            log.warning("The bulk deletions could not be read: %s", type(error).__name__)
            return {"deletions": [], "detail": UNREADABLE}
        return {
            "deletions": [
                {
                    "at": row["at"].isoformat(),
                    "requestedBy": row["requested_by"],
                    "types": [
                        {"type": t.get("type"), "expected": t.get("expected"), "count": t.get("count")}
                        for t in row["types"]
                    ],
                    "total": row["total"],
                    "outcome": row["outcome"],
                    "message": row["message"],
                }
                for row in rows
            ],
            "detail": None,
        }
