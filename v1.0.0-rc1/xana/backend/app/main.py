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
"""Application factory."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import timedelta

import httpx
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel

from app.alerta import AlertaClient
from app.api import (
    alerta,
    auth,
    config,
    diagnostics,
    errors,
    events,
    gateway,
    ifric,
    incidents,
    kms,
    manuals,
    ngsi,
    runs,
    shacl,
    stream,
    streaming,
    users,
)
from app.api.operator import OperatorScope
from app.audit import AuditRequests
from app.auth import KeycloakSession, current_operator
from app.config import Settings, get_llm, load_settings, plain_http_warnings
from app.dataspace.connection import GatewayConnection
from app.dataspace.credentials import CredentialStore
from app.dataspace.gateway import GatewayClient
from app.events.identity import ServiceIdentity
from app.events.subscription import MachineWatch
from app.events.worker import EventWorker
from app.health import HealthService
from app.ifric import RegistryClient
from app.kms import KmsService, PostgresKmsStore
from app.manuals import ManualsService
from app.memory.migrate import Migrator
from app.memory.store import Database, IncidentStore, RunStore
from app.ngsi.broker import ContextBroker
from app.ngsi.contexts import ContextAllowList, deployment_contexts
from app.ngsi.deletions import DeletionLog
from app.ngsi.history import AttributeHistory
from app.ngsi.live import LiveUpdates
from app.ngsi.prefixes import ContextPrefixes
from app.ngsi.stream import ConnectionInScope
from app.redact import RedactingFilter, Redactor
from app.runs.conversation import ConversationDesk
from app.runs.escalation import Escalator
from app.runs.inbox import InboxPoller
from app.runs.machines import MachineResolver
from app.runs.manager import RunManager
from app.runs.model import OPERATOR, RunState
from app.streaming import StreamingService
from app.tracing import tracing_callbacks
from app.users.keycloak_admin import KeycloakAdmin
from app.users.record import UserAdminLog
from app.users.service import UserManagement
from xana_agent import NgsiContextSource, TimescaleHistorySource, Workflow
from xana_agent.conversation import ConversationAgent
from xana_agent.sources import AlertaAlertSource, FusekiOntologySource
from xana_agent.sources.base import AlertSource, ContextSource, HistorySource, IncidentMemory

# How long the shutdown waits for bulk deletions that are still being recorded.
DELETIONS_SETTLE_S = 5

log = logging.getLogger(__name__)


class SignInQueryFilter(logging.Filter):
    """Drops the query from uvicorn's access line of a request under `/api/auth/`: the return from the identity
    provider carries the sign-in's code, `state` and error description there (design 15). Method, path and status
    stay."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        # uvicorn's access line: (client, method, path with query, HTTP version, status).
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str) and args[2].startswith("/api/auth/"):
            record.args = (args[0], args[1], args[2].split("?", 1)[0], args[3], args[4])
        return True


def configure_logging(settings: Settings, redactor: Redactor) -> None:
    """Root logging with secret redaction; uvicorn is started with `log_config=None` so it uses this."""
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RedactingFilter(redactor))
    logging.basicConfig(level=settings.log_level, handlers=[handler], force=True)
    install_access_log_filter()


def install_access_log_filter() -> None:
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, SignInQueryFilter) for item in access.filters):
        access.addFilter(SignInQueryFilter())


@dataclass(frozen=True)
class AgentDeps:
    """What the diagnostic workflow reads from, and how a short machine name is resolved."""

    llm: BaseChatModel
    context: ContextSource
    history: HistorySource
    machines: MachineResolver
    alerts: AlertSource | None = None
    # The same, for triggered runs: they use another identity. None means the above.
    triggered_context: ContextSource | None = None
    triggered_machines: MachineResolver | None = None

    @classmethod
    def from_settings(
        cls,
        s: Settings,
        token: Callable[[], str | None] | None = None,
        triggered_token: Callable[[], str | None] | None = None,
    ) -> AgentDeps:
        return cls(
            triggered_context=NgsiContextSource(
                s.ngsi_url, s.ngsi_tenant, token=triggered_token, context_url=s.ngsi_context_url
            ),
            triggered_machines=MachineResolver(
                s.ngsi_url, s.ngsi_tenant, s.health_timeout_s, token=triggered_token, context_url=s.ngsi_context_url
            ),
            llm=get_llm(s),
            context=NgsiContextSource(s.ngsi_url, s.ngsi_tenant, token=token, context_url=s.ngsi_context_url),
            history=TimescaleHistorySource(
                s.timescale_db_url.get_secret_value(), s.timescale_table, entity_table=s.timescale_entity_table
            ),
            machines=MachineResolver(
                s.ngsi_url, s.ngsi_tenant, s.health_timeout_s, token=token, context_url=s.ngsi_context_url
            ),
            alerts=AlertaAlertSource(s.alerta_url, s.alerta_api_key and s.alerta_api_key.get_secret_value()),
        )


