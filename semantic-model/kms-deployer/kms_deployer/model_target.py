#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

"""The model target: deploy (= replace) and undeploy a model in the broker.

The safeguard: an entity is deleted only if the deployer created it and
recorded it as owned (record.py). An entity is owned only when the broker's
batch create answered success for it. Ids about to be created are written to
`pending` first; a deploy that dies before it records what it created leaves
them there, and the next run treats each one that exists as `unconfirmed`:
upserted if the model has it, never deleted, never owned.

`broker` offers existing(ids) -> set, create(entities) -> created ids,
upsert_update(entities) and delete(ids) -> deleted ids (broker.py).
"""

from datetime import datetime, timezone

from .record import State


class NothingDeployed(Exception):
    """Undeploy while no model is recorded."""


def _now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _counts(plan, unconfirmed):
    return {'create': len(plan['create']), 'update': len(plan['update']),
            'updateForeign': len(plan['updateForeign']), 'delete': len(plan['delete']),
            'unconfirmed': len(unconfirmed)}


def _log_plan(plan, log):
    for kind in ('create', 'update', 'updateForeign', 'delete', 'unconfirmed'):
        for eid in sorted(plan.get(kind, ())):
            log(f'{kind} {eid}')


def deploy(entities, package, record, broker, dry_run=False, log=print, requested_by=''):
    """Replace the deployed model by `entities`. Returns the counts."""
    state = record.load() or State()
    by_id = {e['id']: e for e in entities}
    model_ids = set(by_id)
    existing = broker.existing(model_ids | state.owned | state.pending)
    unconfirmed = (state.pending & existing) - state.owned
    plan = {
        'create': model_ids - existing,
        'update': (model_ids & existing) & state.owned,
        'updateForeign': (model_ids & existing) - state.owned,
        'delete': (state.owned - model_ids) & existing,
        'unconfirmed': unconfirmed,
    }
    _log_plan(plan, log)
    counts = _counts(plan, unconfirmed)
    if dry_run:
        return counts

    owned = (state.owned & existing) | set()
    # Write-ahead: what is about to be created, before it is.
    record.save(State(package=state.package, owned=owned, pending=set(plan['create']),
                      deployed_at=state.deployed_at, requested_by=state.requested_by))
    created = set(broker.create([by_id[i] for i in sorted(plan['create'])])) if plan['create'] else set()
    owned |= created
    record.save(State(package=state.package, owned=owned, pending=set(),
                      deployed_at=state.deployed_at, requested_by=state.requested_by))
    # A create that did not succeed: someone else has the id now; never ours.
    upserts = plan['update'] | plan['updateForeign'] | (plan['create'] - created)
    if upserts:
        broker.upsert_update([by_id[i] for i in sorted(upserts)])
    if plan['delete']:
        owned -= set(broker.delete(sorted(plan['delete'])))
    record.save(State(package=dict(package), owned=owned & model_ids, pending=set(),
                      deployed_at=_now(), requested_by=requested_by))
    return counts


def undeploy(record, broker, dry_run=False, log=print):
    """Delete every entity the deployer owns, then the record."""
    state = record.load()
    if state is None:
        raise NothingDeployed('no model is recorded as deployed')
    existing = broker.existing(state.owned | state.pending)
    plan = {'delete': state.owned & existing,
            'unconfirmed': (state.pending & existing) - state.owned}
    _log_plan(plan, log)
    counts = {'create': 0, 'update': 0, 'updateForeign': 0, 'delete': len(plan['delete']),
              'unconfirmed': len(plan['unconfirmed'])}
    if dry_run:
        return counts
    if plan['delete']:
        gone = set(broker.delete(sorted(plan['delete'])))
        left = state.owned - gone
        if left & existing:
            record.save(State(package=state.package, owned=left, pending=set(),
                              deployed_at=state.deployed_at, requested_by=state.requested_by))
            raise RuntimeError(f'{len(left & existing)} entities could not be deleted')
    record.delete()
    return counts
