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

"""The model target's one action: import the package's main model into the
broker (kms-deployer/model-import).

An idempotent batch upsert with options=update: an entity that does not exist
is created, one that exists gets the attributes the model names overwritten
and keeps all others (those devices write). Nothing is deleted and no state is
kept: importing the same package twice leaves the broker as one import did.
The counts come from one existence read before the upsert, which is all a dry
run does.

`broker` offers existing(ids) -> set and upsert_update(entities) (broker.py).
"""


class NoModel(Exception):
    """The package has no main model to import."""


def import_model(entities, broker, dry_run=False, log=print):
    """Upsert `entities`. Returns {'entities', 'create', 'update'}."""
    if not entities:
        raise NoModel('the package has no main model to import')
    by_id = {e['id']: e for e in entities}
    ids = set(by_id)
    existing = broker.existing(ids) & ids
    for eid in sorted(ids):
        log(f'{"update" if eid in existing else "create"} {eid}')
    counts = {'entities': len(ids), 'create': len(ids - existing), 'update': len(existing)}
    if not dry_run:
        broker.upsert_update([by_id[i] for i in sorted(ids)])
    return counts
