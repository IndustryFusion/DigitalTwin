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

"""Switched-off shapes (semforge-sdk/switched-off-shapes).

`sh:deactivated true` makes pySHACL and shacl2flink skip a node shape, a
property shape or a SPARQL constraint or rule. A package says it in its own
shapes, or declares an override `deactivate: true` in kms.yaml for a
component's shape, which the effective copy of the component then writes.

The editor showed such a shape as any other. Here it is read from the shapes
graph -- what validation reads -- together with what switched it off: the
override, or the statement and where it is written. `mark` puts that on every
row of a view on its way out, beside the components' `origin`
(editor/composed.py), and `switch_on` undoes it.
"""

import os
import re

from rdflib import BNode, Literal, URIRef
from rdflib.namespace import SH

from ..errors import PackageError

PARAMETER = 'sh:deactivated'
# What a holder of a SPARQL body is reached by, and the key of its query.
CHECKS = {SH.sparql: ('constraint', SH.select), SH.rule: ('rule', SH.construct)}
# Rows that are a constraint or a check of their shape, never the shape itself.
NOT_THE_SUBJECT = ('raw', 'constraint', 'slot', 'unit', 'parameter')


def _is_true(value):
    return isinstance(value, Literal) and value.toPython() is True


def _expanded(token, table):
    from ..package.components import _iri

    text = str(token).strip()
    if text.startswith(('(', '[')):
        return re.sub(r'\s+', ' ', text)       # a complex path: compared as written
    return _iri(text, table)


class SwitchedOff:
    """What a package switches off, keyed the way rows name it.

    `shapes[iri]`, `properties[(iri, (path, ...))]` and `checks[(iri, query)]`
    hold one mark each: a dict saying what is switched off and by what."""

    def __init__(self):
        self.shapes, self.properties, self.checks = {}, {}, {}

    def __bool__(self):
        return bool(self.shapes or self.properties or self.checks)

    def marks(self):
        return list(self.shapes.values()) + list(self.properties.values()) + \
            list(self.checks.values())

    def for_row(self, shape, chain, kind='', query=''):
        """(mark, here) for a row of `shape` at the expanded `chain`, or None.
        `here` when the row stands for what is switched off itself."""
        whole = self.shapes.get(shape)
        if query:
            found = next((m for (s, q), m in self.checks.items()
                          if s == shape and q.strip() and q.strip() in query), None)
            if found is not None:
                return found, True
            return (whole, False) if whole else None
        chain = tuple(chain)
        for length in range(len(chain), 0, -1):
            found = self.properties.get((shape, chain[:length]))
            if found is not None:
                return found, length == len(chain) and kind not in NOT_THE_SUBJECT
        if whole:
            return whole, not chain and kind in ('shape', 'page')
        return None


def _parents(graph, node):
    """(parent, predicate) pairs through which a blank node is reached."""
    for predicate in (SH.property, SH.sparql, SH.rule):
        for parent in graph.subjects(predicate, node):
            yield parent, predicate


def _owner(graph, node):
    """(node shape, [path, ...], check predicate or None) of a blank node, or None."""
    chain, check, seen = [], None, set()
    while isinstance(node, BNode):
        if node in seen:
            return None
        seen.add(node)
        up = next(_parents(graph, node), None)
        if up is None:
            return None
        parent, predicate = up
        if predicate == SH.property:
            path = graph.value(node, SH.path)
            chain.insert(0, path)
        elif not chain and check is None:
            check = predicate
        else:
            return None
        node = parent
    return (node, chain, check) if isinstance(node, URIRef) else None


def read(package):
    """The SwitchedOff of a loaded package. Kept on the package: it is frozen."""
    kept = getattr(package, '_switched_off', None)
    if kept is not None:
        return kept
    found = _read(package)
    try:
        package._switched_off = found
    except AttributeError:
        pass
    return found


def _read(package):
    from .payloads import prefixes_of

    graph = package.shapes
    found = SwitchedOff()
    targets = [s for s, value in graph.subject_objects(SH.deactivated) if _is_true(value)]
    if not targets:
        return found
    table = dict(prefixes_of(package))
    overrides = _overrides(package)
    for subject in targets:
        if isinstance(subject, URIRef):
            shape, chain, check = subject, [], None
        else:
            owned = _owner(graph, subject)
            if owned is None:
                continue
            shape, chain, check = owned
        if any(not isinstance(p, URIRef) for p in chain):
            # A complex path: its text is what a row names it by.
            chain = [_complex_text(package, shape, p) for p in chain]
        chain = tuple(str(p) for p in chain)
        mark = {'shape': str(shape), 'path': list(chain)}
        if check is not None:
            kind, key = CHECKS[check]
            query = str(graph.value(subject, key) or '')
            mark['kind'], mark['query'] = kind, query
            mark.update(_by(package, overrides, str(shape), chain, kind, query, table))
            found.checks[(str(shape), query)] = mark
        elif chain:
            mark['kind'] = 'property'
            mark.update(_by(package, overrides, str(shape), chain, 'property', '', table))
            found.properties[(str(shape), chain)] = mark
        else:
            mark['kind'] = 'shape'
            mark.update(_by(package, overrides, str(shape), chain, 'shape', '', table))
            found.shapes[str(shape)] = mark
    return found


