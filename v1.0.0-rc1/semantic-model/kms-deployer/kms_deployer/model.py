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

"""The model of a package as the model target deploys it.

Only the package's OWN model-instance role: a format-2 package is read at its
root, not assembled, so its components' models stay out (a data explorer
shows the main model). Each entity is brought into the form the
package's broker export has (`semforge.target.export`, BROKER mode): the most
recent instance per (attribute, datasetId) by the platform's rule, and the
package's published context.
"""

import json
import os

from semforge.package.conformance import check
from semforge.package.context import context_config
from semforge.target.export import AmbiguousInstances, collapse_for_broker

ROLE = 'model-instance'
NOT_MERGED = ('id', '@id', 'type', '@type', '@context')


class ModelRejected(Exception):
    """The package's model cannot be deployed; the message says why."""


def _documents(root):
    report = check(root, parse=False)
    if not report.ok:
        raise ModelRejected('the package is not valid: '
                            + '; '.join(str(p) for p in report.problems))
    for relative in report.roles.get(ROLE, []):
        with open(os.path.join(root, relative), encoding='utf-8') as handle:
            try:
                document = json.load(handle)
            except ValueError as exc:
                raise ModelRejected(f'{relative} is not JSON: {exc}') from exc
        for item in document if isinstance(document, list) else [document]:
            yield relative, item


def _as_list(value):
    return value if isinstance(value, list) else [value]


def _merge(into, other):
    """Add `other`'s attributes and instances to `into` (same entity id)."""
    for key, value in other.items():
        if key in ('id', '@id', '@context'):
            continue
        if key in ('type', '@type'):
            known = _as_list(into.get(key, []))
            types = known + [t for t in _as_list(value) if t not in known]
            into[key] = types[0] if len(types) == 1 else types
        elif key in into:
            into[key] = _as_list(into[key]) + _as_list(value)
        else:
            into[key] = value


def published_context(root):
    """The package's published context, or None when it declares none."""
    return context_config(root).published or None


def read_model(root):
    """The entities the model target deploys from the package at `root`.

    Raises ModelRejected for an entity without an id, or instances tied for
    the most recent (which the broker would keep one of, arbitrarily)."""
    merged, order = {}, []
    for relative, item in _documents(root):
        if not isinstance(item, dict):
            raise ModelRejected(f'{relative} holds something that is not an entity')
        eid = item.get('id') or item.get('@id')
        if not eid:
            raise ModelRejected(f'{relative} holds an entity without an id')
        if eid in merged:
            _merge(merged[eid], item)
        else:
            copy = json.loads(json.dumps(item))
            # one key for the id, as the broker's compacted form has it
            copy.pop('@id', None)
            copy['id'] = eid
            merged[eid] = copy
            order.append(eid)
    entities = [merged[eid] for eid in order]
    try:
        collapse_for_broker(entities)
    except AmbiguousInstances as exc:
        raise ModelRejected(f'instances tied for the most recent: {exc}') from exc
    published = context_config(root).published
    if published:
        for item in entities:
            item['@context'] = published
    return entities
