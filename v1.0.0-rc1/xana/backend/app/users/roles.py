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
"""The three role sets a tenant superuser assigns, and nothing else (design 4).

The sets are fixed here; only the client IDs and the KMS role's name come from the settings. A set is held when the
user holds all its roles as direct mappings, partial when some. A change adds the missing roles of the chosen sets
and removes the roles of the others, and leaves every other role alone. A role to add is found among the roles the
identity provider lists as still assignable to the user, as the admin client may read nothing else (design 4).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.config import Settings
from app.errors import conflict, invalid
from app.users.keycloak_admin import AdminConnection

FACTORY_ADMIN = "factory-admin"
FACTORY_READER = "factory-reader"
KMS_DEPLOYER = "kms-deployer"
_SHOWN_NAME = 60


@dataclass(frozen=True)
class RoleRef:
    """A realm role (`client` None) or a role of a client, by client ID."""

    name: str
    client: str | None = None

    @property
    def label(self) -> str:
        return f"realm role {self.name}" if self.client is None else f"{self.name} on {self.client}"

    def as_dict(self) -> dict[str, Any]:
        return {"client": self.client, "role": self.name, "label": self.label}


@dataclass(frozen=True)
class RoleSet:
    id: str
    name: str
    roles: tuple[RoleRef, ...]

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "roles": [r.as_dict() for r in self.roles]}


def assignable(sets: list[RoleSet]) -> frozenset[RoleRef]:
    """Every role XANA may map: the roles of the three sets, and nothing else."""
    return frozenset(r for s in sets for r in s.roles)


def role_sets(settings: Settings) -> list[RoleSet]:
    broker, knowledge = settings.keycloak_client_id, settings.keycloak_fuseki_client_id
    return [
        RoleSet(
            FACTORY_ADMIN, "Factory-Admin", (RoleRef("Factory-Admin", broker), RoleRef("Factory-Admin", knowledge))
        ),
        RoleSet(
            FACTORY_READER, "Factory-Reader", (RoleRef("Factory-Reader", broker), RoleRef("Factory-Reader", knowledge))
        ),
        RoleSet(KMS_DEPLOYER, "KMS deployer", (RoleRef(settings.kms_admin_role),)),
    ]


def parse_role_sets(asked: Any, sets: list[RoleSet]) -> list[RoleSet]:
    """The role sets a request names, by id, in the sets' order. Anything else is refused as `invalid`."""
    known = ", ".join(s.id for s in sets[:-1]) + f" and {sets[-1].id}"
    if not isinstance(asked, list):
        raise invalid(f"roleSets must be a list of role sets: {known}.")
    by_id = {s.id: s for s in sets}
    for name in asked:
        if not isinstance(name, str) or name not in by_id:
            shown = name[:_SHOWN_NAME] if isinstance(name, str) else "of that kind"
            raise invalid(f"There is no role set {shown}. The role sets are {known}.")
    return [s for s in sets if s.id in asked]


def held_roles(mappings: dict[str, Any]) -> set[RoleRef]:
    """The roles of a user's direct mappings, as `AdminConnection.mappings` gives them."""
    held = {RoleRef(r["name"]) for r in mappings["realm"] if r.get("name")}
    for client_id, client in mappings["clients"].items():
        held |= {RoleRef(r["name"], client_id) for r in client["roles"] if r.get("name")}
    return held


def set_states(
    sets: list[RoleSet], held: set[RoleRef], inherited: frozenset[RoleRef] = frozenset()
) -> dict[str, dict[str, Any]]:
    """Per set: `held`, `partial` or `none` by the user's own mappings, which XANA changes, with the labels of the
    roles missing there; and `inherited`, those of its roles the user has only through a group or
    a role that contains them, which XANA can't take away."""
    states = {}
    for s in sets:
        missing = [r.label for r in s.roles if r not in held]
        state = "held" if not missing else "none" if len(missing) == len(s.roles) else "partial"
        through = [r.label for r in s.roles if r in inherited and r not in held]
        states[s.id] = {"state": state, "missing": missing, "inherited": through}
    return states


def held_sets(sets: list[RoleSet], held: set[RoleRef]) -> list[str]:
    """The ids of the sets held in full."""
    return [s.id for s in sets if all(r in held for r in s.roles)]


def plan(sets: list[RoleSet], chosen: list[RoleSet], held: set[RoleRef]) -> tuple[list[RoleRef], list[RoleRef]]:
    """What to add and what to remove so that the user holds exactly the chosen sets' roles among the sets' roles."""
    wanted = list(dict.fromkeys(r for s in chosen for r in s.roles))
    others = list(dict.fromkeys(r for s in sets if s not in chosen for r in s.roles if r not in wanted))
    return [r for r in wanted if r not in held], [r for r in others if r in held]


Resolved = tuple[RoleRef, str | None, dict[str, Any]]


def missing_in_realm(role: RoleRef) -> str:
    if role.client is None:
        return f"The realm lacks the realm role {role.name}."
    return f"The realm lacks the role {role.name} on client {role.client}."


async def resolve(kc: AdminConnection, user_id: str, roles: list[RoleRef], held: set[RoleRef]) -> list[Resolved]:
    """The roles of `roles` the user lacks, each with its client's internal id (None for a realm role) and the
    role as a mapping names it, found among the roles the identity provider lists as assignable to this user. A role
    not listed is held already when `held` (the user's direct mappings) has it, and is skipped then; otherwise the
    realm lacks it, a `conflict` naming it."""
    resolved: list[Resolved] = []
    realm: dict[str, dict[str, Any]] | None = None
    for role in roles:
        if role.client is None:
            if realm is None:
                realm = {r["name"]: r for r in await kc.available_realm_roles(user_id)}
            found = realm.get(role.name)
            if found is not None:
                resolved.append((role, None, found))
                continue
        else:
            entry = await kc.available_client_role(user_id, role.client, role.name)
            if entry is not None:
                resolved.append((role, entry.client_uuid, entry.role))
                continue
        if role not in held:
            raise conflict(missing_in_realm(role))
    return resolved