def _complex_text(package, shape, path):
    """A complex sh:path as the rows write it is not known from the graph:
    it never matches an override, and a row is matched by its text alone."""
    return f'_:{path}'


def _overrides(package):
    """[(override, shape iri, (path iri, ...))] of the deactivations kms.yaml declares."""
    from ..package.components import _iri

    applied = getattr(package, 'overrides', None) or []
    if not applied:
        return []
    table = _override_prefixes(package)
    out = []
    for each in applied:
        override = each.override
        if override.deactivate and each.matched:
            out.append((override, _iri(override.shape, table),
                        tuple(_iri(p, table) for p in override.chain)))
    return out


def _override_prefixes(package):
    """How an override's names expand: the shapes' prefixes, and kms.yaml's
    over them, as the override is applied (package/components.py)."""
    from ..package.components import declared_prefixes
    from .payloads import prefixes_of

    table = dict(prefixes_of(package))
    table.update(declared_prefixes(package.path))
    return table


def _by(package, overrides, shape, chain, kind, query, table):
    """What switched it off: the override that matches, else the statement."""
    from ..package import config

    root = os.path.abspath(package.path)
    if kind in ('shape', 'property'):
        for override, iri, path in overrides:
            if iri == shape and path == chain:
                manifest = config.path_for(root)
                line = config.locate(root, 'overrides')
                return {'by': 'override', 'override': override.index,
                        'text': override.describe(), 'reason': override.reason,
                        'definedAt': f'{manifest}:{line}' if line else manifest,
                        'component': '', 'canSwitchOn': True}
    where = locate(package, shape, chain, query, table)
    if where is None:
        return {'by': 'statement', 'definedAt': package.index('shapes').locator(URIRef(shape))
                or '', 'component': '', 'canSwitchOn': False}
    path, start, _ = where
    component = package.component_of(path)
    text = package.index('shapes').source_of(path)
    return {'by': 'statement', 'definedAt': f'{path}:{text.count(chr(10), 0, start) + 1}',
            'component': component.name if component is not None else '',
            'canSwitchOn': component is None}


# -- where the statement is written ---------------------------------------------

def _top_level(text, block):
    """The predicates of a statement itself, as a block (rdfio.blocks)."""
    from ..rdfio.blocks import _scan_group

    start = block.start + len(block.raw_subject) - 1
    end = text.rfind('.', block.start, block.end) + 1
    return _scan_group(text, start, end, 0)


def _holder(text, block, kind, query):
    from .sparqlbench import KINDS, VALUE_KEYS, _Holder, _literal
    from ..rdfio.blocks import _match_bracket

    predicate, key = KINDS[kind]
    pattern = rf'(?<![\w:]){re.escape(predicate)}\s*\['
    for match in re.finditer(pattern, text[block.start:block.end]):
        start = block.start + match.end() - 1
        end = _match_bracket(text, start, block.end)
        holder = _Holder(text, start, end, VALUE_KEYS + (PARAMETER,))
        body = holder.parameter(key)
        if body is not None and _literal(body[2]) == query:
            return holder
    return None


def _follow(text, block, chain, table):
    from ..rdfio.blocks import property_blocks
    from ..rdfio.turtle_index import _prefixes

    local = dict(table)
    local.update(_prefixes(text)[0])
    current, found = property_blocks(text, block), None
    for step in chain:
        found = next((g for g in current if g.path and _expanded(g.path, local) == step), None)
        if found is None:
            return None
        current = found.children
    return found


def locate(package, shape, chain, query='', table=None):
    """(file, start, end) of `sh:deactivated true` as written for a shape, a
    property shape (expanded chain) or a check (query), or None.

    The package's own file first: that is the statement Switch on can change."""
    return next(iter(_written(package, shape, chain, query, table)), None)


def _written(package, shape, chain, query='', table=None):
    """Every place `locate` looks for, in every statement about the shape."""
    from .payloads import prefixes_of

    table = dict(prefixes_of(package)) if table is None else table
    index = package.index('shapes')
    statements = sorted(index.blocks_for(str(shape)),
                        key=lambda found: package.component_of(found[0]) is not None)
    kind = 'check' if query else ('property' if chain else 'shape')
    out = []
    for path, block in statements:
        text = index.source_of(path)
        if kind == 'shape':
            target = _top_level(text, block)
        elif kind == 'property':
            target = _follow(text, block, chain, table)
        else:
            target = _holder(text, block, 'constraint', query) or \
                _holder(text, block, 'rule', query)
        located = target.parameter(PARAMETER) if target is not None else None
        if located is not None and located[2].strip() == 'true':
            start = text.rfind(PARAMETER, target.start, located[0])
            out.append((path, start, located[1]))
    return out


# -- the mark on every row ------------------------------------------------------

