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

"""Where every row of a view comes from, for a package with components.

The views show the package composed -- the graphs are a union, so a shape, a
class, an attribute is what all of its documents say. A row whose definition
is written in a component's file is the component's: it gets `origin`, the
component's name, and the editor shows it read-only (dimmed) or hides it
(Hide components). A row about a subject the package's own files ALSO say
something about -- a component's shape the package added a rule to, a class
it added a subclass to -- is composed, not read-only: it gets `extended`.

Marked here, once, on the way out of every request (protocol.py): each view
builder stays as it is, and a view served from the disk cache is marked the
same way as one just computed.
"""

import os

from rdflib import Graph, URIRef

LOCATIONS = ('definedAt', 'defined_at', 'file', 'at', 'source')
IRIS = ('iri', 'shape', 'termIri', 'domainIri', 'subject', 'node', 'entity')
ROWS_OF_A_SUBJECT = ('attribute', 'constraint', 'parameter', 'value', 'instance', 'dataset',
                     'meta', 'node', 'property')
MARKER = os.sep + os.path.join('.semforge', 'components') + os.sep


def component_name(location):
    """The component a file path (or path:line) lies in, else ''."""
    text = str(location)
    at = text.find(MARKER)
    if at < 0:
        return ''
    folder = text[at + len(MARKER):].split(os.sep, 1)[0]
    return folder.split('+', 1)[0].rsplit('-', 1)[0]


def own_subjects(package):
    """IRIs the package's own shapes and knowledge files say something about,
    and the ids of the entities its own model describes (a fragment that
    extends a component's entity). Kept per version of those files: an edit
    writes them while the loaded package stays."""
    own = [(role, document) for role in ('shapes', 'knowledge', 'model')
           for document in package.files(role) if package.component_of(document) is None]
    stamp = tuple((document, *_version(document)) for _, document in own)
    kept = getattr(package, '_own_subjects', None)
    if kept is not None and kept[0] == stamp:
        return kept[1]
    found = set()
    for role, document in own:
        if role == 'model':
            found |= _entity_ids(document)
            continue
        graph = Graph()
        try:
            graph.parse(document, format='turtle')
        except Exception:                          # noqa: BLE001 -- marking never fails a view
            continue
        found |= {str(s) for s in graph.subjects() if isinstance(s, URIRef)}
    try:
        package._own_subjects = (stamp, found)
    except AttributeError:
        pass
    return found


def _version(document):
    try:
        status = os.stat(document)
    except OSError:
        return (0, 0)
    return (status.st_mtime_ns, status.st_size)


def _entity_ids(document):
    """The ids of the entities a JSON-LD model document holds."""
    import json

    try:
        with open(document, encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError):                  # marking never fails a view
        return set()
    entities = data if isinstance(data, list) else data.get('@graph', [data]) \
        if isinstance(data, dict) else []
    return {str(e.get('id') or e.get('@id')) for e in entities
            if isinstance(e, dict) and (e.get('id') or e.get('@id'))}


def mark(payload, package):
    """`payload` with `origin` / `extended` on every row a component wrote."""
    if not getattr(package, 'components', None):
        return payload
    own = own_subjects(package)
    _walk(payload, own)
    return payload


def _walk(node, own):
    if isinstance(node, list):
        for item in node:
            _walk(item, own)
        return
    if not isinstance(node, dict):
        return
    if not node.get('origin') and not node.get('extended'):
        origin = next((component_name(node[key]) for key in LOCATIONS
                       if isinstance(node.get(key), str) and component_name(node[key])), '')
        if origin:
            # Only a row that stands for the subject itself (a shape, a class)
            # is composed; a constraint, an attribute row of it is the component's.
            iri = '' if 'parameter' in node or node.get('kind') in ROWS_OF_A_SUBJECT else \
                next((str(node[key]) for key in IRIS if isinstance(node.get(key), str)), '')
            if iri and iri in own:
                node['extended'] = origin
            else:
                node['origin'] = origin
    for value in node.values():
        if isinstance(value, (dict, list)):
            _walk(value, own)
