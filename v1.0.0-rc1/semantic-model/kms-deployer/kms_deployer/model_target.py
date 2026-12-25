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
The counts come from one existence read before the upsert. Before that read,
the import loads every context the entities name, as the broker will: a context
that can't be loaded refuses the import, in a dry run as well, before anything is
written (the broker would refuse every entity with LdContextNotAvailable). The
NGSI-LD core context is the broker's own and is not loaded.

`broker` offers context_problem(url) -> str | None, existing(ids) -> set and
upsert_update(entities) (broker.py).
"""

CORE_CONTEXT = 'https://uri.etsi.org/ngsi-ld/'


class NoModel(Exception):
    """The package has no main model to import."""


class ContextUnavailable(Exception):
    """A context the entities name can't be loaded, so the broker would refuse them."""


def context_urls(entities):
    """The context URLs the entities name, in order, once each, without the core context."""
    found = []
    for item in entities:
        value = item.get('@context')
        for part in value if isinstance(value, list) else [value]:
            if isinstance(part, str) and not part.startswith(CORE_CONTEXT) and part not in found:
                found.append(part)
    return found


def check_contexts(entities, broker, published=None):
    """Raises ContextUnavailable for the first context the entities name that can't be loaded."""
    for url in context_urls(entities):
        problem = broker.context_problem(url)
        if problem:
            whose = ("it is the package's published context (context.published in kms.yaml), "
                     'which the import sends with every entity' if url == published
                     else "the model's entities name it")
            raise ContextUnavailable(f'the context {url} cannot be loaded: {problem}; {whose}. '
                                     'The broker would refuse every entity; nothing has been written')


def import_model(entities, broker, dry_run=False, log=print, published=None):
    """Upsert `entities`. Returns {'entities', 'create', 'update'}. `published` is the
    package's published context, named in the message when it can't be loaded."""
    if not entities:
        raise NoModel('the package has no main model to import')
    check_contexts(entities, broker, published)
    by_id = {e['id']: e for e in entities}
    ids = set(by_id)
    existing = broker.existing(ids) & ids
    for eid in sorted(ids):
        log(f'{"update" if eid in existing else "create"} {eid}')
    counts = {'entities': len(ids), 'create': len(ids - existing), 'update': len(existing)}
    if not dry_run:
        broker.upsert_update([by_id[i] for i in sorted(ids)])
    return counts
