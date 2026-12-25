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
"""KMS packages: kept here, deployed by the platform's deployer Job (its contract 1), served to it alone.

XANA never deploys itself. It starts the Job the platform's chart templates in ConfigMap `kms-deployer-job`, hands it
the package through `/internal/kms/packages/{digest}` (checked with a TokenReview), and reads the Job's progress from
its Pod's log and its result from the termination message.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import copy
import hashlib
import io
import json
import logging
import re
import secrets
import zipfile
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import yaml

from app.config import Settings
from app.errors import Refused, conflict, invalid, not_found, unauthorized, unavailable
from app.streaming import KubeProblem, KubeReader

log = logging.getLogger(__name__)

# The validation is deployed and undeployed; the model is only imported (idempotent, nothing recorded to undo).
# A package is verified once, at upload: the deployer's `verify` action checks it against the SemForge SDK; XANA's
# record of that action is the verdict.
ALLOWED = {("validation", "deploy"), ("validation", "undeploy"), ("model", "import"), ("package", "verify")}
WITH_PACKAGE = {"deploy", "import", "verify"}
# The verify Job also builds the package (prepares it) and PUTs the build to XANA, which keeps it for the deploy Jobs.
# The deployer publishes its current build key and, per package, the build it made in PREPARED (XANA only reads it);
# when the key changes (a new image or new build settings), XANA prepares the packages again, one at a time.
PREPARED = "kms-deployer-prepared"
MAX_BUILD_BYTES = 64 * 1024 * 1024
BUILD_KEY = re.compile(r"^[A-Za-z0-9._:+-]{1,128}$")
# A prepared build's validation fingerprint, as a deploy of it compares with the running one: the decision before the
# click (unchanged, replace or first) needs no dry-run Job.
FINGERPRINT = re.compile(r"^[0-9a-f]{64}$")
WITH_BUILD = {"deploy", "verify"}
# A deploy reports itself deployed before its re-snapshot and catch-up end; both go on in the same Job. Its progress
# lines: "<time> kms-deployer progress: {phase, validation, job, step, steps}", phases catching-up, snapshots-done,
# consumers-quiet, alerts-posted; the resync's steps: "step k/n name: started|done".
PROGRESS = re.compile(r"kms-deployer progress: (\{.*\})\s*$")
RESYNC_STEP = re.compile(r"^step (\d+)/(\d+) (.+): (started|done)$")
DEPLOYED_TARGETS = ("validation",)
STATE_CONFIGMAP = {"validation": "shacl-validation-fingerprint"}
LEASE = {"validation": "kms-deployer-validation", "model": "kms-deployer-model"}
OUTCOMES = {0: "succeeded", 1: "failed", 2: "invalid", 3: "rejected", 4: "busy", 5: "precondition"}
AUDIENCE = "kms-deployer-package"
MAX_PACKAGE_BYTES = 40 * 1024 * 1024
# A 40 MB package as a base64 data URL in the JSON body, with room for its name and the JSON around it
MAX_UPLOAD_BODY_BYTES = 4 * -(-MAX_PACKAGE_BYTES // 3) + 64 * 1024


def upload_too_large() -> Refused:
    return Refused(
        "invalid", f"The upload is too large: a package may have at most {MAX_PACKAGE_BYTES // (1024 * 1024)} MB.", 413
    )


RECORD_LIMIT = 50
# The history of KMS actions: every deploy, undeploy and import an operator asks for, whatever came of it. Read newest
# first, at most HISTORY_MAX entries at a time; a reason is cut to REASON_MAX characters.
HISTORY_ACTIONS = {"deploy", "undeploy", "import"}
HISTORY_RESULTS = ("running", "ok", "failed", "refused")
HISTORY_LIMIT = 50
HISTORY_MAX = 200
# What the history keeps (settings KMS_HISTORY_MAX_ENTRIES, KMS_HISTORY_MAX_AGE_DAYS); pruned whenever one is added.
HISTORY_KEEP_ENTRIES = 1000
HISTORY_KEEP_DAYS = 365
REASON_MAX = 300
JOB_KEPT_S = 24 * 3600  # the deployer's ttlSecondsAfterFinished: an older action's Job and Pod are gone
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
VERSION = re.compile(r"^\d+\.\d+\.\d+$")
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
JOB = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
STEP = re.compile(r"^(\S+Z) kms-deployer: (\w+) (started|completed|failed)(?:: (.*))?$")
RESULT_LINE = "kms-deployer result: "


# ── Package identity, as the kms-package contract defines it ────────────────


def identify(data: bytes) -> dict[str, Any]:
    """Name, version, format and digest of a packed package; refuses anything the deployer would refuse."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise invalid("The file is not a zip archive.") from None
    with archive:
        entries = {info.filename: info for info in archive.infolist() if not info.is_dir()}
        if "SHA256SUMS" not in entries:
            raise invalid("The archive has no SHA256SUMS: it is not a packed KMS package.")
        sums_bytes = archive.read("SHA256SUMS")
        listed: dict[str, str] = {}
        for line in sums_bytes.decode("utf-8", "replace").splitlines():
            if line.strip():
                checksum, _, path = line.partition("  ")
                listed[path.strip()] = checksum.strip().lower()
        for path in sorted(entries):
            if path == "SHA256SUMS":
                continue
            if path not in listed:
                raise invalid(f"The entry {path} is not listed in SHA256SUMS.")
            if hashlib.sha256(archive.read(path)).hexdigest() != listed[path]:
                raise invalid(f"The entry {path} does not match its SHA-256 in SHA256SUMS.")
        missing = sorted(set(listed) - set(entries))
        if missing:
            raise invalid(f"SHA256SUMS lists {missing[0]}, which the archive does not hold.")
        if "kms.yaml" not in entries:
            raise invalid("The archive has no kms.yaml: it is not a KMS package.")
        try:
            descriptor = yaml.safe_load(archive.read("kms.yaml"))
        except yaml.YAMLError:
            raise invalid("kms.yaml does not parse.") from None
    if not isinstance(descriptor, dict):
        raise invalid("kms.yaml declares no name, version and format.")
    name, version, fmt = (str(descriptor.get(k, "")) for k in ("name", "version", "format"))
    if not NAME.match(name):
        raise invalid(f"kms.yaml declares no valid name: {name or 'none'}.")
    if not VERSION.match(version):
        raise invalid(f"kms.yaml declares no valid version (MAJOR.MINOR.PATCH): {version or 'none'}.")
    if not fmt.isdigit():
        raise invalid("kms.yaml declares no format.")
    if int(fmt) > 1:
        raise invalid(f"The package has format {fmt}; this XANA reads format 1 only.")
    return {
        "name": name,
        "version": version,
        "format": int(fmt),
        "digest": "sha256:" + hashlib.sha256(sums_bytes).hexdigest(),
        "size": len(data),
    }


