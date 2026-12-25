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

"""Any package, written in the one layout everything downstream reads.

Nothing downstream knows components, nor where contracts/kms-package lets a
package keep its roles: shacl2flink, the dataservice, the bridges read
knowledge, shapes and a model. So the SDK resolves both here, once, and what
they read is an ordinary package in a fixed layout:

    <out>/
    ├── kms.yaml            format: 1, assembledFrom: every digest
    ├── context.jsonld      the package's context, components' inlined
    ├── knowledge/          <component>--<file>.ttl ... <package>--<file>.ttl
    ├── shacl/              the same, with the overrides applied
    ├── model-instance.jsonld   every entity, each naming one published context
    └── vocabulary/ngsild.ttl

Every file is copied byte for byte from the components as the package reads
them: overrides are already applied to their text (components.effective). The examples are not copied: they
are the composite's tests, run there (`semforge test`); the assembled package
is what is deployed.

A plain package (no components) is only laid out again: its files are copied,
its model documents become one model-instance.jsonld, and its entities are
not changed -- not even their context (openspec gh-1328-kms-deployer).
"""

import json
import os
import shutil
from dataclasses import dataclass, field

from ..errors import PackageError
from . import components as comp
from .conformance import check


@dataclass
class Assembled:
    path: str
    name: str
    version: str
    digest: str
    sources: list = field(default_factory=list)     # (name, version, digest)
    overrides: list = field(default_factory=list)   # [components.Applied]


def _roles(root):
    report = check(root, parse=False)
    return report.roles


def _target(out, role, owner, rel):
    return os.path.join(out, role, f'{owner}--{os.path.basename(rel)}')


def _published(root, components):
    from .context import context_config

    own = context_config(root)
    if own.declared or not components:
        return own.published, own
    published = {context_config(c.root).published for c in components} - {''}
    if len(published) == 1:
        return published.pop(), None
    raise PackageError('the package declares no published context and its components '
                       'name several; declare `context: published:` in kms.yaml')


def assemble(root, out, inline_context=False):
    """Write the flat package for `root` into `out`. Returns Assembled.

    The entities name the package's published context -- which shacl2flink
    and the broker fetch, so it must be served. With `inline_context` each
    entity carries the context itself instead: deployable before it is
    published (a new package's context usually is not yet).
    """
    from ruamel.yaml import YAML

    from .context import context_config, local_context_value

    root = os.path.abspath(root)
    report = check(root)
    if not report.ok:
        raise PackageError('the package does not verify:\n' +
                           '\n'.join(f'  - {p}' for p in report.problems))
    if os.path.exists(out) and os.listdir(out):
        raise PackageError(f'{out} exists and is not empty')
    plain = not comp.declares_components(root)
    if plain:
        # Only laid out again: the entities as the package wrote them.
        components, overrides, inline_context = [], [], False
    else:
        components = comp.resolve(root)
        _, overrides, _ = comp.declared(root)
    # The components as the package reads them: overrides applied to the text.
    applied = comp.effective(root, components, overrides)
    prefixes = comp.declared_prefixes(root)
    descriptor = comp._descriptor(root)

    published, own_config = _published(root, components)
    os.makedirs(out, exist_ok=True)
    entities = []
    try:
        layers = [(c.name, c.root, True) for c in components] + \
                 [(report.name, root, False)]
        for owner, where, _ in layers:
            roles = _roles(where)
            for role in ('knowledge', 'shacl', 'model-instance'):
                for rel in roles.get(role, []):
                    source = os.path.join(where, rel)
                    if role == 'model-instance':
                        entities.extend(_model(source, where, published))
                        continue
                    target = _target(out, role, owner, rel)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    shutil.copyfile(source, target)
        missing = comp.unmatched(applied)
        if missing:
            raise PackageError('override(s) matching nothing: ' +
                               '; '.join(a.override.describe() for a in missing))

        # The context: the package's own with the components' inlined, so the
        # assembled package resolves without them; else the component's own.
        table = comp.component_contexts(components)
        if own_config is not None:
            value = local_context_value(root, own_config)
        else:
            owner = next(c for c in components
                         if context_config(c.root).published == published)
            value = local_context_value(owner.root)
        if value is None and not plain:
            raise PackageError('no local context to assemble: declare context.local')
        if own_config is not None:
            # Every entity now names the package's context, so it must say what
            # the components' contexts say: those it does not name already
            # come first, its own terms after them.
            named = json.dumps(value)
            missing = [table[url] for url in table if url not in named]
            if missing:
                value = _merged(missing + [value])
        if not plain:
            entities = _fold(entities)
        if value is not None:
            flat_context = comp.inline_contexts(value, table)
            with open(os.path.join(out, 'context.jsonld'), 'w', encoding='utf-8') as handle:
                json.dump({'@context': flat_context}, handle, indent=2)
                handle.write('\n')
        if inline_context:
            for entity in entities:
                value = entity.get('@context') if isinstance(entity, dict) else None
                if value == published:
                    entity['@context'] = flat_context
                elif isinstance(value, list) and published in value:
                    # The published URL replaced in place, the entity's other
                    # contexts kept, each URL once.
                    at = value.index(published)
                    entity['@context'] = _merged(value[:at] + [flat_context] + value[at + 1:])
        # One model file: shacl2flink reads model-instance.jsonld, not a directory.
        with open(os.path.join(out, 'model-instance.jsonld'), 'w', encoding='utf-8') as handle:
            json.dump(entities, handle, indent=2, ensure_ascii=False)
            handle.write('\n')

        ngsild = _vocabulary(root, descriptor, components, out)

        namespaces = {}
        for component in components:
            namespaces.update(comp.declared_prefixes(component.root))
        namespaces.update(prefixes)
        data = {'name': report.name, 'version': report.version, 'format': 1}
        if value is not None:
            data['context'] = {'local': 'context.jsonld', 'published': published}
        if namespaces:
            data['namespaces'] = namespaces
        if ngsild:
            data['ngsild'] = ngsild
        data['assembledFrom'] = {
            'package': {'name': report.name, 'version': report.version,
                        'digest': report.digest},
            'components': [{'name': c.name, 'version': c.version, 'digest': c.digest}
                           for c in components],
            'overrides': [a.override.describe() for a in applied],
            'context': 'inline' if inline_context else 'published',
        }
        with open(os.path.join(out, 'kms.yaml'), 'w', encoding='utf-8') as handle:
            handle.write(f'# Assembled by `semforge assemble` from {report.name} '
                         f'{report.version}{"" if plain else " and its components"}. '
                         f'Do not edit:\n'
                         f'# change the package and assemble again.\n')
            writer = YAML()
            writer.default_flow_style = False
            writer.width = 4096
            writer.dump(data, handle)
    except Exception:
        shutil.rmtree(out, ignore_errors=True)
        raise

    # Its layout, not its documents again: they are the package's, parsed by
    # the check above (parsing is nearly all of an assembly's time).
    flat = check(out, parse=False)
    if not flat.ok:
        problems = '\n'.join(f'  - {p}' for p in flat.problems)
        shutil.rmtree(out, ignore_errors=True)
        raise PackageError(f'the assembled package does not verify:\n{problems}')
    return Assembled(path=os.path.abspath(out), name=flat.name, version=flat.version,
                     digest=flat.digest,
                     sources=[(c.name, c.version, c.digest) for c in components],
                     overrides=applied)


