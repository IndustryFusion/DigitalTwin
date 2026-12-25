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
"""How long a WebSocket lasts with sign-in on: as long as its operator is signed in and may read.

The route's class checks both at the handshake only. Everything a stream sends after that is as protected as the routes
only if the stream ends with them.
"""

from __future__ import annotations

import asyncio
import contextlib

from fastapi import WebSocket, WebSocketDisconnect

from app.api.operator import NO_SESSION_CODE, REFUSED_CODE, sign_in_on
from app.auth import current_operator

CLOSE_TIMEOUT_S = 10.0


async def while_the_operator_reads(
    websocket: WebSocket, sender: asyncio.Task, receiver: asyncio.Task, close_timeout: float = CLOSE_TIMEOUT_S
) -> None:
    """Returns once the sender or the receiver is done, or the operator's session or read role has ended. In that case
    the sender is stopped first, so that nothing more is sent, and the socket closed: with 4401 for an ended session,
    which the UI answers with its sign-in screen, and with 4403 for a role that is gone."""
    tasks = {sender, receiver}
    operator = current_operator() if sign_in_on(websocket) else None
    over = asyncio.create_task(operator.wait_no_longer_reading()) if operator is not None else None
    try:
        await asyncio.wait(tasks | {over} if over else tasks, return_when=asyncio.FIRST_COMPLETED)
        if operator is None or not over.done():
            return
        sender.cancel()
        await asyncio.wait({sender})
        code = NO_SESSION_CODE if operator.ended else REFUSED_CODE
        with contextlib.suppress(WebSocketDisconnect, RuntimeError, TimeoutError):
            await asyncio.wait_for(websocket.close(code=code), close_timeout)
    finally:
        if over is not None:
            over.cancel()


async def before_sending() -> None:
    """Awaited by a stream's sender right before each message. Returns while the operator is signed in and may read;
    after that never, since stopping the sender takes the event loop a few steps, in which a message could arrive."""
    operator = current_operator()
    if operator is not None and operator.no_longer_reading:
        await asyncio.Event().wait()  # until `while_the_operator_reads` cancels the sender