def decode_data_url(data_url: str, limit: bool = True) -> bytes:
    """The bytes of a base64 data URL; above MAX_PACKAGE_BYTES refused as a package, unless `limit` is false and the
    caller checks a limit of its own."""
    _, comma, payload = data_url.partition(",")
    if not comma:
        raise invalid("The upload is not a data URL.")
    try:
        data = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise invalid("The upload is not valid base64.") from None
    if limit and len(data) > MAX_PACKAGE_BYTES:
        raise invalid(f"The package is larger than {MAX_PACKAGE_BYTES // (1024 * 1024)} MB.")
    return data


# ── The deployer's log and result ───────────────────────────────────────────


def parse_steps(log: str) -> list[dict[str, Any]]:
    """The deployer's steps in order, each at its latest state."""
    steps: dict[str, dict[str, Any]] = {}
    for line in log.splitlines():
        match = STEP.match(line.strip())
        if match:
            at, step, status, reason = match.groups()
            steps[step] = {"step": step, "status": status, "at": at, "reason": reason}
    return list(steps.values())


def progress_of(log: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
    """From a deploy's log: its first catching-up progress (it is deployed), its newest progress, and the newest
    step of its resync."""
    deployed = latest = step = None
    for line in log.splitlines():
        found = PROGRESS.search(line.strip())
        if found:
            try:
                value = json.loads(found.group(1))
            except ValueError:
                value = None
            if isinstance(value, dict):
                latest = value
                if deployed is None and value.get("phase") == "catching-up":
                    deployed = value
            continue
        matched = RESYNC_STEP.match(line.strip())
        if matched:
            k, n, name, status = matched.groups()
            step = {"step": int(k), "steps": int(n), "name": name, "status": status}
    return deployed, latest, step


def result_of(message: str | None, log: str) -> dict[str, Any] | None:
    for text in (
        message or "",
        *(line[len(RESULT_LINE) :] for line in reversed(log.splitlines()) if line.startswith(RESULT_LINE)),
    ):
        try:
            found = json.loads(text)
        except ValueError:
            continue
        if isinstance(found, dict):
            return found
    return None


# ── The record ──────────────────────────────────────────────────────────────


class KmsStore(Protocol):
    async def add_package(self, package: dict[str, Any], content: bytes, by: str) -> dict[str, Any]: ...
    async def packages(self) -> list[dict[str, Any]]: ...
    async def package(self, digest: str) -> dict[str, Any] | None: ...
    async def content(self, digest: str) -> bytes | None: ...
    async def remove_package(self, digest: str) -> None: ...
    async def put_build(self, digest: str, content: bytes, key: str) -> bool: ...
    async def build(self, digest: str) -> tuple[bytes, str] | None: ...
    async def builds(self) -> dict[str, str]: ...
    async def add_action(self, action: dict[str, Any]) -> None: ...
    async def finish_action(self, job: str, outcome: str, exit_code: int | None, result: Any) -> None: ...
    async def action(self, job: str) -> dict[str, Any] | None: ...
    async def actions(self, limit: int) -> list[dict[str, Any]]: ...
    async def checks(self) -> list[dict[str, Any]]: ...
    async def add_history(
        self, entry: dict[str, Any], *, max_entries: int = HISTORY_KEEP_ENTRIES, max_age_days: int = HISTORY_KEEP_DAYS
    ) -> None: ...
    async def finish_history(self, job: str, result: str, reason: str | None) -> None: ...
    async def history(self, limit: int) -> list[dict[str, Any]]: ...


class MemoryKmsStore:
    """The record in memory: for tests and a backend without its database."""

    def __init__(self) -> None:
        self.uploads: dict[str, dict[str, Any]] = {}
        self.contents: dict[str, bytes] = {}
        self.records: dict[str, dict[str, Any]] = {}
        self.built: dict[str, tuple[bytes, str]] = {}
        self.entries: list[dict[str, Any]] = []
        self._next_id = 0

    async def add_package(self, package: dict[str, Any], content: bytes, by: str) -> dict[str, Any]:
        if package["digest"] not in self.uploads:
            self.uploads[package["digest"]] = {**package, "uploaded_by": by, "uploaded_at": now()}
            self.contents[package["digest"]] = content
        return self.uploads[package["digest"]]

    async def packages(self) -> list[dict[str, Any]]:
        return sorted(self.uploads.values(), key=lambda p: p["uploaded_at"], reverse=True)

    async def package(self, digest: str) -> dict[str, Any] | None:
        return self.uploads.get(digest)

    async def content(self, digest: str) -> bytes | None:
        return self.contents.get(digest)

    async def remove_package(self, digest: str) -> None:
        self.uploads.pop(digest, None)
        self.contents.pop(digest, None)
        self.built.pop(digest, None)

    async def put_build(self, digest: str, content: bytes, key: str) -> bool:
        if digest not in self.uploads:
            return False
        self.built[digest] = (content, key)
        return True

    async def build(self, digest: str) -> tuple[bytes, str] | None:
        return self.built.get(digest)

    async def builds(self) -> dict[str, str]:
        return {digest: key for digest, (_, key) in self.built.items()}

    async def add_action(self, action: dict[str, Any]) -> None:
        self.records[action["job"]] = dict(action)

    async def finish_action(self, job: str, outcome: str, exit_code: int | None, result: Any) -> None:
        self.records[job].update(outcome=outcome, exit_code=exit_code, result=result, finished_at=now())

    async def action(self, job: str) -> dict[str, Any] | None:
        found = self.records.get(job)
        return dict(found) if found else None

    async def actions(self, limit: int) -> list[dict[str, Any]]:
        return sorted(self.records.values(), key=lambda a: a["requested_at"], reverse=True)[:limit]

    async def checks(self) -> list[dict[str, Any]]:
        return [
            dict(a)
            for a in sorted(self.records.values(), key=lambda a: a["requested_at"], reverse=True)
            if a.get("action") == "verify" and (a.get("package") or {}).get("digest") in self.uploads
        ]

    async def add_history(
        self, entry: dict[str, Any], *, max_entries: int = HISTORY_KEEP_ENTRIES, max_age_days: int = HISTORY_KEEP_DAYS
    ) -> None:
        self._next_id += 1
        self.entries.append({**entry, "id": self._next_id, "at": entry.get("at") or now(), "finished_at": None})
        # Pruned on write: none older than max_age_days, and only the newest max_entries.
        cutoff = datetime.now(UTC) - timedelta(days=max_age_days)
        kept = [e for e in self.entries if datetime.fromisoformat(e["at"]) >= cutoff]
        kept.sort(key=lambda e: (e["at"], e["id"]), reverse=True)
        self.entries = kept[:max_entries][::-1]

    async def finish_history(self, job: str, result: str, reason: str | None) -> None:
        for entry in self.entries:
            if entry.get("job") == job and entry["finished_at"] is None:
                entry.update(result=result, reason=reason, finished_at=now())

    async def history(self, limit: int) -> list[dict[str, Any]]:
        newest = sorted(self.entries, key=lambda e: (e["at"], e["id"]), reverse=True)
        return [dict(e) for e in newest[:limit]]


class PostgresKmsStore:
    """The record in the memory database (migrations 009_kms.sql, 011_kms_prepared.sql, 013_kms_history.sql)."""

    def __init__(self, db: Any) -> None:
        self._db = db

    async def add_package(self, package: dict[str, Any], content: bytes, by: str) -> dict[str, Any]:
        async with self._db.transaction() as conn:
            await conn.execute(
                "INSERT INTO kms_packages (digest, name, version, format, size, content, uploaded_by)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (digest) DO NOTHING",
                (
                    package["digest"],
                    package["name"],
                    package["version"],
                    package["format"],
                    package["size"],
                    content,
                    by,
                ),
            )
        found = await self.package(package["digest"])
        assert found is not None
        return found

    async def packages(self) -> list[dict[str, Any]]:
        async with self._db.transaction() as conn:
            cur = await conn.execute(
                "SELECT digest, name, version, format, size, uploaded_by, uploaded_at FROM kms_packages"
                " ORDER BY uploaded_at DESC"
            )
            return [_iso(row) for row in await cur.fetchall()]

    async def package(self, digest: str) -> dict[str, Any] | None:
        async with self._db.transaction() as conn:
            cur = await conn.execute(
                "SELECT digest, name, version, format, size, uploaded_by, uploaded_at FROM kms_packages"
                " WHERE digest = %s",
                (digest,),
            )
            row = await cur.fetchone()
        return _iso(row) if row else None

    async def content(self, digest: str) -> bytes | None:
        async with self._db.transaction() as conn:
            cur = await conn.execute("SELECT content FROM kms_packages WHERE digest = %s", (digest,))
            row = await cur.fetchone()
        return bytes(row["content"]) if row else None

    async def remove_package(self, digest: str) -> None:
        # The record keeps the package's name, version and digest in every action; only the file goes.
        async with self._db.transaction() as conn:
            await conn.execute("DELETE FROM kms_packages WHERE digest = %s", (digest,))  # its build goes along

    async def put_build(self, digest: str, content: bytes, key: str) -> bool:
        async with self._db.transaction() as conn:
            cur = await conn.execute(
                "INSERT INTO kms_builds (digest, build_key, content, size)"
                " SELECT digest, %s, %s, %s FROM kms_packages WHERE digest = %s"
                " ON CONFLICT (digest) DO UPDATE SET build_key = EXCLUDED.build_key, content = EXCLUDED.content,"
                " size = EXCLUDED.size, stored_at = now()",
                (key, content, len(content), digest),
            )
            return cur.rowcount == 1

    async def build(self, digest: str) -> tuple[bytes, str] | None:
        async with self._db.transaction() as conn:
            cur = await conn.execute("SELECT content, build_key FROM kms_builds WHERE digest = %s", (digest,))
            row = await cur.fetchone()
        return (bytes(row["content"]), row["build_key"]) if row else None

    async def builds(self) -> dict[str, str]:
        async with self._db.transaction() as conn:
            cur = await conn.execute("SELECT digest, build_key FROM kms_builds")
            return {row["digest"]: row["build_key"] for row in await cur.fetchall()}

    async def add_action(self, action: dict[str, Any]) -> None:
        package = action.get("package") or {}
        async with self._db.transaction() as conn:
            await conn.execute(
                "INSERT INTO kms_actions (job, target, action, dry_run, package_name, package_version,"
                " package_digest, requested_by, requested_at, outcome, build)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    action["job"],
                    action["target"],
                    action["action"],
                    action["dry_run"],
                    package.get("name"),
                    package.get("version"),
                    package.get("digest"),
                    action["requested_by"],
                    action["requested_at"],
                    action.get("outcome"),
                    action.get("build"),
                ),
            )

    async def finish_action(self, job: str, outcome: str, exit_code: int | None, result: Any) -> None:
        async with self._db.transaction() as conn:
            await conn.execute(
                "UPDATE kms_actions SET outcome = %s, exit_code = %s, result = %s, finished_at = now()"
                " WHERE job = %s AND finished_at IS NULL",
                (outcome, exit_code, json.dumps(result) if result is not None else None, job),
            )

    async def action(self, job: str) -> dict[str, Any] | None:
        async with self._db.transaction() as conn:
            cur = await conn.execute(
                "SELECT job, target, action, dry_run, package_name, package_version, package_digest, requested_by,"
                " requested_at, outcome, exit_code, result, finished_at, build FROM kms_actions WHERE job = %s",
                (job,),
            )
            row = await cur.fetchone()
        return _action_row(row) if row else None

    async def actions(self, limit: int) -> list[dict[str, Any]]:
        async with self._db.transaction() as conn:
            cur = await conn.execute(
                "SELECT job, target, action, dry_run, package_name, package_version, package_digest, requested_by,"
                " requested_at, outcome, exit_code, result, finished_at, build FROM kms_actions"
                " ORDER BY requested_at DESC LIMIT %s",
                (limit,),
            )
            return [_action_row(row) for row in await cur.fetchall()]

    async def checks(self) -> list[dict[str, Any]]:
        async with self._db.transaction() as conn:
            cur = await conn.execute(
                "SELECT job, target, action, dry_run, package_name, package_version, package_digest, requested_by,"
                " requested_at, outcome, exit_code, result, finished_at, build FROM kms_actions"
                " WHERE action = 'verify' AND package_digest IN (SELECT digest FROM kms_packages)"
                " ORDER BY requested_at DESC",
            )
            return [_action_row(row) for row in await cur.fetchall()]

    async def add_history(
        self, entry: dict[str, Any], *, max_entries: int = HISTORY_KEEP_ENTRIES, max_age_days: int = HISTORY_KEEP_DAYS
    ) -> None:
        package = entry.get("package") or {}
        async with self._db.transaction() as conn:
            await conn.execute(
                "INSERT INTO kms_history (operator, action, target, dry_run, package_name, package_version,"
                " package_digest, job, result, reason) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    entry["operator"],
                    entry["action"],
                    entry["target"],
                    entry["dry_run"],
                    package.get("name"),
                    package.get("version"),
                    package.get("digest"),
                    entry.get("job"),
                    entry["result"],
                    entry.get("reason"),
                ),
            )
            # Pruned on write, in the same transaction: the entries older than max_age_days, and those beyond the
            # newest max_entries; both found through the index kms_history_newest (at DESC, id DESC).
            await conn.execute(
                "DELETE FROM kms_history WHERE at < now() - make_interval(days => %s)"
                " OR id IN (SELECT id FROM kms_history ORDER BY at DESC, id DESC OFFSET %s)",
                (max_age_days, max_entries),
            )

    async def finish_history(self, job: str, result: str, reason: str | None) -> None:
        async with self._db.transaction() as conn:
            await conn.execute(
                "UPDATE kms_history SET result = %s, reason = %s, finished_at = now()"
                " WHERE job = %s AND finished_at IS NULL",
                (result, reason, job),
            )

    async def history(self, limit: int) -> list[dict[str, Any]]:
        async with self._db.transaction() as conn:
            cur = await conn.execute(
                "SELECT id, at, operator, action, target, dry_run, package_name, package_version, package_digest, job,"
                " result, reason, finished_at FROM kms_history ORDER BY at DESC, id DESC LIMIT %s",
                (limit,),
            )
            rows = await cur.fetchall()
        answer = []
        for row in rows:
            row = _iso(row)
            name, version, digest = row.pop("package_name"), row.pop("package_version"), row.pop("package_digest")
            row["package"] = {"name": name, "version": version, "digest": digest} if digest or name else None
            answer.append(row)
        return answer


