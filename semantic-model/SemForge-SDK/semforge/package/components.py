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

"""Components: other KMS packages a package is built on (PoC).

A generated package -- the OPC UA chain writes one in CI and nobody commits
it -- cannot be edited: the next generation would take the edit with it. So a
package may name others as its COMPONENTS and add its own content on top:

    plant-a/
    ├── kms.yaml                          format: 2, components:, overrides:
    ├── components/opcua-pumps-0.3.0.kms.zip   vendored, pinned, read-only
    ├── knowledge.ttl  shacl.ttl  model-instance.jsonld   the own layer
    └── examples/

    components:
      - name: opcua-pumps
        version: 0.3.0
        digest: sha256:...
        source: components/opcua-pumps-0.3.0.kms.zip

A component is a format-1 package in its archive form, vendored inside the
package (a package stays standalone) and pinned by its package digest. Every
role of it is included -- knowledge, shapes, model, examples -- and none of it
is ever written: it is extracted, verified, into
`.semforge/components/<name>-<digest>/` and the files are made read-only.
What a package says is the union of its components' graphs and its own.

A union can only add. To make a component's constraint looser or different it
has to be REPLACED, which a package declares instead of editing the component:

    overrides:
      - shape: pumps:DriveMeasurementsTypeShape
        path: pumps:hasMotorTemperature
        constraint: sh:maxInclusive
        value: 120                 # or `remove: true`
      - shape: pumps:SomeTypeShape
        deactivate: true           # the whole shape, or with `path:` one property

A constraint is named the way SemForge names one everywhere: node shape, path,
constraint component. The property shapes the OPC UA tools write are blank
nodes, so nothing else could name them. An override that matches nothing is an
error: it would otherwise go on promising a change that no longer happens.
"""

import hashlib
import os
import shutil
import stat
from dataclasses import dataclass, field

from rdflib import Literal, URIRef
from rdflib.namespace import SH, XSD

from ..errors import PackageError

COMPONENTS_DIR = 'components'
CACHE = os.path.join('.semforge', 'components')
MARK = '.verified'          # inside an extracted component: the digest it has
FORMAT = 2                  # the format that knows components


@dataclass
class Component:
    name: str
    version: str
    digest: str
    source: str              # relative to the package root
    root: str = ''           # the extracted package, read-only
    line: int = 0


@dataclass
class Override:
    shape: str
    path: object = ''        # an attribute, or a chain [attribute, ngsild:hasValue]
    constraint: str = ''
    value: object = None
    remove: bool = False
    deactivate: bool = False
    reason: str = ''
    index: int = 0           # position in kms.yaml

    @property
    def chain(self):
        return [str(p) for p in self.path] if isinstance(self.path, list) else \
            ([str(self.path)] if self.path else [])

    def same_target(self, other):
        return (self.shape, self.chain, self.constraint, self.deactivate) == \
            (other.shape, other.chain, other.constraint, other.deactivate)

    def describe(self):
        target = self.shape + ''.join(f' / {p}' for p in self.chain)
        if self.deactivate:
            return f'{target}: deactivated'
        if self.remove:
            return f'{target} / {self.constraint}: removed'
        return f'{target} / {self.constraint} = {self.value}'


@dataclass
class Applied:
    override: Override
    matched: int = 0
    before: list = field(default_factory=list)    # values replaced or removed


# -- what kms.yaml declares ---------------------------------------------------

def _descriptor(package_path):
    from ruamel.yaml import YAML

    where = os.path.join(package_path, 'kms.yaml')
    if not os.path.isfile(where):
        return {}
    try:
        with open(where, encoding='utf-8') as handle:
            data = YAML(typ='safe').load(handle) or {}
    except Exception:                              # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def declares_components(package_path):
    return bool(_descriptor(package_path).get('components'))


