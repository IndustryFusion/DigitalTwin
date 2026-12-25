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
"""Runs the diagnostic workflow for operators.

Each run is a `RunRecord`: its stored state, a lock that every change takes, the
task of the round in progress and the watchers of its stream. Every change is
written to the memory database before watchers hear of it, so nothing a watcher
saw is missing after a restart.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from app.audit import SERVICE, audit
from app.auth import OperatorSession, acting_as, current_operator
from app.errors import Refused, conflict, invalid, not_found, unavailable
from app.memory.migrate import MigrationError, Migrator
from app.memory.store import IncidentStore, RunStore, StoreRefused, StoreUnavailable
from app.runs.conversation import ConversationDesk, clean
from app.runs.escalation import DELIVERY, FINAL_STATUSES, Escalator, NotPossible, Plan, incident_message
from app.runs.files import Attachment, check_files
from app.runs.machines import MachineResolver
from app.runs.model import (
    ALLOWED,
    AWAITING_MACHINE_BUILDER,
    CONVERSATION,
    FAILED,
    FINISHED,
    OPERATOR,
    OPERATOR_STEPS,
    RUNNING,
    STOPPED,
    RunState,
    outcome_state,
)
from app.runs.stream import GOING_AWAY, QUEUE_LIMIT, UNKNOWN_RUN, Subscriber
from xana_agent import Outcome, Rejection, RoundInput, StepEvent, Workflow
from xana_agent.sources.base import IncidentMemory

log = logging.getLogger(__name__)

MAX_ISSUE = 2000
MAX_TEXT = 4000
OUTBOX_POLL_S = 5
CLOSE_RETRY_S = 60
CLOSE_RETRY_MAX_S = 3600
TRIGGERED_RETRY_AFTER_S = 300
AUTO_ARCHIVE_SWEEP_S = 60  # at most this long after a run is due
NO_ESCALATION = "No dataspace is configured for this installation."
NOT_REOPENABLE = "Only runs with a machine-builder conversation can be reopened."

Work = Literal["analyse", "act"]
WorkflowFactory = Callable[[IncidentMemory, str], Workflow]


class RunRecord:
    def __init__(self, state: RunState) -> None:
        self.state = state
        self.lock = asyncio.Lock()
        self.task: asyncio.Task[None] | None = None
        self.subscribers: set[Subscriber] = set()
        self.busy = False  # an operation is talking to the dataspace, without holding the lock
        self.asking = False  # the incident agent is answering a question


class RunManager:
    def __init__(
        self,
        store: RunStore,
        incidents: IncidentStore,
        workflow: WorkflowFactory,
        machines: MachineResolver,
        migrator: Migrator,
        max_concurrent_rounds: int = 2,
        queue_limit: int = QUEUE_LIMIT,
        clock: Callable[[], datetime] | None = None,
        model_problem: Callable[[], Awaitable[str | None]] | None = None,
        escalator: Escalator | None = None,
        outbox_poll_s: float = OUTBOX_POLL_S,
        auto_archive_after_s: float = 0,
    ) -> None:
        self._auto_archive_after_s = auto_archive_after_s
        self._sweep_task: asyncio.Task[None] | None = None
        self.desk: ConversationDesk | None = None
        self._escalator = escalator
        self._outbox_poll_s = outbox_poll_s
        self._outbox_task: asyncio.Task[None] | None = None
        self._store = store
        self._incidents = incidents
        self._workflow = workflow
        self._model_problem = model_problem
        self._machines = machines
        self._migrator = migrator
        self._slots = asyncio.Semaphore(max_concurrent_rounds)
        self.queue_limit = queue_limit
        self._now = clock or (lambda: datetime.now(UTC))
        self._runs: dict[str, RunRecord] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._ready = False
        self._ready_lock = asyncio.Lock()
        self._reopen_lock = asyncio.Lock()

    # ── Startup and shutdown ─────────────────────────────────────────────────

    async def start_up(self) -> None:
        """Restores stored runs if the memory database is reachable; otherwise the first request retries."""
        if self._escalator is not None:
            self._outbox_task = asyncio.create_task(self._poll_outbox(), name="outbox status")
        if self._auto_archive_after_s > 0:
            self._sweep_task = asyncio.create_task(self._sweep(), name="automatic archive")
        try:
            await self.ready()
        except Refused as refused:
            log.warning("Runs not restored yet: %s", refused.message)

    # What the conversation desk uses.

    def records(self) -> list[RunRecord]:
        return list(self._runs.values())

    def record(self, run_id: str) -> RunRecord:
        return self._record(run_id)

    def is_current(self, rec: RunRecord) -> bool:
        """False once the run has been archived: what still holds its record must not bring it back."""
        return self._runs.get(rec.state.run_id) is rec

    def cancel(self, rec: RunRecord) -> None:
        self._cancel(rec)

    def now(self) -> datetime:
        return self._now()

    def new_run_id(self) -> str:
        return str(uuid.uuid4())

    def make_step(self, node: str, step_input: Any, output: dict[str, Any], round_: int) -> dict[str, Any]:
        return self._step(node, step_input, output, round_)

    async def change(self, rec: RunRecord, **fields: Any) -> None:
        await self._change(rec, **fields)

    def spawn(self, work: Coroutine[Any, Any, None], name: str) -> None:
        task = asyncio.create_task(work, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def shut_down(self) -> None:
        """Cancels rounds in progress without changing their stored state; they run again after a restart."""
        tasks = [*self._tasks, *(t for t in (self._outbox_task, self._sweep_task) if t)]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for rec in self._runs.values():
            for sub in rec.subscribers:
                sub.close(GOING_AWAY)
            rec.subscribers.clear()

    async def ready(self) -> None:
        """Applies migrations and restores the stored runs, once."""
        if self._ready:
            return
        async with self._ready_lock:
            if self._ready:
                return
            try:
                await self._migrator.apply()
                restored = [await self._restore(state) for state in await self._store.load()]
            except MigrationError as error:
                raise unavailable(f"Runs cannot be stored: {error}") from None
            except Exception as error:
                log.warning("Memory database not usable for runs: %s", type(error).__name__)
                raise unavailable("The memory database is not reachable, so runs cannot be stored.") from None
            for rec, work in restored:
                self._runs[rec.state.run_id] = rec
                if work:
                    # Whoever started the round, their session ended with the restart.
                    self._launch(rec, work, restored=True)
            self._ready = True
            if restored:
                log.info("Restored %d runs", len(restored))

    async def _restore(self, state: RunState) -> tuple[RunRecord, Work | None]:
        if state.status != RUNNING:
            return RunRecord(state), None
        steps, work = state.restart_point()
        if steps != state.steps:
            state = await self._store.save(replace(state, steps=steps, updated_at=self._now()))
        return RunRecord(state), work

    # ── Reading ──────────────────────────────────────────────────────────────

    async def list(self) -> list[dict[str, Any]]:
        await self.ready()
        runs = sorted(self._runs.values(), key=lambda r: r.state.started_at, reverse=True)
        return [r.state.summary() for r in runs]

    async def get(self, run_id: str) -> dict[str, Any]:
        await self.ready()
        return self._record(run_id).state.view()

    async def subscribe(self, run_id: str) -> tuple[dict[str, Any], Subscriber]:
        """The run's current state and a subscriber that receives every later event.

        Both are taken under the run's lock, so no event falls between them.
        """
        await self.ready()
        rec = self._record(run_id)
        async with rec.lock:
            sub = Subscriber(self.queue_limit)
            rec.subscribers.add(sub)
            return rec.state.view(), sub

    def unsubscribe(self, run_id: str, sub: Subscriber) -> None:
        rec = self._runs.get(run_id)
        if rec:
            rec.subscribers.discard(sub)

    def _record(self, run_id: str) -> RunRecord:
        rec = self._runs.get(run_id)
        if rec is None:
            raise not_found(f"Run {run_id} does not exist or was archived.")
        return rec

    # ── Operations ───────────────────────────────────────────────────────────

    async def start(self, machine_id: str, issue: str) -> str:
        machine_id, issue = clean(machine_id).strip(), clean(issue).strip()
        if not machine_id:
            raise invalid("Enter the machine.")
        if not issue:
            raise invalid("Describe the issue.")
        if len(issue) > MAX_ISSUE:
            raise invalid(f"The issue is longer than {MAX_ISSUE} characters.")
        await self.ready()
        await self._require_model()
        return await self._create(await self._machines.resolve(machine_id), issue)

    async def start_triggered(self, machine_id: str, issue: str, source: str) -> str | None:
        """Starts a run for an event, unless a run an event started for this machine is still in progress.

        The ID of the run, or None. Raises `unavailable` if the memory database can't be used, and then
        trying again is safe: nothing was stored.
        """
        await self.ready()
        if self._triggered_in_progress(machine_id):
            return None
        try:
            # No check of the language model: nobody is there to read a refusal, so a failed run shows it.
            return await self._create(machine_id, issue, source)
        except StoreRefused as error:
            raise invalid(str(error)) from None
        except StoreUnavailable as error:
            raise unavailable(str(error)) from None

    def _triggered_in_progress(self, machine_id: str) -> bool:
        """A run an event started for this machine is still working on its first analysis.

        It stops counting once that analysis ends: completed, failed, stopped, or waiting for the operator,
        whatever happens to the run afterwards.
        """
        return any(
            r.state.source != OPERATOR
            and r.state.status == RUNNING
            and r.state.round == 1
            and not any(step["node"] in OPERATOR_STEPS for step in r.state.steps)
            and _same_machine(r.state.machine_id, machine_id)
            for r in self._runs.values()
        )

    def failed_lately(self, machine_id: str) -> bool:
        """A triggered run failed for this machine a moment ago: another would fail too, and only add to the list."""
        since = self._now() - timedelta(seconds=TRIGGERED_RETRY_AFTER_S)
        return any(
            r.state.status == FAILED
            and r.state.source != OPERATOR
            and r.state.updated_at > since
            and _same_machine(r.state.machine_id, machine_id)
            for r in self._runs.values()
        )

    async def _create(self, machine_id: str, issue: str, source: str = OPERATOR) -> str:
        now = self._now()
        state = RunState(str(uuid.uuid4()), machine_id, issue, RUNNING, started_at=now, updated_at=now, source=source)
        try:
            state = await self._store.save(state)
        except StoreRefused as error:
            raise invalid(f"{error} The run was not started.") from None
        except StoreUnavailable as error:
            raise unavailable(f"{error} The run was not started.") from None
        rec = RunRecord(state)
        self._runs[state.run_id] = rec
        self._launch(rec, "analyse")
        return state.run_id

    async def clarify(self, run_id: str, text: str, files: list[Attachment]) -> dict[str, str]:
        await self.ready()
        rec = self._record(run_id)
        async with rec.lock:
            self._require(rec, "clarify")
            text, kept = _operator_text(text), check_files(files)
            if not text and not kept:
                raise invalid("Enter a clarification or attach a file.")
            await self._require_model()
            s = rec.state
            step = self._step(
                "clarification", {"question": s.data.get("question")}, {"text": text, "files": kept}, s.round
            )
            await self._change(
                rec,
                step=step,
                status=RUNNING,
                data={},
                round=s.round + 1,
                clarifications=s.clarifications + ((text,) if text else ()),
            )
            self._launch(rec, "analyse")
            return {"status": RUNNING}

    async def confirm(self, run_id: str, confirmed: bool, text: str, files: list[Attachment]) -> dict[str, str]:
        await self.ready()
        rec = self._record(run_id)
        async with rec.lock:
            self._require(rec, "confirm")
            text, kept = _operator_text(text), check_files(files)
            s = rec.state
            proposal = {k: s.data.get(k) for k in ("root_cause", "recommended_action", "confidence")}
            if confirmed:
                output = {"confirmed": True, "root_cause": proposal["root_cause"]}
                output |= {"recommended_action": proposal["recommended_action"], "text": text, "files": kept}
                await self._change(
                    rec, step=self._step("resolution", proposal, output, s.round), status=RUNNING, data={}
                )
                self._launch(rec, "act")
                return {"status": RUNNING}
            if not text:
                raise invalid("Give a reason for rejecting the resolution.")
            await self._require_model()
            rejection = {
                "root_cause": proposal["root_cause"],
                "recommended_action": proposal["recommended_action"],
                "reason": text,
                "at": self._now().isoformat(),
            }
            output = {"confirmed": False, "root_cause": proposal["root_cause"], "reason": text, "files": kept}
            await self._change(
                rec,
                step=self._step("resolution", proposal, output, s.round),
                status=RUNNING,
                data={},
                round=s.round + 1,
                rejected=s.rejected + (rejection,),
            )
            self._launch(rec, "analyse")
            return {"status": RUNNING}

    async def stop(self, run_id: str, reason: str | None) -> dict[str, str]:
        await self.ready()
        rec = self._record(run_id)
        async with rec.lock:
            self._require(rec, "stop")
            text = _operator_text(reason or "") or None
            half_escalated = bool(not rec.state.conversation_id and (rec.state.attempt or {}).get("files_message_id"))
            if self.desk and (half_escalated or (rec.state.conversation_id and rec.state.status in CONVERSATION)):
                conversation = True
            else:
                conversation = False
                data = {"by": "operator", "reason": text, "reopenable": False}
                await self._change(rec, status=STOPPED, data=data, after_save=lambda: self._cancel(rec))
                return {"status": STOPPED}
        if conversation:
            return await self.desk.stop(rec, text)
        return {"status": STOPPED}

    async def archive(self, run_id: str) -> None:
        await self.ready()
        rec = self._record(run_id)
        async with rec.lock:
            await self._archive_locked(rec)

    async def _archive_locked(self, rec: RunRecord) -> None:
        """Archives a run whose lock is held. The state is checked here, as it may have changed meanwhile."""
        run_id = rec.state.run_id
        if not self.is_current(rec):
            raise not_found(f"Run {run_id} does not exist or was archived.")
        self._require(rec, "archive")
        if rec.state.data.get("close_pending"):
            raise conflict(
                "The machine builder hasn't been told yet that this conversation is closed. "
                "It can be archived once that has gone out."
            )
        try:
            await self._incidents.archive(rec.state, self._now())
        except StoreUnavailable as error:
            raise unavailable(f"{error} The run was not archived.") from None
        del self._runs[run_id]
        for sub in rec.subscribers:
            sub.close(UNKNOWN_RUN, {"kind": "not_found", "message": f"Run {run_id} was archived."})
        rec.subscribers.clear()

    # ── Automatic archive ────────────────────────────────────────────────────

    def _due(self, state: RunState) -> bool:
        """Finished, nothing left to send, and unchanged for the configured time."""
        if self._auto_archive_after_s <= 0 or state.status not in FINISHED or state.data.get("close_pending"):
            return False
        return state.updated_at <= self._now() - timedelta(seconds=self._auto_archive_after_s)

    async def archive_due(self) -> list[str]:
        """Archives every run that is due, as an operator archive would. Returns the run IDs archived."""
        try:
            await self.ready()
        except Refused:
            return []
        archived = []
        for rec in list(self._runs.values()):
            if not self._due(rec.state):
                continue
            async with rec.lock:
                # Reopened, sent a message, or archived by an operator while this waited.
                if not self.is_current(rec) or rec.busy or not self._due(rec.state):
                    continue
                try:
                    await self._archive_locked(rec)
                except Refused as refused:
                    log.warning("Run %s was not archived automatically: %s", rec.state.run_id, refused.message)
                    continue
            log.info("Run %s archived automatically", rec.state.run_id)
            archived.append(rec.state.run_id)
        return archived

    async def _sweep(self) -> None:
        every = min(AUTO_ARCHIVE_SWEEP_S, self._auto_archive_after_s)
        while True:
            await asyncio.sleep(every)
            try:
                await self.archive_due()
            except Exception:
                log.exception("Finished runs could not be archived automatically")

    async def escalation_preflight(self, run_id: str) -> dict[str, Any]:
        await self.ready()
        rec = self._record(run_id)
        if self._escalator is None:
            return {"possible": False, "reason": NO_ESCALATION, "recipient": None, "data": [], "sharing_tier": None}
        return await self._escalator.preflight(rec.state)

    async def related_entities(self, run_id: str) -> list[str] | None:
        """The entities linked to the run's machine, read now. None when they can't be read."""
        await self.ready()
        rec = self._record(run_id)
        return await self._escalator.related_ids(rec.state.machine_id) if self._escalator else None

    async def escalate(self, run_id: str) -> dict[str, str]:
        """Sends the incident to the machine builder. A failure leaves the status as it was, to try again."""
        await self.ready()
        rec = self._record(run_id)
        if self._escalator is None:
            raise unavailable(NO_ESCALATION)
        async with rec.lock:
            self._require(rec, "escalate")
            rec.busy = True
        try:
            try:
                plan = await self._escalator.plan(rec.state)
            except NotPossible as reason:
                raise unavailable(str(reason)) from None
            return await self._send_escalation(rec, plan)
        finally:
            rec.busy = False

    async def _send_escalation(self, rec: RunRecord, plan: Plan) -> dict[str, str]:
        escalator = self._escalator
        state = rec.state
        ref = f"ESC-{state.incident_id}"
        attempt = dict(state.attempt or {})
        names: list[str] = attempt.get("files", [])
        try:
            if not attempt.get("files_message_id"):
                files = await escalator.files(state, plan.sharing)
                names = [name for name, _ in files]
                await self._add_policy_check(rec, plan, names)
                attempt = {
                    "files": names,
                    "capabilities": list(plan.sharing.allowed),
                    "receiver": plan.builder.company_id,
                    "files_message_id": await escalator.send_files(plan, files),
                }
                await self._remember_attempt(rec, attempt)
            if not attempt.get("conversation_id"):
                attempt["conversation_id"] = await escalator.conversation_of(attempt["files_message_id"])
                await self._remember_attempt(rec, attempt)
            request_id = await escalator.send_request(
                plan, attempt["conversation_id"], incident_message(state, ref, plan, names)
            )
        except Refused as refused:
            await self._add_failure(rec, refused.message, attempt)
            raise
        return await self._mark_escalated(rec, plan, ref, attempt, request_id)

    async def _mark_escalated(
        self, rec: RunRecord, plan: Plan, ref: str, attempt: dict[str, Any], request_id: str
    ) -> dict[str, str]:
        now = self._now().isoformat()
        # What the first attempt sent, as access may have changed before this one.
        sharing = plan.sharing.narrowed_to(attempt.get("capabilities", list(plan.sharing.allowed)))
        escalation = {
            "ref": ref,
            "recipient": plan.recipient(),
            "tier": sharing.tier,
            "data": sharing.data(),
            "files": attempt["files"],
            "sent_at": now,
        }
        output = {
            "escalation_ref": ref,
            "recipient": plan.builder.name,
            "tier": sharing.tier,
            "sent": [item["label"] for item in sharing.data()],
            "conversation_id": attempt["conversation_id"],
            "message_id": request_id,
            "files_message_id": attempt["files_message_id"],
        }
        outbox = (
            {"message_id": attempt["files_message_id"], "status": "pending", "kind": "files"},
            {"message_id": request_id, "status": "pending", "kind": "request"},
        )
        async with rec.lock:
            step = self._step("escalate", {"confidence": rec.state.data.get("confidence")}, output, rec.state.round)
            await self._change(
                rec,
                step=step,
                status=AWAITING_MACHINE_BUILDER,
                data={"escalation_ref": ref, "builder": plan.builder.name},
                escalation=escalation,
                outbox=outbox,
                conversation_id=attempt["conversation_id"],
                attempt=None,
            )
        return {"status": AWAITING_MACHINE_BUILDER, "escalation_ref": ref}

    async def _add_policy_check(self, rec: RunRecord, plan: Plan, names: list[str]) -> None:
        sharing = plan.sharing
        output = {
            "tier": sharing.tier,
            "recipient": plan.builder.name,
            "sent": [item["label"] for item in sharing.data()],
            "files": names,
            "withheld": [f"{item['label']}: {item['reason']}" for item in sharing.withheld],
            "decision": f"Going out under the tier {sharing.tier}; nothing beyond it, or the builder's access.",
        }
        async with rec.lock:
            await self._change(rec, step=self._step("policy_check", {"tier": sharing.tier}, output, rec.state.round))

    async def _remember_attempt(self, rec: RunRecord, attempt: dict[str, Any]) -> None:
        async with rec.lock:
            await self._change(rec, attempt=dict(attempt))

    async def _add_failure(self, rec: RunRecord, reason: str, attempt: dict[str, Any]) -> None:
        output = {"error": reason, "files_sent": bool(attempt.get("files_message_id"))}
        async with rec.lock:
            try:
                await self._change(rec, step=self._step("escalate_failed", {}, output, rec.state.round))
            except Refused as refused:
                log.warning("Run %s: a failed escalation was not recorded: %s", rec.state.run_id, refused.message)

    async def outbox_status(self, run_id: str) -> list[dict[str, Any]]:
        await self.ready()
        return self._record(run_id).state.outbox_status()

    # ── Outbox status ────────────────────────────────────────────────────────

    async def _poll_outbox(self) -> None:
        while True:
            await asyncio.sleep(self._outbox_poll_s)
            try:
                await self.check_outbox()
            except Exception:
                log.exception("The outbox status could not be checked")

    async def check_outbox(self) -> None:
        """Asks about every message not yet final. One that can't be asked about stays as it is, for the next time."""
        for rec in list(self._runs.values()):
            if any(entry["status"] == "pending" for entry in rec.state.outbox):
                await self._check_run_outbox(rec)

    async def _check_run_outbox(self, rec: RunRecord) -> None:
        answers = {}
        for entry in rec.state.outbox:
            if entry["status"] != "pending":
                continue
            try:
                answers[entry["message_id"]] = await self._escalator.gateway.message_status(entry["message_id"])
            except Refused as refused:
                log.info("Run %s: delivery not known yet: %s", rec.state.run_id, refused.message)
        async with rec.lock:
            if not self.is_current(rec):
                return
            changed = False
            closes_failed = []
            outbox = []
            for entry in rec.state.outbox:
                answer = answers.get(entry["message_id"])
                if answer and answer["status"] in FINAL_STATUSES:
                    entry = {**entry, "status": DELIVERY[answer["status"]]}
                    if answer.get("error_message"):
                        entry["error"] = answer["error_message"]
                    changed = True
                    if entry["status"] == "failed" and (entry.get("close") or self._is_close(rec, entry["message_id"])):
                        closes_failed.append(entry.get("error") or "The machine builder didn't receive the close.")
                outbox.append(entry)
            if changed:
                fields: dict[str, Any] = {}
                if closes_failed and rec.state.status == STOPPED:
                    data = rec.state.data | {"close_pending": True, "close_problem": closes_failed[-1]}
                    fields["data"] = data | self.close_backoff(rec.state.data)
                await self._change(rec, outbox=tuple(outbox), **fields)

    def close_backoff(self, data: dict[str, Any]) -> dict[str, Any]:
        """When to try a failed close again: later each time, as a receiver that is down stays so for a while."""
        attempts = int(data.get("close_attempts") or 0) + 1
        wait = min(CLOSE_RETRY_S * 2 ** (attempts - 1), CLOSE_RETRY_MAX_S)
        return {"close_attempts": attempts, "close_retry_at": (self._now() + timedelta(seconds=wait)).isoformat()}

    def close_is_due(self, data: dict[str, Any]) -> bool:
        due = data.get("close_retry_at")
        return not due or datetime.fromisoformat(due) <= self._now()

    @staticmethod
    def _is_close(rec: RunRecord, message_id: str) -> bool:
        return any(
            step["node"] == "message"
            and step["output"].get("message_id") == message_id
            and step["output"].get("act") == "close"
            for step in rec.state.steps
        )

    async def reopen(self, run_id: str) -> dict[str, str]:
        await self.ready()
        self._record(run_id)
        if self.desk is None:
            raise conflict(NOT_REOPENABLE)
        return await self.desk.reopen(run_id)

    async def reopen_incident(self, incident_id: int) -> str:
        await self.ready()
        async with self._reopen_lock:
            try:
                incident = await self._incidents.get(incident_id)
            except StoreUnavailable as error:
                raise unavailable(str(error)) from None
            if incident is None:
                raise not_found(f"Incident {incident_id} does not exist.")
            reopened = incident["reopened_run_id"]
            if reopened and reopened in self._runs:
                raise conflict(f"Incident {incident['number']} is already open again as run {reopened}.")
            if self.desk and incident.get("conversation_id") and incident.get("escalation"):
                run_id = await self._continue_conversation(incident)
            else:
                await self._require_model()
                run_id = await self._create(incident["machine_id"], incident["issue"])
            try:
                await self._incidents.set_reopened(incident_id, run_id)
            except StoreUnavailable:
                log.warning("Incident %s reopened as %s, but the link was not stored", incident_id, run_id)
            return run_id

    async def _continue_conversation(self, incident: dict[str, Any]) -> str:
        state = await self.desk.reopen_incident(incident)
        try:
            state = await self._store.save(state)
        except StoreUnavailable as error:
            raise unavailable(f"{error} The conversation was reopened, but the run was not stored.") from None
        self._runs[state.run_id] = RunRecord(state)
        return state.run_id

    def _require(self, rec: RunRecord, operation: str) -> None:
        if rec.busy:
            raise conflict("The run is being sent to the machine builder. Try again when that has finished.")
        if rec.state.status not in ALLOWED[operation]:
            allowed = " or ".join(ALLOWED[operation])
            raise conflict(f"The run is {rec.state.status}; {_NAMES[operation]} is possible only when it is {allowed}.")

    # ── Rounds ───────────────────────────────────────────────────────────────

    def _launch(self, rec: RunRecord, work: Work, restored: bool = False) -> None:
        """Starts a round. An operator's round carries the token of the operator whose request starts it (start,
        clarify, confirm, reopen) while their session lasts; a triggered run's, and a restored one's, no operator's."""
        started_by = None if restored or rec.state.source != OPERATOR else current_operator()
        task = asyncio.create_task(self._round(rec, work, started_by), name=f"run {rec.state.run_id} {work}")
        rec.task = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _cancel(self, rec: RunRecord) -> None:
        if rec.task is not None:
            rec.task.cancel()
            rec.task = None

    async def _require_model(self) -> None:
        if self._model_problem is not None and (problem := await self._model_problem()):
            raise unavailable(problem)

    async def _round(self, rec: RunRecord, work: Work, started_by: OperatorSession | None = None) -> None:
        # The audit record names who the round runs for: the operator whose request started it, or the service
        # identity for a triggered run (design 16).
        who = started_by if rec.state.source == OPERATOR else SERVICE
        run_id = rec.state.run_id
        audit("round", who, run_id=run_id, outcome="started")
        outcome = "cancelled"
        try:
            with acting_as(started_by):
                await self._run_round(rec, work)
            outcome = rec.state.status
        finally:
            audit("round", who, run_id=run_id, outcome=outcome)

    async def _run_round(self, rec: RunRecord, work: Work) -> None:
        task = asyncio.current_task()
        try:
            async with self._slots:
                state = rec.state
                workflow = self._workflow(self._incidents.memory_for(state), state.source)
                round_input = RoundInput(
                    machine_id=state.machine_id,
                    issue=state.issue,
                    round=state.round,
                    clarifications=list(state.clarifications),
                    rejected=[Rejection(root_cause=r["root_cause"], reason=r["reason"]) for r in state.rejected],
                )
                if work == "act":
                    events = workflow.act(round_input, state.last_decision() or {}, list(state.steps))
                else:
                    events = workflow.analyse(
                        round_input,
                        {
                            "langfuse_session_id": state.run_id,
                            "run_id": state.run_id,
                            "machine_id": state.machine_id,
                            "round": state.round,
                        },
                    )
                async with contextlib.aclosing(events):
                    async for event in events:
                        async with rec.lock:
                            if rec.task is not task:
                                return  # stopped meanwhile: the step is discarded
                            if isinstance(event, StepEvent):
                                await self._change(rec, step=event.as_dict() | {"round": state.round})
                            else:
                                await self._finish(rec, event)
        except asyncio.CancelledError:
            raise
        except Refused as refused:
            await self._fail(rec, task, refused.message)
        except Exception:
            log.exception("Run %s: round failed", rec.state.run_id)
            await self._fail(rec, task, "The round ended unexpectedly.")

    async def _finish(self, rec: RunRecord, outcome: Outcome) -> None:
        status, data = outcome_state(outcome, rec.state.rejected)
        await self._change(rec, status=status, data=data)
        rec.task = None

    async def _fail(self, rec: RunRecord, task: asyncio.Task[None] | None, error: str) -> None:
        async with rec.lock:
            if rec.task is not task:
                return
            rec.task = None
            data = {"error": error, "node": None}
            try:
                await self._change(rec, status=FAILED, data=data)
            except Refused:
                # Not stored: after a restart the round runs again from its stored state.
                rec.state = replace(rec.state, status=FAILED, data=data, updated_at=self._now())
                self._publish_status(rec)

    # ── Changes ──────────────────────────────────────────────────────────────

    def _step(self, node: str, step_input: dict[str, Any], output: dict[str, Any], round_: int) -> dict[str, Any]:
        return {"node": node, "input": step_input, "output": output, "at": self._now().isoformat(), "round": round_}

    async def _change(
        self,
        rec: RunRecord,
        step: dict[str, Any] | None = None,
        after_save: Callable[[], None] | None = None,
        processed: str | None = None,
        **fields: Any,
    ) -> None:
        """Stores the change, then tells the watchers: the step first, then the status."""
        if not self.is_current(rec):
            raise not_found(f"Run {rec.state.run_id} was archived.")
        steps = rec.state.steps + ((step,) if step else ())
        try:
            changed = replace(rec.state, steps=steps, updated_at=self._now(), **fields)
            rec.state = await self._store.save(changed, processed) if processed else await self._store.save(changed)
        except StoreUnavailable as error:
            raise unavailable(f"{error} The change was not saved.") from None
        if after_save:
            after_save()
        if step:
            self._publish(rec, {"type": "step", **step})
        if "status" in fields:
            self._publish_status(rec)

    def _publish_status(self, rec: RunRecord) -> None:
        s = rec.state
        self._publish(rec, {"type": "status", "status": s.status, "data": s.data, "summary": s.summary()})

    @staticmethod
    def _publish(rec: RunRecord, event: dict[str, Any]) -> None:
        for sub in list(rec.subscribers):
            if not sub.push(event):
                rec.subscribers.discard(sub)


_NAMES = {
    "clarify": "a clarification",
    "confirm": "confirming or rejecting",
    "stop": "stopping",
    "archive": "archiving",
    "escalate": "escalating",
}


def _same_machine(one: str, other: str) -> bool:
    """Also a short name that couldn't be resolved, and the identifier it ends."""
    if one == other:
        return True
    return (":" not in other and one.endswith(f":{other}")) or (":" not in one and other.endswith(f":{one}"))


def _operator_text(text: str) -> str:
    text = text.strip()
    if len(text) > MAX_TEXT:
        raise invalid(f"The text is longer than {MAX_TEXT} characters.")
    return text