def _iso(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in row.items()}


def _action_row(row: dict[str, Any]) -> dict[str, Any]:
    row = _iso(row)
    name, version, digest = row.pop("package_name"), row.pop("package_version"), row.pop("package_digest")
    row["package"] = {"name": name, "version": version, "digest": digest} if digest or name else None
    if isinstance(row.get("result"), str):
        row["result"] = json.loads(row["result"])
    return row


def _age_s(at: Any) -> float:
    """Seconds since an ISO time; 0 when it can't be read (then it is looked up)."""
    try:
        when = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except ValueError:
        return 0
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return (datetime.now(UTC) - when).total_seconds()


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")  # the record orders actions by it


# ── The service ─────────────────────────────────────────────────────────────


class Session(Protocol):
    enabled: bool

    @property
    def client_id(self) -> str: ...

    def token(self) -> str | None: ...

    def claims(self) -> dict[str, Any]: ...


class KmsService:
    def __init__(self, settings: Settings, store: KmsStore, session: Session, kube: KubeReader | None = None) -> None:
        self._s = settings
        self._store = store
        self._session = session
        self._kube = kube or KubeReader(settings)
        self._watch: asyncio.Task[None] | None = None

    @property
    def enabled(self) -> bool:
        return self._s.kms_deploy_enabled

    # Who

    def _claims(self) -> dict[str, Any]:
        """The requesting operator's verified claims."""
        return self._session.claims() if self._session.enabled else {}

    def _roles(self) -> list[Any]:
        """The signed-in operator's realm roles and roles on the platform's client."""
        claims = self._claims()
        realm = claims.get("realm_access")
        access = claims.get("resource_access")
        client = access.get(self._session.client_id) if isinstance(access, dict) else None
        roles: list[Any] = []
        for holder in (realm, client):
            if isinstance(holder, dict) and isinstance(holder.get("roles"), list):
                roles += holder["roles"]
        return roles

    def may_deploy(self) -> bool:
        return self._s.kms_admin_role in self._roles()

    def import_roles(self) -> list[str]:
        return [self._s.kms_import_role, self._s.kms_admin_role]

    def may_import(self) -> bool:
        roles = self._roles()
        return any(role in roles for role in self.import_roles())

    def _who(self) -> str:
        return str(self._claims().get("preferred_username") or "unknown")

    def _require(self, importing: bool = False) -> None:
        if not self.enabled:
            raise conflict("KMS deployment is off in this XANA.")
        # Signed in, but without the role: 403, as a reader's change of the data; 401 means no session.
        status = 403 if self._claims() else None
        if importing and not self.may_import():
            roles = " or ".join(self.import_roles())
            raise Refused("unauthorized", f"Only an operator with the role {roles} can do this.", status)
        if not importing and not self.may_deploy():
            role = self._s.kms_admin_role
            raise Refused("unauthorized", f"Only an operator with the role {role} can deploy packages.", status)

    # State

    async def state(self) -> dict[str, Any]:
        if not self.enabled:
            return {"enabled": False}
        problems: list[str] = []
        targets = []
        for target in DEPLOYED_TARGETS:
            deployed = busy = None
            try:
                deployed = await self._deployed(target)
                busy = await self._busy(target)
            except KubeProblem as exc:
                if str(exc) not in problems:
                    problems.append(str(exc))
            targets.append({"target": target, "deployed": deployed, "busy": busy})
        actions = await self._completed(await self._store.actions(RECORD_LIMIT))
        checks = await self._checks()
        packages = await self._store.packages()
        key, entries = await self._prepared()
        builds = await self._store.builds()
        running = await self._running_fingerprint()
        return {
            "enabled": True,
            "role": self._s.kms_admin_role,
            "may_deploy": self.may_deploy(),
            "may_import": self.may_import(),
            "import_roles": self.import_roles(),
            "targets": targets,
            "build": key,
            "packages": [
                {
                    **p,
                    "verification": self._verification(p["digest"], checks),
                    "preparation": (prep := _preparation(p["digest"], key, entries, builds, checks)),
                    "decision": _decision(p["digest"], prep, entries, running),
                }
                for p in packages
            ],
            "actions": actions,
            "problems": problems,
        }

    async def _completed(self, actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The record, with every action that has ended since: an action is completed when its progress is read, and
        nobody may have read it (the dialog was closed while the Job ran)."""
        for i, action in enumerate(actions):
            if action.get("finished_at") or _age_s(action.get("requested_at")) > JOB_KEPT_S:
                continue
            try:
                found = await self.progress(action["job"])
            except Refused:
                continue
            if found.get("finished_at"):
                actions[i] = {k: v for k, v in found.items() if k not in _LIVE}
        return actions

    async def _get(self, path: str) -> dict[str, Any] | None:
        response = await self._kube.request("GET", path)
        if response.status_code == 404:
            return None
        if response.status_code in (401, 403):
            raise KubeProblem(
                f"The backend's service account may not read {path.rsplit('/', 1)[-1]} in namespace "
                f"{self._kube.namespace}: is it listed in the platform's kmsDeployer.callers?"
            )
        if response.status_code >= 400:
            raise KubeProblem(f"The Kubernetes API answered HTTP {response.status_code} to {path}.")
        body = response.json()
        return body if isinstance(body, dict) else None

    # Verification

    @staticmethod
    def _verification(digest: str, actions: list[dict[str, Any]]) -> dict:
        """A package's verification, from XANA's record (the only verdict): its newest verdict (verified or rejected)
        stays while it is prepared again; without one, `verifying` while a check runs, else the newest check that
        could not run (`failed`), else `unverified`."""
        checks = [
            a
            for a in actions
            if a.get("action") == "verify"
            and (a.get("package") or {}).get("digest") == digest
            and (a.get("finished_at") or _age_s(a.get("requested_at")) <= JOB_KEPT_S)
        ]
        latest = next((a for a in checks if a.get("outcome") in ("succeeded", "rejected")), None)
        if latest is None and any(not a.get("finished_at") for a in checks):
            return _verification_of("verifying")
        latest = latest or next(iter(checks), None)
        if latest is None:
            return _verification_of("unverified")
        result = latest.get("result") or {}
        found = result.get("verification") or {}
        sdk_of = found.get("sdk")
        sdk_id = sdk_of.get("id") if isinstance(sdk_of, dict) else sdk_of
        if latest.get("outcome") == "succeeded":
            return _verification_of("verified", sdk_id)
        if latest.get("outcome") == "rejected":
            return _verification_of("rejected", sdk_id, found.get("problems"), found.get("truncated"))
        return _verification_of("failed", sdk_id, message=result.get("message") or latest.get("outcome"))

    async def _prepared(self) -> tuple[str | None, dict[str, Any]]:
        """The deployer's current build key and its builds; none when they can't be read (nothing is then ready)."""
        try:
            found = await self._get(f"/api/v1/namespaces/{self._kube.namespace}/configmaps/{PREPARED}")
        except KubeProblem:
            return None, {}
        data = (found or {}).get("data") or {}
        return data.get("build") or None, data

    async def _running_fingerprint(self) -> str | bool | None:
        """The running validation's fingerprint; False when none runs (a first deploy); None when it can't be read."""
        try:
            found = await self._get(
                f"/api/v1/namespaces/{self._kube.namespace}/configmaps/{STATE_CONFIGMAP['validation']}"
            )
        except KubeProblem:
            return None
        fingerprint = ((found or {}).get("data") or {}).get("fingerprint") or ""
        return fingerprint if FINGERPRINT.match(fingerprint) else False

    async def _preparation_now(self, digest: str, actions: list[dict[str, Any]]) -> dict[str, Any]:
        key, entries = await self._prepared()
        return _preparation(digest, key, entries, await self._store.builds(), actions)

    async def _verification_now(self, digest: str) -> dict[str, Any]:
        return self._verification(digest, await self._checks())

    async def _checks(self) -> list[dict[str, Any]]:
        """Every check of a listed package, newest first, each ended one completed: a package's verdict and
        preparation come from these, however many other actions the record holds since."""
        return await self._completed(await self._store.checks())

    async def _deployed(self, target: str) -> dict[str, Any] | None:
        found = await self._get(f"/api/v1/namespaces/{self._kube.namespace}/configmaps/{STATE_CONFIGMAP[target]}")
        data = (found or {}).get("data") or {}
        if not data.get("package.digest") and not data.get("package.name"):
            return None
        return {k: data.get(f"package.{k}") for k in ("name", "version", "digest")}

    async def _busy(self, target: str) -> dict[str, Any] | None:
        ns = self._kube.namespace
        found = await self._get(f"/apis/coordination.k8s.io/v1/namespaces/{ns}/leases/{LEASE[target]}")
        spec = (found or {}).get("spec") or {}
        holder = spec.get("holderIdentity")
        renewed = spec.get("renewTime") or spec.get("acquireTime")
        if not holder or not renewed:
            return None
        try:
            at = datetime.fromisoformat(renewed.replace("Z", "+00:00"))
        except ValueError:
            return None
        if (datetime.now(UTC) - at).total_seconds() > int(spec.get("leaseDurationSeconds") or 60):
            return None
        return {"holder": holder, "since": spec.get("acquireTime") or renewed}

    # Upload

    async def upload(self, name: str, data_url: str) -> dict[str, Any]:
        self._require(importing=True)  # whoever may import may upload; deploying needs kms-admin
        data = decode_data_url(data_url)
        package = identify(data)
        stored = await self._store.add_package(package, data, self._who())
        digest = stored["digest"]
        verification = await self._verification_now(digest)
        preparation = await self._preparation_now(digest, await self._checks())
        # Checked and built once: again only without a verdict, or verified but not built for the current key.
        unbuilt = verification["status"] == "verified" and preparation["status"] in ("not_prepared", "failed")
        if verification["status"] in ("unverified", "failed") or (unbuilt and preparation["build"]):
            try:
                await self.start("package", "verify", digest, dry_run=False)
                verification = await self._verification_now(digest)
                preparation = await self._preparation_now(digest, await self._checks())
            except Refused as refused:
                verification = _verification_of("unverified", message=refused.message)
        return {**stored, "file": name, "verification": verification, "preparation": preparation}

    # Removing a package from the list

    async def remove(self, digest: str) -> dict[str, Any]:
        """Removes an uploaded package from the list; the record of it stays. Refused while the validation runs it
        or an action with it has not ended. Nothing else changes: imported entities stay as they are."""
        self._require(importing=True)  # whoever may upload may remove
        found = await self._store.package(digest)
        if found is None:
            raise not_found(f"No uploaded package has the digest {digest}.")
        package = {k: found[k] for k in ("name", "version", "digest")}
        name = f"{package['name']} {package['version']}"
        try:
            deployed = await self._deployed("validation")
        except KubeProblem as exc:
            raise unavailable(f"Whether the validation runs {name} can't be read: {exc}") from None
        if deployed and deployed.get("digest") == digest:
            raise conflict(
                f"The validation runs {name}: undeploy it or deploy another package before removing this one."
            )
        for action in await self._store.actions(RECORD_LIMIT):
            if (action.get("package") or {}).get("digest") != digest or action.get("finished_at"):
                continue
            if action.get("action") == "verify":  # the check then finds no package; nothing is changed by it
                continue
            if _age_s(action.get("requested_at")) <= JOB_KEPT_S:
                raise conflict(f"An action with {name} has not ended yet: remove it afterwards.")
        await self._store.remove_package(digest)
        who = self._who()
        at = now()
        record = {
            "job": f"xana-package-remove-{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(2)}",
            "target": "package",
            "action": "remove",
            "dry_run": False,
            "package": package,
            "requested_by": who,
            "requested_at": at,
            "outcome": None,
            "exit_code": None,
            "result": None,
            "finished_at": None,
        }
        await self._store.add_action(record)
        await self._store.finish_action(record["job"], "succeeded", 0, {"message": "removed from XANA's list"})
        log.info("kms_package_removed %s", json.dumps({"package": package, "requestedBy": who, "at": at}))
        return {"removed": package}

    # Actions

    async def _require_verified(self, package: dict[str, Any]) -> None:
        """Deploy and import only a package that is not rejected nor still being checked; an unverified one (no
        verdict yet, or whose check could not run) goes ahead, as its Job checks it once itself."""
        found = await self._verification_now(package["digest"])
        name = f"{package['name']} {package['version']}"
        if found["status"] == "verifying":
            raise conflict(f"{name} is still being verified: try again once it is verified.")
        if found["status"] == "rejected":
            problems = found["problems"]
            first = f": {problems[0].get('message')}" if problems and isinstance(problems[0], dict) else ""
            count = (
                f"{len(problems)} problem{'' if len(problems) == 1 else 's'}{' or more' if found['truncated'] else ''}"
            )
            raise conflict(f"{name} was rejected by its verification ({count}){first}")

    async def start(
        self, target: str, action: str, digest: str | None, dry_run: bool, *, by: str | None = None
    ) -> dict[str, Any]:
        """Starts the deployer's Job. `by` names XANA itself (preparing again), which needs no operator's role. A
        deploy, undeploy or import goes into the history whatever comes of it: refused, failed to start, or running
        until its Job ends."""
        if action not in HISTORY_ACTIONS:
            return await self._start(target, action, digest, dry_run, by=by)
        try:
            answer = await self._start(target, action, digest, dry_run, by=by)
        except Refused as refused:
            result = "failed" if refused.kind == "unavailable" else "refused"
            await self._note(target, action, digest, dry_run, by, result=result, reason=refused.message)
            raise
        except Exception as error:
            await self._note(target, action, digest, dry_run, by, result="failed", reason=type(error).__name__)
            raise
        await self._note(
            target, action, digest, dry_run, by, result="running", job=answer["job"], package=answer["package"]
        )
        return answer

    # The history

    def _operator(self, by: str | None) -> str:
        """Who asked: the operator's username; `xana` when no operator did (sign-in off, or XANA itself)."""
        return by or str(self._claims().get("preferred_username") or "xana")

    async def _package_of(self, action: str, digest: str | None) -> dict[str, Any] | None:
        """The package an action names, as far as it can be known: an undeploy's is the one the validation holds."""
        try:
            if action == "undeploy":
                return await self._deployed("validation") if self.enabled else None
            found = await self._store.package(digest) if digest else None
        except Exception:  # noqa: BLE001 - the history names what it can
            found = None
        if found:
            return {k: found.get(k) for k in ("name", "version", "digest")}
        return {"name": None, "version": None, "digest": digest} if digest else None

    async def _note(
        self,
        target: str,
        action: str,
        digest: str | None,
        dry_run: bool,
        by: str | None,
        *,
        result: str,
        reason: str | None = None,
        job: str | None = None,
        package: dict[str, Any] | None = None,
    ) -> None:
        """Writes the history's log line and its row, pruned to the settings' limits; the action never fails with the
        row."""
        entry = {
            "operator": self._operator(by),
            "action": action,
            "target": target,
            "dry_run": bool(dry_run),
            "package": package if package is not None else await self._package_of(action, digest),
            "job": job,
            "result": result,
            "reason": _short(reason),
        }
        log.info("kms_history %s", json.dumps(entry))
        try:
            await self._store.add_history(
                entry, max_entries=self._s.kms_history_max_entries, max_age_days=self._s.kms_history_max_age_days
            )
        except Exception as error:  # noqa: BLE001 - the log line above is the record then
            log.warning("A KMS action could not be added to the history: %s", type(error).__name__)

    async def _finish_history(self, job: str, outcome: str, result: Any) -> None:
        ok = outcome == "succeeded"
        message = (result or {}).get("message") if isinstance(result, dict) else None
        reason = None if ok else f"{outcome}: {message}" if message else outcome
        log.info("kms_history_finished %s", json.dumps({"job": job, "result": "ok" if ok else "failed"}))
        try:
            await self._store.finish_history(job, "ok" if ok else "failed", _short(reason))
        except Exception as error:  # noqa: BLE001 - the log line above is the record then
            log.warning("A KMS action's result could not be added to the history: %s", type(error).__name__)

    async def history(self, limit: int = HISTORY_LIMIT) -> dict[str, Any]:
        """The history of KMS actions, newest first, at most `limit` (1 to HISTORY_MAX) entries."""
        if not 1 <= limit <= HISTORY_MAX:
            raise invalid(f"limit must be from 1 to {HISTORY_MAX}.")
        if not self.enabled:
            return {"enabled": False, "actions": [], "detail": "KMS deployment is off in this XANA."}
        return {"enabled": True, "actions": await self._store.history(limit), "detail": None}

    async def _start(
        self, target: str, action: str, digest: str | None, dry_run: bool, *, by: str | None = None
    ) -> dict[str, Any]:
        if (target, action) not in ALLOWED:
            raise invalid(f"The {target} can't be asked to {action}.")
        if by is None:
            self._require(importing=action in ("import", "verify"))
        package = None
        if action in WITH_PACKAGE:
            if not digest:
                raise invalid("The action names no package digest.")
            package = await self._store.package(digest)
            if package is None:
                raise not_found(f"No uploaded package has the digest {digest}.")
            package = {k: package[k] for k in ("name", "version", "digest")}
            if action != "verify":
                await self._require_verified(package)
        if action == "verify":
            dry_run = False  # the deployer refuses a dry verify: the verdict is what it is for
        who = by or self._who()
        build = (await self._prepared())[0] if action in WITH_BUILD else None
        job = _job_name(target, action)
        body = await self._template()
        body["metadata"]["name"] = job
        container = body["spec"]["template"]["spec"]["containers"][0]
        env = [e for e in container.get("env", []) if e.get("name") not in _OURS]
        env += [
            {"name": "TARGET", "value": target},
            {"name": "ACTION", "value": action},
            {"name": "DRY_RUN", "value": "true" if dry_run else "false"},
            {"name": "REQUESTED_BY", "value": who},
        ]
        if package:
            env += [
                {"name": "PACKAGE_SOURCE", "value": "url"},
                {
                    "name": "PACKAGE_URL",
                    "value": f"{self._s.kms_package_base_url.rstrip('/')}/internal/kms/packages/{package['digest']}",
                },
                {"name": "PACKAGE_DIGEST", "value": package["digest"]},
            ]
            if action in WITH_BUILD:
                env.append({"name": "PREPARED_URL", "value": self._build_url(package["digest"])})
        container["env"] = env
        try:
            response = await self._kube.request(
                "POST", f"/apis/batch/v1/namespaces/{self._kube.namespace}/jobs", json=body
            )
        except KubeProblem as exc:
            raise unavailable(str(exc)) from None
        if response.status_code in (401, 403):
            raise unavailable(
                f"The platform refused to start the deployer's Job (HTTP {response.status_code}): XANA's backend must "
                "be listed in the platform's kmsDeployer.callers."
            )
        if response.status_code >= 400:
            raise unavailable(f"The platform refused to start the deployer's Job (HTTP {response.status_code}).")
        record = {
            "job": job,
            "target": target,
            "action": action,
            "dry_run": dry_run,
            "package": package,
            "requested_by": who,
            "requested_at": now(),
            "outcome": None,
            "exit_code": None,
            "result": None,
            "finished_at": None,
            "build": build,
        }
        await self._store.add_action(record)
        return {
            **record,
            "state": "pending",
            "phase": "pending",
            "steps": [],
            "log": [],
            "deployed": None,
            "progress": None,
            "resync": None,
        }

    def _build_url(self, digest: str) -> str:
        return f"{self._s.kms_package_base_url.rstrip('/')}/internal/kms/packages/{digest}/prepared"

    # Preparing again when the deployer's build key changes

    async def prepare_next(self) -> dict[str, Any] | None:
        """Starts the preparation of the newest package not built for the deployer's current key, unless any action
        runs or a target's Lease is held; one at a time. A package whose preparation failed for the current key, or
        that its verification rejected, is left alone."""
        if not self.enabled:
            return None
        key, entries = await self._prepared()
        if not key:
            return None
        actions = await self._completed(await self._store.actions(RECORD_LIMIT))
        if any(not a.get("finished_at") and _age_s(a.get("requested_at")) <= JOB_KEPT_S for a in actions):
            return None
        for target in LEASE:
            if await self._busy(target):
                return None
        builds = await self._store.builds()
        checks = await self._checks()
        for p in await self._store.packages():
            if self._verification(p["digest"], checks)["status"] == "rejected":
                continue
            if _preparation(p["digest"], key, entries, builds, checks)["status"] == "not_prepared":
                log.info("kms_prepare_again %s", json.dumps({"package": p["digest"], "build": key}))
                return await self.start("package", "verify", p["digest"], dry_run=False, by="xana")
        return None

    def watch_builds(self, interval_s: float | None = None) -> None:
        if self._watch is None:
            self._watch = asyncio.create_task(self._watch_builds(interval_s or self._s.kms_prepare_interval_s))

    async def stop_watching(self) -> None:
        if self._watch is not None:
            self._watch.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._watch
            self._watch = None

    async def _watch_builds(self, interval_s: float) -> None:
        while True:
            # Not at once: at startup the memory database may not be migrated yet.
            await asyncio.sleep(interval_s)
            try:
                await self.prepare_next()
            except Exception as exc:  # noqa: BLE001 - one failed round must not end the watch
                log.warning("kms_prepare_round_failed %s", exc)

    async def _template(self) -> dict[str, Any]:
        name = self._s.kms_job_template
        try:
            found = await self._get(f"/api/v1/namespaces/{self._kube.namespace}/configmaps/{name}")
        except KubeProblem as exc:
            raise unavailable(str(exc)) from None
        text = ((found or {}).get("data") or {}).get("job.json")
        if not text:
            raise unavailable(
                f"The platform has no deployer Job template (ConfigMap {name}): is kms-deployer installed?"
            )
        try:
            body = json.loads(text)
            body["spec"]["template"]["spec"]["containers"][0]
        except (ValueError, KeyError, IndexError, TypeError):
            raise unavailable(f"The deployer Job template in ConfigMap {name} is not a Job.") from None
        return copy.deepcopy(body)

    async def progress(self, job: str) -> dict[str, Any]:
        """The action as `_progress` reads it, with its phase: a deploy that logged itself deployed is
        `catching_up` until its Job ends."""
        answer = await self._progress(job)
        answer["deployed"], answer["progress"], answer["resync"] = progress_of("\n".join(answer.get("log") or []))
        caught_up = answer["state"] == "finished"
        answer["phase"] = "finished" if caught_up else "catching_up" if answer["deployed"] else answer["state"]
        return answer

    async def _progress(self, job: str) -> dict[str, Any]:
        if not self.enabled:
            raise conflict("KMS deployment is off in this XANA.")
        record = await self._store.action(job) if JOB.match(job) else None
        if record is None:
            raise not_found(f"XANA started no action {job}.")
        answer = {**record, "state": "finished" if record.get("finished_at") else "pending", "steps": [], "log": []}
        try:
            pods = await self._kube.items("pods", f"job-name={job}")
        except KubeProblem as exc:
            return {**answer, "problem": str(exc)}
        if not pods:
            return answer
        pod = pods[0]
        log = await self._log(pod["metadata"]["name"])
        answer.update(steps=parse_steps(log), log=[line for line in log.splitlines() if line.strip()][-200:])
        terminated = None
        for status in (pod.get("status") or {}).get("containerStatuses") or []:
            terminated = (status.get("state") or {}).get("terminated") or terminated
        if terminated is None:
            if not record.get("finished_at"):
                answer["state"] = "running" if (pod.get("status") or {}).get("phase") == "Running" else "pending"
            return answer
        if not record.get("finished_at"):
            code = terminated.get("exitCode")
            result = result_of(terminated.get("message"), log)
            outcome = OUTCOMES.get(code, "failed") if isinstance(code, int) else "failed"
            await self._store.finish_action(job, outcome, code, result)
            if record.get("action") in HISTORY_ACTIONS:
                await self._finish_history(job, outcome, result)
            answer.update(outcome=outcome, exit_code=code, result=result, finished_at=now())
        answer["state"] = "finished"
        return answer

    async def _log(self, pod: str) -> str:
        try:
            response = await self._kube.request("GET", f"/api/v1/namespaces/{self._kube.namespace}/pods/{pod}/log")
        except KubeProblem:
            return ""
        return response.text if response.status_code == 200 else ""

    # Package server

    async def serve(self, digest: str, authorization: str | None) -> bytes:
        await self._deployer_only(authorization, "fetch packages")
        content = await self._store.content(digest) if DIGEST.match(digest) else None
        if content is None:
            raise not_found("No such package.")
        return content

    async def put_build(
        self, digest: str, authorization: str | None, key: str | None, body: AsyncIterator[bytes]
    ) -> None:
        """Keeps the deployer's build of a package, replacing an earlier one. The body is read only once the token is
        the deployer's, and never beyond the limit."""
        await self._deployer_only(authorization, "store builds")
        if not key or not BUILD_KEY.match(key):
            raise invalid("The build names no valid build key (X-KMS-Build-Key).")
        received = bytearray()
        async for chunk in body:
            received += chunk
            if len(received) > MAX_BUILD_BYTES:
                raise Refused("invalid", f"A build may have at most {MAX_BUILD_BYTES} bytes.", status=413)
        content = bytes(received)
        if not content:
            raise invalid("The build is empty.")
        if not DIGEST.match(digest) or not await self._store.put_build(digest, content, key):
            raise not_found("No such package.")
        log.info("kms_build_stored %s", json.dumps({"package": digest, "build": key, "size": len(content)}))

    async def get_build(self, digest: str, authorization: str | None) -> tuple[bytes, str]:
        await self._deployer_only(authorization, "fetch builds")
        found = await self._store.build(digest) if DIGEST.match(digest) else None
        if found is None:
            raise not_found("No build of this package.")
        return found

    async def _deployer_only(self, authorization: str | None, what: str) -> None:
        if not self.enabled:
            raise not_found("No such package.")
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise unauthorized("A bearer token is required.")
        review = {
            "apiVersion": "authentication.k8s.io/v1",
            "kind": "TokenReview",
            "spec": {"token": token.strip(), "audiences": [AUDIENCE]},
        }
        try:
            response = await self._kube.request("POST", "/apis/authentication.k8s.io/v1/tokenreviews", json=review)
        except KubeProblem as exc:
            raise unavailable(str(exc)) from None
        if response.status_code >= 400:
            raise unavailable(f"The token can't be checked (TokenReview: HTTP {response.status_code}).")
        status = response.json().get("status") or {}
        if not status.get("authenticated"):
            raise unauthorized("The token is not valid.")
        expected = f"system:serviceaccount:{self._kube.namespace}:{self._s.kms_deployer_service_account}"
        if (status.get("user") or {}).get("username") != expected or AUDIENCE not in (status.get("audiences") or []):
            raise Refused("unauthorized", f"Only the KMS deployer may {what}.", status=403)


_OURS = {
    "TARGET",
    "ACTION",
    "DRY_RUN",
    "REQUESTED_BY",
    "PACKAGE_SOURCE",
    "PACKAGE_URL",
    "PACKAGE_DIGEST",
    "PREPARED_URL",
}
# What a progress read adds to an action: not part of the record.
_LIVE = ("state", "steps", "log", "problem", "phase", "deployed", "progress", "resync")


def _decision(digest: str, preparation: dict[str, Any], entries: dict[str, Any], running: str | bool | None) -> Any:
    """What a deploy of a ready package does, before any Job: `unchanged` (its fingerprint runs; the deploy still
    replaces a validation that doesn't run all its tasks), `replace`, or `first`; None when not ready or unknown."""
    if preparation["status"] != "ready" or running is None:
        return None
    if running is False:
        return "first"
    entry = json.loads(entries[digest.removeprefix("sha256:")])
    return "unchanged" if entry["fingerprint"] == running else "replace"


def _preparation(
    digest: str, key: str | None, entries: dict[str, Any], builds: dict[str, str], actions: list[dict[str, Any]]
) -> dict[str, Any]:
    """Whether a package is built for the deployer's current key: `preparing` while its verify Job runs, `ready`
    when the deployer's entry and XANA's stored build both have the key, `failed` when the latest preparation for
    this key did not build it, else `not_prepared` (a deploy then builds itself)."""
    latest = next(
        (a for a in actions if a.get("action") == "verify" and (a.get("package") or {}).get("digest") == digest),
        None,
    )
    if latest and not latest.get("finished_at") and _age_s(latest.get("requested_at")) <= JOB_KEPT_S:
        return {"status": "preparing", "build": key, "message": None}
    try:
        entry = json.loads(entries.get(digest.removeprefix("sha256:")) or "null")
    except ValueError:
        entry = None
    usable = isinstance(entry, dict) and FINGERPRINT.match(str(entry.get("fingerprint") or ""))
    if key and builds.get(digest) == key and usable and entry.get("build") == key:
        return {"status": "ready", "build": key, "message": None}
    if key and latest and latest.get("finished_at") and latest.get("build") == key:
        result = latest.get("result") or {}
        message = result.get("prepareMessage") or (
            result.get("message") if latest.get("outcome") != "succeeded" else None
        )
        return {"status": "failed", "build": key, "message": message or "the deployer stored no build"}
    return {"status": "not_prepared", "build": key, "message": None}


def _verification_of(
    status: str, sdk: str | None = None, problems: Any = None, truncated: Any = False, message: str | None = None
) -> dict[str, Any]:
    return {
        "status": status,
        "sdk": sdk,
        "problems": [p for p in problems if isinstance(p, dict)] if isinstance(problems, list) else [],
        "truncated": bool(truncated),
        "message": message,
    }


def _short(text: str | None) -> str | None:
    """A reason for the history, on one line and at most REASON_MAX characters."""
    if not text:
        return None
    line = " ".join(str(text).split())
    return line if len(line) <= REASON_MAX else line[: REASON_MAX - 1] + "…"


def _job_name(target: str, action: str) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
    return f"kms-xana-{target}-{action}-{stamp}-{secrets.token_hex(2)}"
