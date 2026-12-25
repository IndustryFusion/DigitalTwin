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
"""The lifecycle of a realm user, as a tenant superuser manages it (design 5 and 6).

Who may ask is checked by the routes (`app.api.users`) before anything here runs. Here: the target may be managed
(not a service account, not a tenant superuser, not a holder of a `realm-management` role, not the caller), the role
sets, and Keycloak's admin calls. Each change fills an `Act` as it goes, so the record says whom it concerned and what
was done, every role granted and removed, also when it fails half way.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import string
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.config import Settings
from app.errors import Refused, conflict, invalid, not_found
from app.users.keycloak_admin import NO_USER, AdminConnection, KeycloakAdmin
from app.users.record import UserAdminLog
from app.users.roles import (
    Resolved,
    RoleRef,
    assignable,
    held_roles,
    held_sets,
    parse_role_sets,
    plan,
    resolve,
    role_sets,
    set_states,
)

log = logging.getLogger(__name__)

PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
MAX_SEARCH = 200
PASSWORD_LENGTH = 20
PASSWORD_ALPHABET = string.ascii_letters + string.digits
UPDATE_PASSWORD = "UPDATE_PASSWORD"  # noqa: S105 - the name of a required action
INSTALLER = "Tenant superusers are managed by the installer."
REALM_ADMIN = "This user administers the realm and is managed by the installer."
SESSIONS_LEFT = (
    "The user's sessions could not be ended at the identity provider: other applications may go on until their"
    " tokens run out."
)
GROUPS_UNKNOWN = "Whether a group still gives this user any role could not be checked."
NO_SUBJECT = (
    "The sign-in token doesn't name the operator (no sub), so user management can't tell them from the users they "
    "would change."
)
# The client whose roles administer the realm: their holders are the installer's, never XANA's to change.
REALM_MANAGEMENT = "realm-management"
NO_CLIENT = "User management is not configured: the user management client is not set up."
SIGN_IN_OFF = "User management is not configured: sign-in is off."
# Users listed at once, each with two admin calls.
LIST_CONCURRENCY = 8
# The realm's users are read this many at a time to leave out service accounts, at most SCAN_PAGES pages.
SCAN_PAGE = 100
SCAN_PAGES = 100
_FIELDS = (("username", "username"), ("firstName", "first name"), ("lastName", "last name"), ("email", "e-mail"))
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_MAX_FIELD = 255


def temporary_password() -> str:
    """20 characters from a cryptographically secure source, over letters and digits, with each kind in it."""
    while True:
        password = "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(PASSWORD_LENGTH))
        if (
            any(c.islower() for c in password)
            and any(c.isupper() for c in password)
            and any(c.isdigit() for c in password)
        ):
            return password


@dataclass
class Act:
    """One change, as the record will tell it."""

    action: str
    target_id: str | None = None
    target_username: str | None = None
    sets_before: list[str] | None = None
    sets_after: list[str] | None = None
    # Something was changed at the identity provider: a failure after it is `failed`, not `refused`.
    changed: bool = False
    # Every role mapped and unmapped, as it reads (`Factory-Admin on scorpio`), as each call succeeded.
    granted: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    # What the superuser must know though the change stands; in the answer, and in the record as its message.
    notices: list[str] = field(default_factory=list)

    @property
    def notice(self) -> str | None:
        return " ".join(self.notices) or None


@dataclass
class _Target:
    user: dict[str, Any]
    mapped: dict[str, Any]
    held: set[RoleRef]  # by the user's own mappings
    inherited: frozenset[RoleRef]  # only through a group or a role that contains them


@dataclass
class _Effective:
    """What a user holds in effect, groups included."""

    superuser: bool
    administers: bool
    inherited: frozenset[RoleRef]


class UserManagement:
    def __init__(
        self,
        settings: Settings,
        admin: KeycloakAdmin,
        record: UserAdminLog,
        sign_in: bool,
        end_sessions: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        """`end_sessions` ends the XANA sessions of the user with this id."""
        self._s = settings
        self._end_sessions_here = end_sessions
        self.admin = admin
        self.record = record
        self._sign_in = sign_in
        self.sets = role_sets(settings)

    @property
    def off_reason(self) -> str | None:
        """Why user management is off, or None when it is on."""
        if not self._sign_in:
            return SIGN_IN_OFF
        if not self.admin.configured:
            return NO_CLIENT
        return None

    @property
    def tenant_admin_role(self) -> str:
        return self._s.tenant_admin_role

    # Reading ------------------------------------------------------------------------------------------------------

    async def _effective(self, kc: AdminConnection, user_id: str, held: set[RoleRef]) -> _Effective:
        realm = await kc.effective_realm_roles(user_id)
        clients = await kc.effective_client_roles(user_id)
        roles = {RoleRef(name) for name in realm} | {RoleRef(name, client) for client, name in clients or ()}
        administers = any(r.client == REALM_MANAGEMENT for r in held | roles)
        return _Effective(
            superuser=self.tenant_admin_role in realm,
            # Too many roles to read: this decides who must not be changed, so it counts as yes.
            administers=administers or clients is None,
            inherited=frozenset((roles - held) & assignable(self.sets)),
        )

    def _view(
        self,
        user: dict[str, Any],
        held: set[RoleRef],
        inherited: frozenset[RoleRef] = frozenset(),
        superuser: bool = False,
        realm_admin: bool = False,
    ) -> dict[str, Any]:
        required = user.get("requiredActions")
        return {
            "id": user.get("id"),
            "username": user.get("username"),
            "firstName": user.get("firstName"),
            "lastName": user.get("lastName"),
            "email": user.get("email"),
            "enabled": bool(user.get("enabled")),
            "passwordChangePending": isinstance(required, list) and UPDATE_PASSWORD in required,
            "tenantAdmin": superuser,
            # XANA changes neither a tenant superuser nor a holder of a realm-management role (design 6).
            "readOnly": superuser or realm_admin,
            "roleSets": set_states(self.sets, held, inherited),
        }

    async def _people(self, kc: AdminConnection, search: str | None) -> tuple[list[dict[str, Any]], bool]:
        """Every matching user but the service accounts, in Keycloak's order, and whether the scan stopped early.
        Keycloak's own count and paging include service accounts, so both are taken from this list instead."""
        people: list[dict[str, Any]] = []
        for page in range(SCAN_PAGES):
            batch = await kc.users(page * SCAN_PAGE, SCAN_PAGE, search)
            people += [u for u in batch if not u.get("serviceAccountClientId") and isinstance(u.get("id"), str)]
            if len(batch) < SCAN_PAGE:
                return people, False
        log.warning("User management lists at most %d users of the realm.", SCAN_PAGE * SCAN_PAGES)
        return people, True

    async def list(self, first: int, most: int, search: str | None) -> dict[str, Any]:
        async with self.admin.connect() as kc:
            people, cut = await self._people(kc, search)
            page = people[first : first + most]
            limit = asyncio.Semaphore(LIST_CONCURRENCY)

            async def one(user: dict[str, Any]) -> dict[str, Any]:
                async with limit:
                    held = held_roles(await kc.mappings(user["id"]))
                    effective = await self._effective(kc, user["id"], held)
                return self._view(user, held, effective.inherited, effective.superuser, effective.administers)

            users = await asyncio.gather(*(one(u) for u in page))
        return {
            "configured": True,
            "reason": None,
            "roleSets": [s.as_dict() for s in self.sets],
            "users": list(users),
            "first": first,
            "max": most,
            "total": len(people),
            "more": first + most < len(people) or cut,
        }

    def not_configured(self) -> dict[str, Any]:
        return {
            "configured": False,
            "reason": self.off_reason,
            "roleSets": [s.as_dict() for s in self.sets],
            "users": [],
            "first": 0,
            "max": PAGE_SIZE,
            "total": 0,
            "more": False,
        }

    # The target ---------------------------------------------------------------------------------------------------

    async def _target(self, kc: AdminConnection, act: Act, user_id: str, caller_id: str | None) -> _Target:
        """The user a change is for, once it may be changed: not a service account (not found), not a tenant
        superuser, not the caller by their token's `sub`, and not a holder of a `realm-management` role, each of these
        also through a group (conflict)."""
        user = await kc.user(user_id)
        if user.get("serviceAccountClientId"):
            raise not_found(NO_USER)
        act.target_username = user.get("username") if isinstance(user.get("username"), str) else None
        mapped = await kc.mappings(user_id)
        held = held_roles(mapped)
        effective = await self._effective(kc, user_id, held)
        if user_id == caller_id or effective.superuser:
            raise conflict(INSTALLER)
        if effective.administers:
            raise conflict(REALM_ADMIN)
        act.sets_before = held_sets(self.sets, held)
        return _Target(user, mapped, held, effective.inherited)

    async def _end_sessions(self, kc: AdminConnection, act: Act, user_id: str) -> None:
        """Ends the user's sessions: those of XANA at once, streams included, and the identity provider's, so that no
        other application goes on either. The change before it stands when the provider doesn't do it."""
        if self._end_sessions_here is not None:
            await self._end_sessions_here(user_id)
        try:
            await kc.logout(user_id)
        except Refused as refused:
            log.warning("A user's sessions could not be ended at the identity provider: %s", refused.message)
            act.notices.append(SESSIONS_LEFT)

    # Changing -----------------------------------------------------------------------------------------------------

    def _new_user(self, body: Any) -> dict[str, str]:
        if not isinstance(body, dict):
            raise invalid("A new user needs a username, first name, last name and e-mail.")
        values = {}
        for key, label in _FIELDS:
            value = body.get(key)
            value = value.strip() if isinstance(value, str) else ""
            if not value:
                raise invalid(f"The {label} is required.", details={"field": key})
            if len(value) > _MAX_FIELD:
                raise invalid(f"The {label} is too long.", details={"field": key})
            values[key] = value
        if any(c.isspace() for c in values["username"]):
            raise invalid("The username must not contain spaces.", details={"field": "username"})
        if not _EMAIL.fullmatch(values["email"]):
            raise invalid("The e-mail is not valid.", details={"field": "email"})
        return values

    async def create(self, act: Act, body: Any) -> dict[str, Any]:
        chosen = parse_role_sets(body.get("roleSets", []) if isinstance(body, dict) else None, self.sets)
        values = self._new_user(body)
        act.target_username = values["username"].lower()
        act.sets_before, act.sets_after = [], [s.id for s in chosen]
        async with self.admin.connect() as kc:
            user_id = await kc.create({**values, "enabled": True, "requiredActions": [UPDATE_PASSWORD]})
            act.target_id, act.changed = user_id, True
            password = temporary_password()
            step = "its temporary password could not be set"
            try:
                await kc.reset_password(user_id, password)
                # The roles are looked up for the new user, among those it may be given: a role missing in the realm
                # deletes the user again, as any later failure does.
                held: set[RoleRef] = set()
                for role_set in chosen:
                    step = f"it could not be given {role_set.name}"
                    wanted = [r for r in role_set.roles if r not in held]
                    await self._add(kc, act, user_id, await resolve(kc, user_id, wanted, held))
                    held |= set(role_set.roles)
            except Refused as refused:
                kept = not await _delete_quietly(kc, user_id)
                after = "It could not be deleted again: delete it in Keycloak." if kept else "It was deleted again."
                raise Refused(refused.kind, f"The user was created, but {step}: {refused.message} {after}") from None
            except BaseException:
                await _delete_quietly(kc, user_id)
                raise
        user = {**values, "id": user_id, "username": act.target_username, "enabled": True}
        user["requiredActions"] = [UPDATE_PASSWORD]
        held = {r for s in chosen for r in s.roles}
        return {
            "user": self._view(user, held),
            "temporaryPassword": password,
        }

    async def set_roles(self, act: Act, user_id: str, body: Any, caller_id: str | None) -> dict[str, Any]:
        chosen = parse_role_sets(body.get("roleSets") if isinstance(body, dict) else None, self.sets)
        async with self.admin.connect() as kc:
            target = await self._target(kc, act, user_id, caller_id)
            add, remove = plan(self.sets, chosen, target.held)
            resolved = await resolve(kc, user_id, add, target.held)
            held = set(target.held)
            try:
                if resolved:
                    await self._add(kc, act, user_id, resolved)
                    held |= set(add)
                if remove:
                    await self._remove(kc, act, user_id, remove, target.mapped)
                    held -= set(remove)
            except Refused as refused:
                act.sets_after = held_sets(self.sets, held)
                done = " Some roles were changed before this." if act.changed else ""
                raise Refused(refused.kind, f"{refused.message}{done}", details=refused.details) from None
            act.sets_after = held_sets(self.sets, held)
            inherited = target.inherited
            try:
                # Read again: a role held both directly and through a group shows as the group's only now.
                inherited = (await self._effective(kc, user_id, held)).inherited
            except Refused:
                act.notices.append(GROUPS_UNKNOWN)
        unwanted = [r.label for r in sorted(inherited, key=lambda r: r.label) if not any(r in s.roles for s in chosen)]
        if unwanted:
            act.notices.append(
                f"A group or another role still gives this user {', '.join(unwanted)}: that is changed in Keycloak."
            )
        return {"user": self._view(target.user, held, inherited), "notice": act.notice}

    async def set_enabled(self, act: Act, user_id: str, enabled: bool, caller_id: str | None) -> dict[str, Any]:
        async with self.admin.connect() as kc:
            target = await self._target(kc, act, user_id, caller_id)
            act.sets_after = act.sets_before
            user = {**target.user, "enabled": enabled}
            await kc.update(user_id, user)
            act.changed = True
            if not enabled:
                await self._end_sessions(kc, act, user_id)
        return {"user": self._view(user, target.held, target.inherited), "notice": act.notice}

    async def reset_password(self, act: Act, user_id: str, caller_id: str | None) -> dict[str, Any]:
        async with self.admin.connect() as kc:
            target = await self._target(kc, act, user_id, caller_id)
            act.sets_after = act.sets_before
            required = [a for a in target.user.get("requiredActions") or [] if isinstance(a, str)]
            user = {
                **target.user,
                "requiredActions": [*required, UPDATE_PASSWORD] if UPDATE_PASSWORD not in required else required,
            }
            password = temporary_password()
            await kc.update(user_id, user)
            act.changed = True
            await kc.reset_password(user_id, password)
            await self._end_sessions(kc, act, user_id)
        return {
            "user": self._view(user, target.held, target.inherited),
            "temporaryPassword": password,
            "notice": act.notice,
        }

    async def delete(self, act: Act, user_id: str, body: Any, caller_id: str | None) -> None:
        async with self.admin.connect() as kc:
            target = await self._target(kc, act, user_id, caller_id)
            confirm = body.get("confirm") if isinstance(body, dict) else None
            if not isinstance(confirm, str) or confirm != target.user.get("username"):
                raise invalid("Type the user's username to confirm the deletion.", details={"field": "confirm"})
            await kc.delete(user_id)
            act.changed = True
            if self._end_sessions_here is not None:
                await self._end_sessions_here(user_id)  # the provider ended its own with the user

    def _allowed(self, roles: list[RoleRef]) -> None:
        """The last check before a mapping is sent: only the three sets' roles, whatever Keycloak would allow."""
        outside = [r for r in roles if r not in assignable(self.sets)]
        if outside:
            raise invalid(f"XANA assigns only its role sets' roles, not {outside[0].label}.")

    async def _add(self, kc: AdminConnection, act: Act, user_id: str, resolved: list[Resolved]) -> None:
        """Maps these roles, the realm's at once and each client's at once; records each grant as it succeeds."""
        self._allowed([role for role, _, _ in resolved])
        groups: dict[str | None, list[Resolved]] = {}
        for entry in resolved:
            groups.setdefault(entry[1], []).append(entry)
        for client_uuid, entries in groups.items():
            reps = [rep for _, _, rep in entries]
            if client_uuid is None:
                await kc.add_realm_roles(user_id, reps)
            else:
                await kc.add_client_roles(user_id, client_uuid, reps)
            act.changed = True
            act.granted.extend(role.label for role, _, _ in entries)

    async def _remove(
        self, kc: AdminConnection, act: Act, user_id: str, roles: list[RoleRef], mapped: dict[str, Any]
    ) -> None:
        """Removes these roles, as the user's own mappings name them (with their ids); records each removal."""
        self._allowed(roles)
        realm = [r for r in mapped["realm"] if RoleRef(r["name"]) in roles]
        if realm:
            await kc.remove_realm_roles(user_id, realm)
            act.changed = True
            act.removed.extend(RoleRef(r["name"]).label for r in realm)
        for client_id, client in mapped["clients"].items():
            reps = [r for r in client["roles"] if RoleRef(r["name"], client_id) in roles]
            if reps:
                await kc.remove_client_roles(user_id, client["id"], reps)
                act.changed = True
                act.removed.extend(RoleRef(r["name"], client_id).label for r in reps)


async def _delete_quietly(kc: AdminConnection, user_id: str) -> bool:
    """Deletes a half-made user again. Whether it is gone; when not, the answer and the record say so."""
    try:
        await kc.delete(user_id)
    except Exception:  # noqa: BLE001 - the creation's failure is what the request answers
        return False
    return True
