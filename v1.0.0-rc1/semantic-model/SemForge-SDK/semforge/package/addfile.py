# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Put a file into a role of a package: `semforge add` (#1329).

A role is one file or one directory of files (contracts/kms-package). The file
is always added as a file of its own: into the role's directory, or, when the
role is one file with content, into a directory that the file becomes, with
the old file kept in it under its name.

Nothing is changed before the result is known to load. The change is made in
a copy of the package beside it (so that a component's relative path still
resolves), loaded and checked there; only then are the same few steps done to
the package itself. A refusal raises `Refused` and leaves the package as it
was.
"""

import json
import os
import shutil
import tempfile
from dataclasses import dataclass, field

from rdflib import OWL, RDF, RDFS, Graph, Namespace, URIRef

from . import loader

SH = Namespace('http://www.w3.org/ns/shacl#')

# What each role is called on the command line, and the loader's name for it
ROLES = {'knowledge': 'knowledge', 'shacl': 'shapes', 'model': 'model'}
TURTLE = ('.ttl',)
JSON = loader.MODEL_SUFFIXES
# Never copied into the check's copy: caches and the history of the checkout
SKIPPED = ('.semforge', '.git')


class Refused(Exception):
    """The file cannot be added; the package was not changed."""


@dataclass
class Plan:
    """Where the file goes, and the role file that becomes a directory first."""
    role: str                  # knowledge | shacl | model
    target: str                # the file's path in the package, once added
    directory: str             # the role's directory
    moved: tuple = ()          # (role file, its path in the new directory)
    dropped: str = ''          # an empty role file, replaced by the directory


@dataclass
class Report:
    plan: Plan
    added: list = field(default_factory=list)      # what the file declares
    errors: list = field(default_factory=list)     # `semforge check` errors after it
    new_violations: list = field(default_factory=list)


def _relative(package, path):
    return os.path.relpath(path, package)


def _parse(path, role):
    """The file's content in the role's format, or Refused saying why."""
    name = os.path.basename(path)
    if role == 'model':
        if not name.endswith(JSON):
            raise Refused(f'{name}: the model takes JSON-LD ({" or ".join(JSON)} files) '
                          f'with NGSI-LD entities')
        try:
            with open(path, encoding='utf-8') as handle:
                document = json.load(handle)
        except json.JSONDecodeError as exc:
            raise Refused(f'{name}:{exc.lineno}: not JSON: {exc.msg}') from None
        entities = document.get('@graph', document) if isinstance(document, dict) else document
        entities = entities if isinstance(entities, list) else [entities]
        if not entities or not all(isinstance(e, dict) and e.get('id') and e.get('type') for e in entities):
            raise Refused(f'{name}: the model takes NGSI-LD entities, each with an "id" and a "type"')
        return entities
    if not name.endswith(TURTLE):
        what = 'knowledge' if role == 'knowledge' else 'shacl'
        raise Refused(f'{name}: {what} takes Turtle (.ttl files)')
    graph = Graph()
    try:
        graph.parse(path, format='turtle')
    except Exception as exc:                       # noqa: BLE001 -- rdflib raises several kinds
        detail = ' '.join(str(exc).split())
        raise Refused(f'{name}: not Turtle: {detail}') from None
    return graph


def _offline_contexts(package, source, entities):
    """Every context the entities name must be answered without the network:
    the package's own published context, or one SemForge has vendored. A
    load would otherwise fetch it, and a package must load offline."""
    from .context import context_config, vendored_context

    published = context_config(package).published
    for entity in entities:
        value = entity.get('@context')
        for url in value if isinstance(value, list) else [value]:
            if isinstance(url, str) and url != published and vendored_context(url) is None:
                raise Refused(f'{os.path.basename(source)}: the entity {entity["id"]} names the context '
                              f'{url}, which the package cannot answer offline; its context is '
                              f'{published or "context.jsonld"}')


def _is_empty(path):
    """A role file with nothing in it: no triples, or no entities."""
    try:
        if path.endswith(JSON):
            with open(path, encoding='utf-8') as handle:
                document = json.load(handle)
            entities = document.get('@graph', document) if isinstance(document, dict) else document
            return not entities
        graph = Graph()
        graph.parse(path, format='turtle')
        return len(graph) == 0
    except Exception:                              # noqa: BLE001 -- unreadable is not empty
        return False


def _role_directory_for(role_file):
    """The directory a role file becomes: knowledge.ttl -> knowledge/,
    model/model-instance.jsonld -> model/model-instance/."""
    parent, name = os.path.split(role_file)
    stem = os.path.splitext(name)[0]
    if stem == 'model':                            # model.jsonld: model/ is the umbrella
        stem = 'model-instance'
    return os.path.join(parent, stem)


def plan(package, path, role):
    """Where `path` goes in the package at `package`; Refused on a name clash."""
    documents = loader._documents_for(package, ROLES[role], loader.DEFAULTS[ROLES[role]])
    name = os.path.basename(path)
    if not documents:
        raise Refused(f'the package has no {role} to add to')
    first = documents[0]
    single = len(documents) == 1 and os.path.basename(first) in \
        loader.DEFAULTS[ROLES[role]] + ['instance.jsonld']
    if single:
        directory = _role_directory_for(first)
        if os.path.exists(directory):
            raise Refused(f'{_relative(package, directory)} exists beside {_relative(package, first)}')
        if _is_empty(first):
            return Plan(role, os.path.join(directory, name), directory, dropped=first)
        kept = os.path.join(directory, os.path.basename(first))
        if os.path.basename(first) == name:
            raise Refused(f'{name} is already in the {role}: {_relative(package, first)}')
        return Plan(role, os.path.join(directory, name), directory, moved=(first, kept))
    directory = os.path.dirname(first)
    target = os.path.join(directory, name)
    if os.path.exists(target):
        raise Refused(f'{name} is already in the {role}: {_relative(package, target)}')
    return Plan(role, target, directory)


def _apply(package, source, step):
    """Make the plan's change in the package at `package` (paths of `step`
    are relative to it)."""
    def at(relative):
        return os.path.join(package, relative)
    if step.dropped:
        os.remove(at(step.dropped))
    if step.moved:
        os.makedirs(at(step.directory), exist_ok=True)
        os.rename(at(step.moved[0]), at(step.moved[1]))
    os.makedirs(at(step.directory), exist_ok=True)
    shutil.copyfile(source, at(step.target))


def _undo(package, step):
    def at(relative):
        return os.path.join(package, relative)
    if os.path.exists(at(step.target)):
        os.remove(at(step.target))
    if step.moved and os.path.exists(at(step.moved[1])):
        os.rename(at(step.moved[1]), at(step.moved[0]))
    if os.path.isdir(at(step.directory)) and not os.listdir(at(step.directory)):
        os.rmdir(at(step.directory))


def _relative_plan(package, step):
    return Plan(step.role, _relative(package, step.target), _relative(package, step.directory),
                tuple(_relative(package, p) for p in step.moved),
                _relative(package, step.dropped) if step.dropped else '')


def _declared(content, role):
    """What the file declares: classes and properties, shapes, or entities by type."""
    if role == 'model':
        counts = {}
        for entity in content:
            types = entity['type'] if isinstance(entity['type'], list) else [entity['type']]
            for kind in types:
                counts[kind] = counts.get(kind, 0) + 1
        return [f'{count} {kind}' for kind, count in sorted(counts.items())]

    def names(subjects):
        return sorted(s.n3(content.namespace_manager) for s in subjects)
    if role == 'knowledge':
        classes = set(content.subjects(RDF.type, OWL.Class)) | set(content.subjects(RDF.type, RDFS.Class))
        properties = set()
        for kind in (OWL.ObjectProperty, OWL.DatatypeProperty, OWL.AnnotationProperty, RDF.Property):
            properties |= set(content.subjects(RDF.type, kind))
        return [f'class {n}' for n in names(_named(classes))] + \
               [f'property {n}' for n in names(_named(properties))]
    shapes = set(content.subjects(RDF.type, SH.NodeShape)) | set(content.subjects(RDF.type, SH.PropertyShape))
    rules = set(content.subjects(RDF.type, SH.SPARQLRule)) | set(content.objects(None, SH.rule))
    return [f'shape {n}' for n in names(_named(shapes))] + [f'rule {n}' for n in names(_named(rules))]


def _named(nodes):
    """Only what has a name: a blank node is part of something else"""
    return {n for n in nodes if isinstance(n, URIRef)}


def _sibling_copy(package):
    """A copy of the package beside it, without caches."""
    holder = tempfile.mkdtemp(prefix='.semforge-add-', dir=os.path.dirname(os.path.abspath(package)))
    copy = os.path.join(holder, os.path.basename(os.path.abspath(package)))
    shutil.copytree(package, copy, symlinks=True, ignore=shutil.ignore_patterns(*SKIPPED))
    return holder, copy


def add(package, source, role, dry_run=False, check=None, violations=None):
    """Add `source` to `role` of the package; the Report of what it changed.

    `check(package) -> [error text]` and `violations(package) -> {key: text}`
    are the command's own checks, passed in so this module holds no CLI.
    Raises Refused, with nothing changed, when the file cannot be added."""
    if role not in ROLES:
        raise Refused(f'unknown role {role}: one of {", ".join(ROLES)}')
    if not os.path.isfile(source):
        raise Refused(f'{source}: no such file')
    content = _parse(source, role)
    if role == 'model':
        _offline_contexts(package, source, content)
    step = _relative_plan(package, plan(package, source, role))
    before = violations(loader.load(package)) if violations else {}
    holder, copy = _sibling_copy(package)
    try:
        _apply(copy, source, step)
        try:
            changed = loader.load(copy)
        except Exception as exc:                   # noqa: BLE001 -- whatever stops the load
            detail = ' '.join(str(exc).split()) or type(exc).__name__
            raise Refused(f'the package does not load with {os.path.basename(source)}: {detail}') from None
        report = Report(step, added=_declared(content, role))
        report.errors = check(changed) if check else []
        if violations:
            after = violations(changed)
            report.new_violations = [after[k] for k in sorted(after) if k not in before]
    finally:
        shutil.rmtree(holder, ignore_errors=True)
    if not dry_run:
        try:
            _apply(package, source, step)
        except OSError as exc:
            _undo(package, step)
            raise Refused(f'could not write the package: {exc}') from None
    return report