def _model(source, where, published):
    """The entities of a model document, each naming `published` where it named
    its owner's context."""
    from .context import context_config

    with open(source, encoding='utf-8') as handle:
        document = json.load(handle)
    if isinstance(document, dict) and '@graph' in document:
        shared = document.get('@context')
        document = [dict(e, **({'@context': shared} if shared and '@context' not in e
                               else {})) for e in document['@graph']]
    entities = document if isinstance(document, list) else [document]
    own = context_config(where).published
    if own and own != published:
        for entity in entities:
            if not isinstance(entity, dict):
                continue
            value = entity.get('@context')
            if value == own:
                entity['@context'] = published
            elif isinstance(value, list):
                entity['@context'] = [published if v == own else v for v in value]
    return entities


def _fold(entities):
    """One entity per id: what the package adds to a component's entity (an
    entity of the same id in its own model, components/editor) joins it. A
    broker creates an entity once; in RDF the two were already one."""
    out, by_id = [], {}
    for entity in entities:
        key = entity.get('id') or entity.get('@id') if isinstance(entity, dict) else None
        if key is None or key not in by_id:
            if key is not None:
                by_id[key] = entity
            out.append(entity)
            continue
        base = by_id[key]
        for name, value in entity.items():
            if name in ('id', '@id', '@context'):
                continue
            if name in ('type', '@type'):
                # A type the package adds (a subclass): the entity has both.
                old = base.get(name)
                types = (old if isinstance(old, list) else [old] if old else []) + \
                    [t for t in (value if isinstance(value, list) else [value])
                     if t not in (old if isinstance(old, list) else [old])]
                base[name] = types[0] if len(types) == 1 else types
                continue
            if name not in base:
                base[name] = value
            else:
                old = base[name] if isinstance(base[name], list) else [base[name]]
                new = value if isinstance(value, list) else [value]
                base[name] = old + new
    return out


def context_setting(root):
    """`assemble: {context: inline|published}` from kms.yaml, or ''."""
    setting = comp._descriptor(root).get('assemble')
    value = setting.get('context') if isinstance(setting, dict) else None
    return value if value in ('inline', 'published') else ''


def _merged(values):
    """One @context array from several: each one's entries in order, a context
    URL named once -- JSON-LD processors refuse a URL included twice (the
    NGSI-LD core context is in every package's)."""
    out, seen = [], set()
    for value in values:
        for entry in value if isinstance(value, list) else [value]:
            if isinstance(entry, str):
                if entry in seen:
                    continue
                seen.add(entry)
            out.append(entry)
    return out


def assemble_and_pack(root, parent, inline_context=False):
    """Assemble into `<parent>/<name>-<version>/` and pack it beside as
    `<name>-<version>.kms.zip`: the single package. (Assembled, Packed)."""
    from .archive import pack, default_name

    report = check(root, parse=False)
    folder = os.path.join(parent, f'{report.name}-{report.version}')
    if os.path.exists(folder) and os.listdir(folder):
        raise PackageError(f'{folder} exists and is not empty')
    assembled = assemble(root, folder, inline_context)
    packed = pack(folder, output=os.path.join(parent, default_name(check(folder, parse=False))))
    return assembled, packed


def _vocabulary(root, descriptor, components, out):
    """The ngsild setting of the assembled package, copying a local file."""
    candidates = [(root, descriptor)] + [(c.root, comp._descriptor(c.root))
                                         for c in components]
    for where, data in candidates:
        ngsild = data.get('ngsild')
        source = ngsild.get('source') if isinstance(ngsild, dict) else ngsild
        if not source:
            continue
        if str(source).startswith(('http://', 'https://')):
            return dict(ngsild) if isinstance(ngsild, dict) else {'source': source}
        target = os.path.join(out, 'vocabulary', 'ngsild.ttl')
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(os.path.join(where, source), target)
        return {'source': 'vocabulary/ngsild.ttl'}
    return None