def create_app(
    settings: Settings | None = None,
    health: HealthService | None = None,
    agent: AgentDeps | None = None,
    session: KeycloakSession | None = None,
    gateway_transport: httpx.AsyncBaseTransport | None = None,
    user_admin_transport: httpx.AsyncBaseTransport | None = None,
    manuals_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    redactor = settings.redactor()
    if settings.backend_reload:
        # uvicorn's reloader runs the application in a process of its own, where `python -m app` configured nothing:
        # without this it has no access log, no audit record and no redaction.
        configure_logging(settings, redactor)
    memory_url = settings.postgres_memory_url.get_secret_value()
    migrator = Migrator(memory_url, redactor=redactor, connect_timeout=settings.health_timeout_s)
    session = session or KeycloakSession(settings)
    db = Database(memory_url, settings.health_timeout_s, redactor)
    encryption_key = settings.settings_encryption_key

    async def schema_ready() -> None:
        if not migrator.up_to_date:
            await migrator.apply()

    gateway_connection = GatewayConnection(
        settings,
        CredentialStore(db, encryption_key and encryption_key.get_secret_value(), schema_ready),
        company_id=session.company_id,
        transport=gateway_transport,
    )
    registry = RegistryClient(settings, gateway_connection.token, transport=gateway_transport)
    gateway_client = GatewayClient(gateway_connection, transport=gateway_transport, names=registry.names)
    # The service client's token is verified with the same keys as the operators' (design 10).
    service_identity = ServiceIdentity(settings, verifier=getattr(session, "verifier", None))

    # For what runs without an operator asking: the service identity only, never an operator's token, and never
    # for what someone asks through `/api`.
    triggered_token = service_identity.token

    machine_watch = MachineWatch(
        settings,
        triggered_token,
        session.enabled,
        identity_problem=lambda: service_identity.problem,
        identity_configured=service_identity.configured,
    )
    manuals_service = ManualsService(settings, transport=manuals_transport)
    health = health or HealthService(
        settings,
        migrator,
        token=session.token,
        gateway=gateway_client,
        registry=registry,
        machine_watch=machine_watch,
        rights=session.data_rights,
        manuals=manuals_service,
    )
    agent = agent or AgentDeps.from_settings(settings, token=session.token, triggered_token=triggered_token)
    incident_store = IncidentStore(db)
    callbacks = tracing_callbacks(settings)

    def workflow(memory: IncidentMemory, source: str = OPERATOR) -> Workflow:
        return Workflow(
            agent.llm,
            agent.context if source == OPERATOR else (agent.triggered_context or agent.context),
            agent.history,
            memory,
            threshold=settings.decision_confidence_threshold,
            llm_timeout_s=settings.llm_timeout_s,
            history_window=timedelta(hours=2),
            callbacks=callbacks,
            alerts=agent.alerts,
            manuals=manuals_service.source,
            # The semantic model's limits of the observed attributes, read as the run reads everything else.
            limits=ontology if source == OPERATOR else triggered_ontology,
        )

    escalator = Escalator(
        gateway_client,
        registry,
        agent.context,
        agent.history,
        agent.alerts,
        settings.data_sharing_policy,
        lambda: bool(settings.gateway_url),
    )
    manager = RunManager(
        RunStore(db),
        incident_store,
        workflow,
        agent.machines,
        migrator,
        max_concurrent_rounds=settings.max_concurrent_rounds,
        model_problem=health.model_problem,
        auto_archive_after_s=settings.auto_archive_after_s,
        escalator=escalator,
    )
    ontology = FusekiOntologySource(
        settings.fuseki_url,
        settings.fuseki_dataset,
        settings.fuseki_graph_base,
        token=session.token,
        timeout_s=settings.health_timeout_s,
    )

    triggered_ontology = FusekiOntologySource(
        settings.fuseki_url,
        settings.fuseki_dataset,
        settings.fuseki_graph_base,
        token=triggered_token,
        timeout_s=settings.health_timeout_s,
    )

    def conversation_agent(state: RunState) -> ConversationAgent:
        # The review of what the machine builder sent runs without an operator asking, whoever started the run: it
        # reads as the service identity. A question an operator asks reads with their token.
        own = current_operator() is None
        return ConversationAgent(
            agent.llm,
            (agent.triggered_context or agent.context) if own else agent.context,
            agent.history,
            incident_store.memory_for(state),
            alerts=agent.alerts,
            ontology=triggered_ontology if own else ontology,
            llm_timeout_s=settings.llm_timeout_s,
            callbacks=callbacks,
        )

    run_store = manager._store
    manager.desk = ConversationDesk(manager, gateway_client, escalator, run_store, incident_store, conversation_agent)
    inbox = InboxPoller(gateway_client, manager.desk, settings.inbox_poll_interval_s)
    event_worker = EventWorker(manager, agent.triggered_machines or agent.machines)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        for warning in plain_http_warnings(settings):
            log.warning(warning)
        # Startup never waits for, or fails on, a dependency. If the memory database is not
        # reachable yet, migrations and the restore of stored runs happen on the first request
        # that needs them (or from the memory health check).
        await db.open()
        task = asyncio.create_task(manager.start_up())
        service_identity.start()
        event_worker.start()
        machine_watch.start()
        if settings.gateway_url:
            inbox.start()
            # With sign-in on as well: the backend's own client receives messages with nobody signed in.
            gateway_connection.start()
        live.start()
        if settings.kms_deploy_enabled:
            app.state.kms.watch_builds()  # prepares packages again when the deployer's build key changes
        yield
        await app.state.kms.stop_watching()
        await machine_watch.stop()
        await event_worker.stop()
        await service_identity.close()
        await live.stop()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        try:
            await inbox.stop()
            await manager.shut_down()
            await gateway_connection.close()
            await session.close()
        finally:
            # A bulk deletion cut short by the shutdown is still being recorded: give that a moment.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(app.state.deletions.settled(), DELETIONS_SETTLE_S)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(app.state.users.record.settled(), DELETIONS_SETTLE_S)
            await db.close()

    app = FastAPI(title="XANA AI PDT backend", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.session = session
    app.state.gateway_connection = gateway_connection
    app.state.gateway = gateway_client
    app.state.ifric = registry
    app.state.migrator = migrator
    app.state.health = health
    app.state.runs = manager
    app.state.incidents = incident_store
    app.state.contexts = ContextAllowList(db, deployment_contexts(settings), schema_ready)
    app.state.deletions = DeletionLog(db, schema_ready)
    app.state.users = UserManagement(
        settings,
        KeycloakAdmin(settings, transport=user_admin_transport),
        UserAdminLog(db, schema_ready),
        sign_in=session.enabled,
        end_sessions=session.end_sessions_of,
    )
    app.state.broker = ContextBroker(settings, session.token, contexts=app.state.contexts)
    # Live updates are shared by every operator, so they run on the service identity, with a broker client of their
    # own: the explorer's carries the requesting operator's token.
    live = LiveUpdates(
        settings,
        service_identity.token,
        session.enabled,
        ContextBroker(settings, service_identity.token, contexts=app.state.contexts),
        identity_configured=service_identity.configured,
        claims=service_identity.claims,
    )
    app.state.live = live
    app.state.broker.on_write = live.expect_delivery
    session.on_sign_in.append(gateway_connection.on_sign_in)
    app.state.attribute_history = AttributeHistory(settings, session.token)
    app.state.prefixes = ContextPrefixes(settings.ngsi_context_url)
    app.state.alerta = AlertaClient(settings)
    app.state.ontology = ontology
    app.state.inbox = inbox
    app.state.events = event_worker
    app.state.machine_watch = machine_watch
    app.state.service_identity = service_identity
    app.state.streaming = StreamingService(settings)
    app.state.kms = KmsService(settings, PostgresKmsStore(db), session)
    app.state.manuals = manuals_service
    errors.install(app)
    install_access_log_filter()
    app.add_middleware(ConnectionInScope)
    # Outside the operator's scope, so that it sees whom the route's class found; no CORS middleware, ever (design 4).
    app.add_middleware(OperatorScope)
    app.add_middleware(AuditRequests)

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        """Liveness only: the backend works without its dependencies, so it does not check them."""
        return {"status": "ok"}

    # Every route under /api and both WebSockets declare their class (open, session, read, write, admin, KMS) as a
    # dependency of their own: `app.api.operator`. The webhooks, the deployer's routes and /healthz keep their own
    # checks.
    for router in (
        auth.router,
        diagnostics.router,
        config.router,
        runs.router,
        incidents.router,
        ngsi.router,
        shacl.router,
        alerta.router,
        gateway.router,
        ifric.router,
        stream.router,
        streaming.router,
        kms.router,
        users.router,
        manuals.router,
    ):
        app.include_router(router)
    app.include_router(kms.internal)
    app.include_router(events.router)
    return app