def mark(payload, package, request=''):
    """`payload` with `switchedOff` on every row of a switched-off shape."""
    found = read(package)
    if not found:
        return payload
    from .payloads import prefixes_of

    table = dict(prefixes_of(package))
    if isinstance(payload, dict) and request in ('semforge/shapePage', 'semforge/sparqlBench'):
        shape = str(payload.get('iri') or payload.get('shape') or '')
        hit = found.for_row(shape, (), 'page') if shape else None
        if hit is not None:
            payload['switchedOff'] = dict(hit[0], here=hit[1])
        _walk(payload, found, table, shape)
        return payload
    _walk(payload, found, table, '')
    return payload


def _walk(node, found, table, shape):
    if isinstance(node, list):
        for item in node:
            _walk(item, found, table, shape)
        return
    if not isinstance(node, dict):
        return
    own = node.get('shape')
    here = str(own) if isinstance(own, str) and own.startswith(('http', 'urn:')) else shape
    if here and 'switchedOff' not in node:
        path = node.get('path') if isinstance(node.get('path'), list) else []
        query = node.get('query') if node.get('kind') in ('constraint', 'rule') \
            and isinstance(node.get('query'), str) else ''
        kind = node.get('kind') or ('parameter' if 'parameter' in node else '')
        hit = found.for_row(here, [_expanded(p, table) for p in path], kind, query)
        if hit is not None and (path or query or own or kind == 'shape'):
            node['switchedOff'] = dict(hit[0], here=hit[1])
    for key, value in node.items():
        if isinstance(value, (dict, list)) and key != 'switchedOff':
            _walk(value, found, table, here)


def maybe(root):
    """Whether any file of the package may switch something off: a cheap
    look at the text before a package is loaded for the mark."""
    for directory, dirs, names in os.walk(root, followlinks=True):
        dirs[:] = [d for d in dirs if d not in ('node_modules', '.git', 'tests', 'examples')]
        for name in names:
            if not name.endswith(('.ttl', '.yaml', '.yml')):
                continue
            try:
                with open(os.path.join(directory, name), 'rb') as handle:
                    if b'deactivate' in handle.read():
                        return True
            except OSError:
                continue
    return False


# -- switching on ---------------------------------------------------------------

def switch_on(package, shape, path=(), query='', override=None):
    """Undo what switched a shape, property shape or check off.

    An override is removed from kms.yaml (as `semforge override --drop`),
    after checking that the entry at that number still is this deactivation;
    an own statement loses its `sh:deactivated true`. A component's own
    statement cannot be switched on. Returns what was done, in words."""
    from .payloads import prefixes_of

    table = dict(prefixes_of(package))
    chain = tuple(_expanded(p, table) for p in path)
    if override is not None:
        return _drop_override(package, shape, chain, int(override))
    where = locate(package, shape, chain, query, table)
    if where is None:
        raise PackageError('nothing here says sh:deactivated true; nothing written')
    file, start, end = where
    component = package.component_of(file)
    if component is not None:
        raise PackageError(f'the component {component.name} switches it off itself, and a '
                           f'component is read-only; nothing written')
    text = package.index('shapes').source_of(file)
    own = [(path, at) for path, at, _ in _written(package, shape, chain, query, table)
           if package.component_of(path) is None]
    if len(own) > 1:
        where = ', '.join(f'{os.path.relpath(path, package.path)}:'
                          f'{package.index("shapes").source_of(path).count(chr(10), 0, at) + 1}'
                          for path, at in own)
        raise PackageError(f'sh:deactivated true is written in {len(own)} places ({where}); taking one '
                           f'out would leave it switched off. Remove them in the .ttl. Nothing written.')
    _write(file, _without(text, start, end))
    return {'file': file, 'switchedOn': 'sh:deactivated true removed'}


def _drop_override(package, shape, chain, number):
    from ..package import components as comp
    from ..package.component_ops import remove_override

    root = os.path.abspath(package.path)
    _, overrides, _ = comp.declared(root)
    table = _override_prefixes(package)
    entry = overrides[number] if 0 <= number < len(overrides) else None
    if entry is None or not entry.deactivate or comp._iri(entry.shape, table) != shape or \
            tuple(comp._iri(p, table) for p in entry.chain) != chain:
        raise PackageError('the overrides in kms.yaml changed since this was shown; '
                           'nothing written. Look again.')
    gone = remove_override(root, number)
    return {'override': gone.describe(), 'switchedOn': f'override {gone.describe()} removed'}


def _without(text, start, end):
    """The text without `sh:deactivated true` and the separator it leaves."""
    after = end
    while after < len(text) and text[after] in ' \t\r\n':
        after += 1
    if after < len(text) and text[after] == ';':
        # Followed by more: the next predicate takes its place.
        rest = after + 1
        while rest < len(text) and text[rest] in ' \t\r\n':
            rest += 1
        if text[rest:rest + 1] not in ('.', ']', ''):
            return text[:start] + text[rest:]
        after = rest
    # The last of its statement or group: the `;` before it goes with it.
    before = start
    while before > 0 and text[before - 1] in ' \t\r\n':
        before -= 1
    if before > 0 and text[before - 1] == ';':
        before -= 1
    return text[:before].rstrip(' \t\r\n') + ' ' + text[after:]


def _write(file, text):
    from .tree import _write_verified

    _write_verified(file, text)
