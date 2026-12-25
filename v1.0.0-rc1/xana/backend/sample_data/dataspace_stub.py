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

"""A stub of the dataspace gateway's Agent API and its identity provider, for end-to-end tests. Not for any other use.

It keeps one factory owner's side of its conversations by the dataspace message protocol: the performatives, their
validity rules and the conversation states, refusing what the protocol refuses with 409. The machine builder is the
test: `POST /_stub/deliver` lets a message of the machine builder arrive, moving the conversation as the receiving
adapter would, and `GET /_stub/sent` lists what XANA sent. Tokens are accepted without checking their signature.

    python -m sample_data.dataspace_stub [port]

The backend uses it with GATEWAY_URL=http://<host>:<port>, GATEWAY_KEYCLOAK_URL=http://<host>:<port>/auth and the
client below (DATASPACE_STUB_CLIENT_ID, DATASPACE_STUB_SECRET).
"""

from __future__ import annotations

import base64
import json
import os
import sys
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

FACTORY = os.environ.get("DATASPACE_STUB_CLIENT_ID", "urn:ifric:sample-factory-owner")
BUILDER = os.environ.get("IFRIC_STUB_BUILDER", "urn:ifric:sample-machine-builder")
SECRET = os.environ.get("DATASPACE_STUB_SECRET", "local-development-only-dataspace-secret")
TOKEN_PATH = "/auth/realms/dataspace/protocol/openid-connect/token"  # noqa: S105 - a path, not a password
OUTCOMES = ("resolved", "withdrawn", "rejected", "failed", "timed_out", "superseded", "escalated")
PERFORMATIVES = ("request", "inform", "grant", "deny", "cancel", "close", "reopen", "escalate", "deescalate")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _token(participant: str) -> str:
    claims = {"participant_id": participant, "azp": participant, "exp": 4102444800}
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"stub.{body}.stub"