def declared(package_path, data=None):
    """(components, overrides, problems) as kms.yaml declares them."""
    data = _descriptor(package_path) if data is None else data
    problems = []
    components = []
    raw = data.get('components') or []
    if not isinstance(raw, list):
        problems.append('components must be a list')
        raw = []
    for at, entry in enumerate(raw):
        if not isinstance(entry, dict):
            problems.append(f'components[{at}] must be a mapping')
            continue
        missing = [k for k in ('name', 'version', 'digest', 'source') if not entry.get(k)]
        if missing:
            problems.append(f'components[{at}] declares no {", ".join(missing)}')
            continue
        components.append(Component(name=str(entry['name']), version=str(entry['version']),
                                    digest=str(entry['digest']), source=str(entry['source'])))
    names = [c.name for c in components]
    for name in sorted({n for n in names if names.count(n) > 1}):
        problems.append(f'component {name} is declared more than once')

    overrides = []
    raw = data.get('overrides') or []
    if not isinstance(raw, list):
        problems.append('overrides must be a list')
        raw = []
    for at, entry in enumerate(raw):
        if not isinstance(entry, dict) or not entry.get('shape'):
            problems.append(f'overrides[{at}] must be a mapping naming a shape')
            continue
        path = entry.get('path') or ''
        override = Override(shape=str(entry['shape']),
                            path=[str(p) for p in path] if isinstance(path, list) else str(path),
                            constraint=str(entry.get('constraint') or ''),
                            value=entry.get('value'), remove=bool(entry.get('remove')),
                            deactivate=bool(entry.get('deactivate')),
                            reason=str(entry.get('reason') or ''), index=at)
        actions = sum([override.value is not None, override.remove, override.deactivate])
        if actions != 1:
            problems.append(f'overrides[{at}] ({override.shape}) must say exactly one of '
                            f'value, remove: true or deactivate: true')
            continue
        if not override.deactivate and not override.constraint:
            problems.append(f'overrides[{at}] ({override.shape}) names no constraint '
                            f'(e.g. sh:maxInclusive) to replace or remove')
            continue
        if not override.deactivate and not override.path:
            problems.append(f'overrides[{at}] ({override.shape}) names no path')
            continue
        overrides.append(override)
    return components, overrides, problems


# -- the extracted, verified components ----------------------------------------

def _inside(root, relative):
    where = os.path.realpath(os.path.join(root, relative))
    return where if os.path.commonpath([where, os.path.realpath(root)]) == \
        os.path.realpath(root) else None