class Space:
    """One factory owner's side of the dataspace: its outbox, inbox and conversations."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.sent: list[dict[str, Any]] = []
        self.inbox: list[dict[str, Any]] = []
        self.policies: dict[str, str] = {}  # what the factory decided, by capability
        self.conversations: dict[str, dict[str, Any]] = {}
        self.counter = 0

    def _id(self, prefix: str) -> str:
        self.counter += 1
        return f"{prefix}-{self.counter}"

    # ── The protocol ───────────────────────────────────────────────────────

    @staticmethod
    def invalid(body: dict[str, Any]) -> str | None:
        """Why a message breaks the validity rules (protocol.md), or None."""
        performative = body.get("performative") or "inform"
        if performative not in PERFORMATIVES:
            return f"unknown performative {performative}"
        if performative == "close" and body.get("outcome") not in OUTCOMES:
            return "close requires an outcome"
        if performative != "close" and body.get("outcome"):
            return "only close carries an outcome"
        if performative in ("grant", "deny") and not (body.get("capability") and body.get("in_reply_to")):
            return f"{performative} requires capability and in_reply_to"
        if performative == "cancel" and not body.get("in_reply_to"):
            return "cancel requires in_reply_to"
        return None

    def refusal(
        self, conversation: dict[str, Any] | None, performative: str, outcome: str | None, by: str
    ) -> str | None:
        """Why the state rules refuse a step by `by`, or None."""
        state = conversation["state"] if conversation else "OPEN"
        if state.startswith("CLOSED"):
            if performative == "reopen" and conversation["outcome"] not in ("escalated", "superseded"):
                return None
            return None if performative == "close" else "conversation_closed"
        if state == "ESCALATING" and performative in ("close", "deescalate") and conversation["escalated_by"] != by:
            return "not_escalator"
        if performative == "deescalate" and state == "OPEN":
            return "not_escalated"
        if performative == "close" and outcome == "escalated" and state != "ESCALATING":
            return "requires_escalate"
        if performative == "reopen":
            return "not_closed"
        return None

    def move(self, conversation_id: str, performative: str, outcome: str | None, by: str) -> dict[str, Any]:
        conversation = self.conversations.setdefault(
            conversation_id,
            {"state": "OPEN", "outcome": None, "escalated_by": None, "opened_at": _now(), "closed_at": None},
        )
        if performative == "close" and not conversation["state"].startswith("CLOSED"):
            conversation |= {"state": f"CLOSED_{outcome.upper()}", "outcome": outcome, "closed_at": _now()}
        elif performative == "escalate" and conversation["state"] == "OPEN":
            conversation |= {"state": "ESCALATING", "escalated_by": by}
        elif performative in ("deescalate", "reopen"):
            conversation |= {"state": "OPEN", "outcome": None, "escalated_by": None, "closed_at": None}
        return conversation

    # ── XANA's side ────────────────────────────────────────────────────────

    def send(self, body: dict[str, Any], kind: str = "message") -> tuple[int, dict[str, Any]]:
        problem = self.invalid(body)
        if problem:
            return 422, {"error": "invalid_message", "detail": problem}
        performative = body.get("performative") or "inform"
        with self.lock:
            conversation_id = body.get("conversation_id") or self._id("conv")
            conversation = self.conversations.get(conversation_id)
            reason = self.refusal(conversation, performative, body.get("outcome"), FACTORY)
            message_id = self._id("out")
            record = {
                **body,
                "kind": kind,
                "performative": performative,
                "message_id": message_id,
                "conversation_id": conversation_id,
                "sender_participant": FACTORY,
                "created_at": _now(),
            }
            if reason:
                record |= {"status": "rejected", "applied": False}
                self.sent.append(record)
                state = conversation["state"] if conversation else None
                return 409, {
                    "error": "conversation_state_violation",
                    "reason": reason,
                    "message_id": message_id,
                    "conversation_state": state,
                }
            moved = self.move(conversation_id, performative, body.get("outcome"), FACTORY)
            record |= {"status": "notified", "applied": True}
            self.sent.append(record)
            return 202, {
                "message_id": message_id,
                "status": "pending",
                "applied": True,
                "conversation_state": moved["state"],
            }

    # ── The machine builder's side, driven by the test ─────────────────────

    def deliver(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        performative = body.get("performative") or "inform"
        with self.lock:
            conversation_id = body.get("conversation_id") or next(
                (m["conversation_id"] for m in reversed(self.sent) if m.get("applied")), None
            )
            if conversation_id is None:
                return 409, {"detail": "no conversation to answer in: XANA has sent nothing yet"}
            fields = {k: body.get(k) for k in ("in_reply_to", "capability", "outcome", "authorization")}
            problem = self.invalid({"performative": performative, **fields})
            if problem:
                return 422, {"error": "invalid_message", "detail": problem}
            reason = self.refusal(self.conversations.get(conversation_id), performative, body.get("outcome"), BUILDER)
            if reason:
                return 409, {"error": "conversation_state_violation", "reason": reason}
            self.move(conversation_id, performative, body.get("outcome"), BUILDER)
            message = {
                "message_id": self._id("in"),
                "conversation_id": conversation_id,
                "performative": performative,
                "status": "received",
                "applied": True,
                "created_at": _now(),
                "received_at": _now(),
                "sender_participant": BUILDER,
                "receiver_participant": FACTORY,
                "has_files": False,
                "payload": body.get("payload") or ({"text": body["text"]} if body.get("text") else {}),
                "error_message": None,
                **fields,
            }
            self.inbox.append(message)
            return 201, message

    def conversation(self, conversation_id: str) -> dict[str, Any] | None:
        with self.lock:
            known = self.conversations.get(conversation_id)
            if known is None:
                return None
            sent = [m for m in self.sent if m["conversation_id"] == conversation_id]
            received = [m for m in self.inbox if m["conversation_id"] == conversation_id]
            messages = [{**m, "direction": "sent"} for m in sent] + [{**m, "direction": "received"} for m in received]
            replied = {m.get("in_reply_to") for m in messages if m.get("in_reply_to")}
            outstanding = [m for m in messages if m["performative"] == "request" and m["message_id"] not in replied]
            return {
                "conversation_id": conversation_id,
                **known,
                "counterpart_participant": BUILDER,
                "last_message_at": max((m["created_at"] for m in messages), default=None),
                "messages": sorted(messages, key=lambda m: m["created_at"]),
                "outstanding_requests": outstanding,
            }


SPACE = Space()


def _multipart(content_type: str, body: bytes) -> dict[str, Any]:
    """The plain fields of a multipart form, and the names of its files."""
    boundary = content_type.split("boundary=")[1].strip('"').encode()
    fields: dict[str, Any] = {"files": []}
    for part in body.split(b"--" + boundary):
        if b"\r\n\r\n" not in part:
            continue
        head, value = part.split(b"\r\n\r\n", 1)
        head_text = head.decode(errors="replace")
        name = head_text.split('name="', 1)[1].split('"', 1)[0] if 'name="' in head_text else ""
        if 'filename="' in head_text:
            fields["files"].append(head_text.split('filename="', 1)[1].split('"', 1)[0])
        elif name:
            fields[name] = value.removesuffix(b"\r\n").decode(errors="replace")
    return fields


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - the name http.server calls
        sys.stderr.write("dataspace-stub: " + format % args + "\n")

    def _send(self, status: int, body: Any = None) -> None:
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def _json(self) -> dict[str, Any]:
        raw = self._body()
        return json.loads(raw) if raw else {}

    def do_GET(self) -> None:  # noqa: N802
        url = urlsplit(self.path)
        path, query = url.path, {k: v[0] for k, v in parse_qs(url.query).items()}
        parts = [unquote(p) for p in path.strip("/").split("/")]
        match parts:
            case ["health"]:
                return self._send(200, {"status": "ok"})
            case ["_stub", "sent"]:
                with SPACE.lock:
                    return self._send(200, list(SPACE.sent))
            case ["participants", "compatible"]:
                return self._send(
                    200, [{"participant_id": BUILDER, "participant_type": "machine_builder", "hosted": True}]
                )
            case ["capabilities", "access"]:
                if "provider" in query:
                    return self._send(
                        200, [{"capability": "mb:manuals", "label": "Manuals", "status": "auto", "source": "default"}]
                    )
                return self._send(
                    200,
                    [
                        {"capability": "twin:direct", "status": "auto", "source": "default"},
                        *(
                            {"capability": name, "status": SPACE.policies.get(name, "on-request"), "source": "default"}
                            for name in ("twin:adjacents", "twin:history")
                        ),
                    ],
                )
            case ["capabilities", "requests"]:
                return self._send(200, [])
            case ["inbox", "messages"]:
                with SPACE.lock:
                    wanted = query.get("status")
                    return self._send(200, [m for m in reversed(SPACE.inbox) if not wanted or m["status"] == wanted])
            case ["inbox", "messages", message_id]:
                found = next((m for m in SPACE.inbox if m["message_id"] == message_id), None)
                return self._send(200, found) if found else self._send(404, {"detail": "no such message"})
            case ["inbox", "messages", _, "download"]:
                return self._send(400, {"detail": "the message has no files"})
            case ["outbox", "messages", message_id, *rest]:
                found = next((m for m in SPACE.sent if m["message_id"] == message_id), None)
                if found is None:
                    return self._send(404, {"detail": "no such message"})
                if rest == ["status"]:
                    return self._send(
                        200,
                        {
                            "message_id": message_id,
                            "status": found["status"],
                            "applied": found["applied"],
                            "error_message": None,
                            "updated_at": found["created_at"],
                            "conversation_state": SPACE.conversations.get(found["conversation_id"], {}).get("state"),
                        },
                    )
                return self._send(200, found)
            case ["conversations", conversation_id]:
                found = SPACE.conversation(conversation_id)
                return self._send(200, found) if found else self._send(404, {"error": "conversation_not_found"})
        self._send(404, {"detail": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        parts = [unquote(p) for p in path.strip("/").split("/")]
        if path == TOKEN_PATH:
            form = {k: v[0] for k, v in parse_qs(self._body().decode()).items()}
            if form.get("client_id") != FACTORY or form.get("client_secret") != SECRET:
                return self._send(401, {"error": "invalid_client", "error_description": "Invalid client credentials"})
            return self._send(200, {"access_token": _token(FACTORY), "expires_in": 3600, "token_type": "Bearer"})
        if parts == ["_stub", "deliver"]:  # the test, as the machine builder
            return self._send(*SPACE.deliver(self._json()))
        if not self.headers.get("Authorization", "").startswith("Bearer "):
            return self._send(401, {"detail": "no token"})
        match parts:
            case ["outbox", "messages"]:
                return self._send(*SPACE.send(self._json()))
            case ["outbox", "files"]:
                fields = _multipart(self.headers.get("Content-Type", ""), self._body())
                return self._send(*SPACE.send({k: v for k, v in fields.items() if v not in ("", None)}, kind="files"))
            case ["capabilities", "policy"]:
                body = self._json()
                if body.get("action") == "reset":
                    SPACE.policies.pop(body.get("capability"), None)
                    return self._send(200, {"status": "reset"})
                status = "approved" if body.get("action") == "approve" else "denied"
                SPACE.policies[body.get("capability")] = status
                return self._send(200, {**body, "status": status})
            case ["inbox", "messages", message_id, "ack"]:
                found = next((m for m in SPACE.inbox if m["message_id"] == message_id), None)
                if found:
                    found["status"] = "acked"
                return self._send(204)
        self._send(404, {"detail": "not found"})


def main(argv: list[str]) -> None:
    port = int(argv[1]) if len(argv) > 1 else 8091
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()  # noqa: S104 - a stub inside its network


if __name__ == "__main__":
    main(sys.argv)