def _read_only(tree):
    for here, dirs, files in os.walk(tree):
        for name in files:
            path = os.path.join(here, name)
            os.chmod(path, os.stat(path).st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def _writable(tree):
    for here, dirs, files in os.walk(tree):
        os.chmod(here, os.stat(here).st_mode | stat.S_IWUSR)
        for name in files:
            path = os.path.join(here, name)
            os.chmod(path, os.stat(path).st_mode | stat.S_IWUSR)


def prune(package_path, component, keep=None):
    """Drop the extracted trees of `component` other than its verified one and
    `keep`: those of other versions, and effective trees of other overrides."""
    pristine = cache_dir(package_path, component)
    folder = os.path.dirname(pristine)
    if not os.path.isdir(folder):
        return
    for entry in os.listdir(folder):
        here = os.path.join(folder, entry)
        mine = entry.rsplit('-', 1)[0] == component.name or \
            entry.split('+', 1)[0].rsplit('-', 1)[0] == component.name
        if mine and here not in (pristine, keep):
            remove_tree(here)


def remove_tree(tree):
    if os.path.lexists(tree):
        _writable(tree)
        shutil.rmtree(tree)


def cache_dir(package_path, component):
    hexdigest = component.digest.split(':', 1)[-1]
    return os.path.join(os.path.abspath(package_path), CACHE,
                        f'{component.name}-{hexdigest[:16]}')


def extract(package_path, component):
    """The extracted tree of `component`, verified once per digest.

    Raises PackageError when the archive is missing, does not verify, or is not
    the package the pin names.
    """
    from .archive import verify

    archive = _inside(package_path, component.source)
    if archive is None:
        raise PackageError(f'component {component.name}: {component.source} leaves the '
                           f'package root; a component is vendored inside it')
    if not os.path.isfile(archive):
        raise PackageError(f'component {component.name}: {component.source} is missing')
    target = cache_dir(package_path, component)
    mark = os.path.join(target, MARK)
    if os.path.isfile(mark):
        with open(mark, encoding='utf-8') as handle:
            if handle.read().strip() == f'{component.digest} {_stamp(archive)}':
                component.root = target
                return target
    remove_tree(target)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    result = verify(archive, into=target)
    if not result.ok:
        problems = '; '.join(str(p) for p in result.problems[:3])
        raise PackageError(f'component {component.name}: {component.source} does not '
                           f'verify: {problems}')
    try:
        if result.digest != component.digest:
            raise PackageError(f'component {component.name}: {component.source} has '
                               f'{result.digest}, but kms.yaml pins {component.digest}')
        if result.name != component.name or result.version != component.version:
            raise PackageError(f'component {component.name}: {component.source} is '
                               f'{result.name} {result.version}, but kms.yaml declares '
                               f'{component.name} {component.version}')
        nested = _descriptor(target)
        if nested.get('components'):
            raise PackageError(f'component {component.name} has components itself; '
                               f'components do not nest -- use its assembled form')
    except PackageError:
        remove_tree(target)
        raise
    _read_only(target)
    # The mark is written last: a tree without it is never trusted.
    with open(mark, 'w', encoding='utf-8') as handle:
        handle.write(f'{component.digest} {_stamp(archive)}')
    component.root = target
    return target


def _stamp(path):
    """Size and sha256 of the archive file: a replaced archive is checked again."""
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return f'{os.path.getsize(path)}:{digest.hexdigest()}'


def resolve(package_path):
    """The declared components, each extracted. Raises PackageError."""
    components, _, problems = declared(package_path)
    if problems:
        raise PackageError(f'{package_path}/kms.yaml: ' + '; '.join(problems))
    for component in components:
        extract(package_path, component)
    return components


def component_for_file(path):
    """(package root, component directory name) when `path` lies inside an
    extracted component, else None."""
    parts = os.path.abspath(path).split(os.sep)
    for at in range(len(parts) - 2):
        if parts[at] == '.semforge' and parts[at + 1] == 'components':
            return os.sep.join(parts[:at]) or os.sep, parts[at + 2]
    return None


def refusal(path):
    """What to say when something would write `path`, a component's file."""
    found = component_for_file(path)
    name = found[1].split('+', 1)[0].rsplit('-', 1)[0] if found else 'a component'
    return (f'{os.path.basename(path)} belongs to the component {name}, which is '
            f'read-only. Add your own constraint to the package, or replace this one '
            f'with an override (`semforge override`). Nothing written.')


def refuse_write(path):
    """Raise PackageError when `path` belongs to a component."""
    if component_for_file(path):
        raise PackageError(refusal(path))


# -- overrides ----------------------------------------------------------------

def _expand(graph, name, prefixes=None):
    if name.startswith('<') and name.endswith('>'):
        return URIRef(name[1:-1])
    if '://' in name or name.startswith('urn:'):
        return URIRef(name)
    prefix, _, rest = name.partition(':')
    table = dict(prefixes or {})
    table.update({p: str(n) for p, n in graph.namespaces()})
    if prefix == 'sh':
        return SH[rest]
    if prefix in table:
        return URIRef(table[prefix] + rest)
    raise PackageError(f'override names {name}, whose prefix {prefix}: is declared '
                       f'neither in the shapes nor in kms.yaml')


def _graph_layers(graph, prop, constraint):
    """The graph's reading of _layers: the attribute's shape, else its NGSI-LD
    value layers."""
    if (prop, constraint, None) in graph:
        return [prop]
    return [n for n in graph.objects(prop, SH.property)
            if (n, constraint, None) in graph
            and str(graph.value(n, SH.path) or '').startswith('https://uri.etsi.org/ngsi-ld/')]


def _value(raw, before):
    if isinstance(before, URIRef):
        return URIRef(str(raw))
    if isinstance(before, Literal) and before.datatype is not None:
        return Literal(str(raw).lower() if isinstance(raw, bool) else str(raw),
                       datatype=before.datatype)
    if isinstance(raw, bool):
        return Literal(raw)
    if isinstance(raw, int):
        return Literal(raw, datatype=XSD.integer)
    if isinstance(raw, float):
        return Literal(raw, datatype=XSD.decimal)
    return Literal(str(raw))


def apply_overrides(graph, overrides, prefixes=None, only=None):
    """Apply `overrides` to `graph` in place; [Applied] in order.

    `only` limits the search to these node shapes (assembly applies them file
    by file). A matched count of 0 means the override found nothing.
    """
    results = []
    for override in overrides:
        applied = Applied(override=override)
        results.append(applied)
        shape = _expand(graph, override.shape, prefixes)
        if (shape, None, None) not in graph or (only is not None and shape not in only):
            continue
        if override.deactivate and not override.path:
            applied.before = [str(o) for o in graph.objects(shape, SH.deactivated)]
            graph.set((shape, SH.deactivated, Literal(True)))
            applied.matched = 1
            continue
        chain = [_expand(graph, p, prefixes) for p in override.chain]
        properties = [p for p in graph.objects(shape, SH.property)
                      if (p, SH.path, chain[0]) in graph]
        exact = len(chain) > 1
        for step in chain[1:]:
            properties = [n for p in properties for n in graph.objects(p, SH.property)
                          if (n, SH.path, step) in graph]
        if override.deactivate:
            for prop in properties:
                graph.set((prop, SH.deactivated, Literal(True)))
            applied.matched = len(properties)
            continue
        constraint = _expand(graph, override.constraint, prefixes)
        for prop in properties:
            # A chain names the layer exactly; an attribute alone, every layer
            # beneath it (where an NGSI-LD value constraint sits).
            for holder in ([prop] if exact else _graph_layers(graph, prop, constraint)):
                for before in list(graph.objects(holder, constraint)):
                    applied.before.append(before.toPython() if isinstance(before, Literal)
                                          else str(before))
                    graph.remove((holder, constraint, before))
                    if not override.remove:
                        graph.add((holder, constraint, _value(override.value, before)))
                    applied.matched += 1
    return results


def unmatched(results):
    return [r for r in results if not r.matched]


def declared_prefixes(package_path):
    data = _descriptor(package_path)
    found = {}
    namespaces = data.get('namespaces')
    if isinstance(namespaces, dict):
        found.update({str(k): str(v) for k, v in namespaces.items()})
    return found


# -- contexts -----------------------------------------------------------------

def component_contexts(components):
    """{published url: local context value} of every component."""
    from .context import context_config, local_context_value

    table = {}
    for component in components:
        config = context_config(component.root)
        value = local_context_value(component.root, config)
        if config.declared and value is not None:
            table[config.published] = value
    return table


def inline_contexts(value, table):
    """`value` (an @context) with every URL of `table` replaced by its content."""
    if isinstance(value, str) and value in table:
        return table[value]
    if isinstance(value, list):
        return [inline_contexts(item, table) for item in value]
    return value


def inline_document(document, table):
    entities = document if isinstance(document, list) else [document]
    swapped = False
    for entity in entities:
        if isinstance(entity, dict) and '@context' in entity:
            replaced = inline_contexts(entity['@context'], table)
            if replaced != entity['@context']:
                entity['@context'] = replaced
                swapped = True
    return swapped


__all__ = ['Component', 'Override', 'Applied', 'declared', 'declares_components',
           'resolve', 'extract', 'apply_overrides', 'unmatched', 'refuse_write',
           'component_for_file', 'component_contexts', 'inline_document',
           'inline_contexts', 'cache_dir', 'remove_tree']


# -- overrides on the text: the effective component ---------------------------
#
# The editor reads shapes as text (rdfio/blocks.py) -- the value a page shows,
# the line a click opens. An override applied only to the graph would leave
# every page showing the component's value. So an override is applied the way
# an edit in the editor is, to a copy of the component's file: the EFFECTIVE
# component, `.semforge/components/<name>-<digest>+<overrides>/`. Graph, pages,
# validation and the assembled package all read that copy; the verified one
# beside it stays as the archive holds it.

SH_IRI = 'http://www.w3.org/ns/shacl#'


def _iri(name, table):
    name = str(name).strip()
    if name.startswith('<') and name.endswith('>'):
        return name[1:-1]
    if '://' in name or name.startswith('urn:'):
        return name
    prefix, _, rest = name.partition(':')
    if prefix == 'sh':
        return SH_IRI + rest
    if prefix in table:
        return table[prefix] + rest
    return name


def _sh(constraint):
    """`sh:maxInclusive` however the override names it."""
    text = str(constraint)
    return 'sh:' + text[len(SH_IRI):] if text.startswith(SH_IRI) else \
        (text if text.startswith('sh:') else 'sh:' + text.split(':')[-1])


def _turtle(raw, before):
    """`raw` written the way the value it replaces was written."""
    import re

    if isinstance(raw, bool):
        return 'true' if raw else 'false'
    if before.startswith(('"', "'")):
        _, typed, suffix = before.rpartition('^^')
        if typed and suffix and not suffix.startswith('<'):
            # A prefixed datatype, written as the replaced value writes it.
            return Literal(str(raw)).n3() + '^^' + suffix
        old = _literal(before)
        if old is None:
            return Literal(str(raw)).n3()
        return Literal(str(raw), lang=old.language,
                       datatype=None if old.language else old.datatype).n3()
    if re.match(r'^[+-]?\d+$', before) and isinstance(raw, float):
        return repr(raw)
    if re.match(r'^[+-]?\d*\.\d+$', before):
        return f'{raw}.0' if isinstance(raw, int) else str(raw)
    if re.match(r'^[+-]?(\d+\.?\d*|\.\d+)[eE]', before):
        return f'{float(raw)!r}'.replace('e', 'E') if isinstance(raw, (int, float)) \
            else str(raw)
    return str(raw)


def _literal(token):
    """The literal a Turtle token writes, or None (prefixed datatypes as full IRIs
    cannot be resolved here, so a typed one is read with its suffix as written)."""
    import re

    from rdflib import Graph

    head, _, tail = token.rpartition('^^') if '^^' in token else (token, '', '')
    try:
        parsed = Graph().parse(data=f'<urn:s> <urn:p> {head} .', format='turtle')
        value = next(iter(parsed.objects()))
    except Exception:                              # noqa: BLE001 -- not a literal we can read
        return None
    if tail:
        iri = tail[1:-1] if tail.startswith('<') else None
        if iri is None and re.match(r'^xsd:\w+$', tail):
            iri = 'http://www.w3.org/2001/XMLSchema#' + tail[4:]
        if iri is not None:
            return Literal(str(value), datatype=URIRef(iri))
    return value if isinstance(value, Literal) else None


def _sh_name(table, local_name):
    prefix = next((p for p, n in table.items() if n == SH_IRI), None)
    return f'{prefix}:{local_name}' if prefix is not None else f'<{SH_IRI}{local_name}>'


def _follow(groups, chain, table):
    """The blocks reached by a chain of expanded paths, every one of them."""
    current = groups
    reached = []
    for depth, step in enumerate(chain):
        reached = [g for g in current if g.path and _iri(g.path, table) == step]
        if depth < len(chain) - 1:
            current = [child for g in reached for child in g.children]
    return reached


NGSILD_IRI = 'https://uri.etsi.org/ngsi-ld/'


def _layers(blocks, name, table):
    """Where an override naming only the attribute applies: the attribute's own
    property shape when it carries the constraint, else its NGSI-LD value
    layers (ngsi-ld:hasValue, hasObject, ...) that do. Never a sub-property
    such as an OPC UA Property of the attribute: that is a constraint of its
    own, named by a chain."""
    out = []
    for block in blocks:
        if block.parameter(name):
            out.append(block)
            continue
        out.extend(child for child in block.children
                   if child.parameter(name) and child.path
                   and _iri(child.path, table).startswith(NGSILD_IRI))
    return out


def apply_to_text(text, overrides, prefixes=None):
    """(new text, [(matched, [before])] per override) for one Turtle file."""
    from ..rdfio.blocks import add_parameter, property_blocks, remove_parameter, set_parameter
    from ..rdfio.turtle_index import TurtleIndex, _prefixes

    results = []
    for override in overrides:
        file_prefixes, _ = _prefixes(text)
        table = dict(prefixes or {})
        table.update(file_prefixes)
        # Every statement about the shape: Turtle lets a file say more about it
        # in a second statement, and a constraint may be in either (#1441).
        subject = str(_iri(override.shape, table))
        blocks = [b for b in TurtleIndex(text).blocks if b.subject == subject]
        if not blocks:
            results.append((0, []))
            continue
        if override.deactivate and not override.chain:
            block = blocks[0]
            end = block.end - 1
            while end > block.start and text[end] != '.':
                end -= 1
            at = end
            while at > block.start and text[at - 1].isspace():
                at -= 1
            text = text[:at] + f' ;\n    {_sh_name(table, "deactivated")} true' + text[at:]
            results.append((1, []))
            continue
        chain = [_iri(p, table) for p in override.chain]
        name = _sh(override.constraint)
        matched, before = 0, []
        # From the last statement to the first: an edit moves only what follows it.
        for block in sorted(blocks, key=lambda b: b.start, reverse=True):
            targets = _follow(property_blocks(text, block), chain, table)
            if override.deactivate:
                for target in sorted(targets, key=lambda b: b.start, reverse=True):
                    text = add_parameter(text, target, 'sh:deactivated', 'true')
                matched += len(targets)
                continue
            holders = targets if len(chain) > 1 else _layers(targets, name, table)
            located = [(h, h.parameter(name)) for h in holders if h.parameter(name)]
            before = [value for _, (_, _, value) in located] + before
            for holder, _ in sorted(located, key=lambda item: item[1][0], reverse=True):
                if override.remove:
                    text = remove_parameter(text, holder, name)
                else:
                    text = set_parameter(text, holder, name,
                                         _turtle(override.value, holder.parameter(name)[2]))
            matched += len(located)
        results.append((matched, [] if override.deactivate else before))
    return text, results


# Raised when the way overrides are applied changes: copies made before are not reused.
EFFECTIVE_VERSION = 3


def _overrides_key(overrides, prefixes=None):
    """What the copy with overrides applied depends on: the overrides, the
    prefixes kms.yaml expands their names with, and how they are applied."""
    import json

    entries = [[o.shape, o.chain, o.constraint, repr(o.value), o.remove, o.deactivate]
               for o in overrides]
    keyed = [EFFECTIVE_VERSION, entries, sorted((prefixes or {}).items())]
    return hashlib.sha256(json.dumps(keyed).encode('utf-8')).hexdigest()[:12]


def effective(package_path, components, overrides):
    """Point each component's `root` at its effective tree; [Applied] per override.

    Components must be extracted (resolve/extract). Built once per set of
    overrides, read-only like the verified tree it is copied from.
    """
    import json

    from .conformance import check

    totals = [Applied(override=o) for o in overrides]
    if not overrides:
        return totals
    prefixes = declared_prefixes(package_path)
    key = _overrides_key(overrides, prefixes)
    for component in components:
        pristine = cache_dir(package_path, component)
        target = f'{pristine}+{key}'
        record = os.path.join(target, '.overrides.json')
        if os.path.isfile(record):
            with open(record, encoding='utf-8') as handle:
                found = json.load(handle)
        else:
            partial = target + '.partial'
            remove_tree(partial)
            shutil.copytree(pristine, partial)
            _writable(partial)
            found = [[0, []] for _ in overrides]
            for rel in check(partial, parse=False).roles.get('shacl', []):
                where = os.path.join(partial, rel)
                with open(where, encoding='utf-8') as handle:
                    text = handle.read()
                new, results = apply_to_text(text, overrides, prefixes)
                if new != text:
                    with open(where, 'w', encoding='utf-8') as handle:
                        handle.write(new)
                for at, (matched, before) in enumerate(results):
                    found[at][0] += matched
                    found[at][1].extend(before)
            with open(os.path.join(partial, '.overrides.json'), 'w', encoding='utf-8') as handle:
                json.dump(found, handle)
            _read_only(partial)
            remove_tree(target)
            os.rename(partial, target)
            prune(package_path, component, keep=target)
        component.root = target
        for at, (matched, before) in enumerate(found):
            totals[at].matched += matched
            totals[at].before.extend(before)
    return totals
