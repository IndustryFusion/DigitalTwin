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

"""The project itself, as a tree: what this package is and how it is set up.

The three views answer what the package SAYS -- its constraints, its data, its
vocabulary. None of them answered what the package IS. Two directories called
`test` are not the same project, and nothing on screen separated them: no
settings, no status, no way to change either.

So a fourth view, above the other three, holding the answers in one place:

  * which package, spelled out -- the name it declares, the path it is at, and
    why that directory counted as one;
  * its settings, each one editable in place, keeping the comments that say
    what it decides;
  * what it is made of -- which file or directory holds each role, how many
    documents, how many shapes, entities and cases.

Every row that names a place carries `file:line`, so clicking it opens the
line rather than the file.
"""

import os
from dataclasses import dataclass, field

from rdflib.namespace import RDF, SH

from ..expect.store import examples_root, load_expectations
from ..package import config, discover


@dataclass
class ProjectNode:
    # kind: group | setting | fact | entry
    kind: str
    label: str
    detail: str = ''
    value: str = ''
    key: str = ''              # the setting this row writes, when it writes one
    doc: str = ''              # what it decides
    editable: bool = False
    defined_at: str = ''       # file:line
    severity: str = ''
    folded: bool = False       # a group that starts folded in the Package view
    children: list = field(default_factory=list)


def _at(path, line):
    return f'{path}:{line}' if path and line else ''


def _manifest_detail(manifest):
    """What the manifest row says about the descriptor file."""
    if not os.path.isfile(manifest):
        return 'this package has no kms.yaml — editing a setting creates one'
    if os.path.basename(manifest) == config.CONFIG:
        return ''
    return 'the name before KMS packages had one; rename it to kms.yaml'


def _relative(package, path):
    try:
        return os.path.relpath(path, package.path)
    except ValueError:                             # different drive on Windows
        return path


def build_project(package):
    """The project card: identity, settings, components, contents."""
    return [_identity(package), _settings(package)] + _components(package) + \
        [_contents(package)]


def _components(package):
    """The components the package is built on, and what it overrides of them
    (package/components.py). Nothing for a package without any."""
    if not package.components:
        return []
    root = os.path.abspath(package.path)
    manifest = config.path_for(root)
    declared_at = config.locate(root, 'components')
    rows = []
    for component in package.components:
        files = sum(len(package.files(role)) - len([p for p in package.files(role)
                                                    if package.component_of(p) is None])
                    for role in ('knowledge', 'shapes', 'model'))
        rows.append(ProjectNode(
            kind='component', label=component.name, value=component.version,
            key=component.name,
            detail=f'read-only · {component.digest[:19]}… · {component.source} · '
                   f'{files} file(s). Replace it with `semforge component update '
                   f'{component.name} <archive>`.',
            defined_at=_at(manifest, declared_at)))
    node = ProjectNode(kind='components', label='Components', value=str(len(rows)),
                       detail='packages this one is built on: vendored, pinned by '
                              'digest, never written',
                       defined_at=_at(manifest, declared_at))
    node.children = rows
    groups = [node]
    if package.overrides:
        at = config.locate(root, 'overrides')
        children = []
        for applied in package.overrides:
            if applied.matched:
                detail = 'replaces ' + (', '.join(map(str, applied.before)) or '—')
                severity = ''
            else:
                detail = 'matches nothing in the components — remove it or point it ' \
                         'at what replaced the constraint'
                severity = 'error'
            if applied.override.reason:
                detail += f' · {applied.override.reason}'
            children.append(ProjectNode(
                kind='override', label=applied.override.describe(), detail=detail,
                key=str(applied.override.index),
                severity=severity, defined_at=_at(manifest, at)))
        group = ProjectNode(
            kind='overrides', label='Overrides', value=str(len(children)),
            detail='component constraints this package replaces, removes or '
                   'switches off (`semforge override`)',
            severity='error' if any(c.severity for c in children) else '',
            defined_at=_at(manifest, at))
        group.children = children
        groups.append(group)
    return groups


def _identity(package):
    root = os.path.abspath(package.path)
    found, why, _ = discover.describe(root)
    manifest = config.path_for(root)
    declared = config.read(root)

    name = declared.get('name') or os.path.basename(root)
    rows = [
        ProjectNode(kind='setting', label='name', value=str(name),
                    key='name', editable=True,
                    doc=next(doc for key, _, doc in config.SPEC
                             if key == 'name'),
                    detail='' if declared.get('name')
                           else 'not declared — the directory name',
                    defined_at=_at(manifest, config.locate(root, 'name'))),
        ProjectNode(kind='fact', label='path', value=root,
                    detail='where it is on disk'),
        ProjectNode(kind='fact', label='recognised by', value=why or '—',
                    detail='what made this directory a package'),
        ProjectNode(
            kind='fact', label='manifest',
            value=os.path.basename(manifest) if os.path.isfile(manifest) else '(none)',
            detail=_manifest_detail(manifest),
            defined_at=_at(manifest, 1) if os.path.isfile(manifest) else ''),
    ]
    # Its own kind, not `group`: it is the row that NAMES the project, so it
    # is where a project-level action belongs. Buried in a submenu behind a
    # "new folder" icon, Delete project was a button nobody could find.
    node = ProjectNode(kind='project', label='Project', detail=str(name))
    node.children = rows
    return node


def _settings(package):
    root = os.path.abspath(package.path)
    manifest = config.path_for(root)
    rows = []
    for setting in config.settings(root):
        if setting.key == 'name':
            continue                      # shown under Project, where it reads
        detail = setting.doc
        severity = ''
        if not setting.value:
            # Only where absence actually costs something. A missing published
            # context is not a style question: the platform cannot fetch it.
            if setting.key == 'context.published':
                severity = 'warning'
                detail = 'not declared — the platform has no URL to fetch ' \
                         'the context from. ' + setting.doc
            elif setting.default:
                detail = f'not declared — {setting.default} applies. {setting.doc}'
            else:
                detail = 'not declared. ' + setting.doc
        rows.append(ProjectNode(
            kind='setting', label=setting.label,
            value=setting.value or '—', key=setting.key,
            doc=setting.doc, editable=setting.editable, detail=detail,
            severity=severity,
            defined_at=_at(manifest, setting.line)))

    # Prefixes are a package-wide table, so what the artifacts say about it
    # belongs on the row that shows it -- not in a command nobody runs.
    trouble = _prefix_findings(package)

    for collection in config.collections(root):
        detail = collection.doc
        severity = ''
        if collection.key == 'namespaces' and trouble:
            severity = 'error' if any(f.severity == 'error' for f in trouble) \
                else 'warning'
            detail = f'{len(trouble)} disagreement(s) — ' + trouble[0].message
        group = ProjectNode(
            kind='namespaces' if collection.key == 'namespaces' else 'fact',
            label=collection.label,
            value=f'{len(collection.entries)}', doc=collection.doc,
            detail=detail, severity=severity,
            defined_at=_at(manifest, config.locate(root, collection.key)))
        from ..package.prefixes import STANDARD

        if collection.key != 'namespaces':
            group.children = [
                ProjectNode(kind='entry', label=name, value=value,
                            defined_at=_at(manifest, line))
                for name, value, line in collection.entries]
        else:
            from ..package.prefixes import context_prefixes

            group.children = _namespace_rows(
                collection, manifest, STANDARD, context_prefixes(root))
        rows.append(group)

    node = ProjectNode(kind='group', label='Settings',
                       detail=f'{config.CONFIG} — click the pencil to change one',
                       folded=True)
    node.children = rows
    return node


def _namespace_rows(collection, manifest, standard, from_context=None):
    """The package's own names, then the ones every package has.

    A name the package declares with the STANDARD IRI belongs with the
    standard ones -- it is the same name, and listing it above as if it were
    this package's vocabulary is what made `ngsild` look like two definitions.
    It keeps its file:line, because the line is still there and can go.
    """
    context = from_context or {}
    mine, restated = [], []
    for name, value, line in collection.entries:
        row = ProjectNode(
            kind='namespaceEntry', label=name, value=value,
            detail=_namespace_note('namespaces', name, value, context),
            defined_at=_at(manifest, line))
        (restated if standard.get(name) == value else mine).append(row)

    declared = {row.label for row in mine} | {row.label for row in restated}
    rest = [ProjectNode(kind='entry', label=name, value=namespace)
            for name, namespace in sorted(standard.items())
            if name not in declared]

    known = restated + rest
    if not known:
        return mine
    group = ProjectNode(
        kind='fact', label='standard names', value=str(len(known)),
        detail='known to every package. Declare one in kms.yaml only to '
               'call it something else.')
    group.children = sorted(known, key=lambda row: row.label)
    return mine + [group]


def _namespace_note(key, name, value, from_context=None):
    """What is worth saying about one declared name.

    A package that declares a standard name with the standard IRI is saying
    what the SDK already knows -- harmless, and a line that can go. Saying so
    beats leaving the reader to compare two lists.
    """
    if key != 'namespaces':
        return ''
    from ..package.prefixes import STANDARD

    if STANDARD.get(name) == value:
        return 'declared here as well, which changes nothing — the line can go'
    if name in STANDARD:
        return f'overrides the standard name, which is <{STANDARD[name]}>'
    # The other half of the table. A line that restates context.jsonld reads
    # as this package's own vocabulary and is not: removing it changes
    # nothing, and knowing that before clicking is the point.
    if (from_context or {}).get(name) == value:
        return 'context.jsonld names it too — this line changes nothing'
    return ''


def _prefix_findings(package):
    """What the artifacts say about the package's namespace table."""
    from ..package.prefixes import check

    try:
        return check(package)
    except Exception:                              # noqa: BLE001
        return []                                  # `semforge prefixes` tells it better


def _contents(package):
    """What the package is made of, counted."""
    shapes = len(set(package.shapes.subjects(RDF.type, SH.NodeShape)))
    properties = len(list(package.shapes.triples((None, SH.property, None))))
    classes = len(set(package.knowledge.subjects(RDF.type, None)))
    entities = len(set(package.model.subjects(RDF.type, None)))

    rows = []
    for role, plural in (('knowledge', 'document'), ('shapes', 'document'),
                         ('model', 'document')):
        files = package.files(role)
        where = _relative(package, files[0]) if len(files) == 1 else \
            os.path.dirname(_relative(package, files[0])) + os.sep
        rows.append(ProjectNode(
            kind='fact', label=role, value=where,
            detail=f'{len(files)} {plural}{"" if len(files) == 1 else "s"}',
            defined_at=f'{files[0]}:1'))

    rows.append(ProjectNode(kind='fact', label='shapes declared',
                            value=str(shapes),
                            detail=f'{properties} property constraint(s)'))
    rows.append(ProjectNode(kind='fact', label='knowledge terms',
                            value=str(classes)))
    rows.append(ProjectNode(kind='fact', label='entities in the model',
                            value=str(entities)))

    # The suite's own count, not a directory listing: examples/ also holds
    # the shared subobjects, which are not cases.
    try:
        declared = load_expectations(package.path).examples
    except Exception:                              # noqa: BLE001
        declared = []                              # the Entities & Test Cases view reports why
    suites = sorted({example.suite for example in declared if example.suite})
    where = examples_root(package.path)
    rows.append(ProjectNode(
        kind='fact', label='test cases', value=str(len(declared)),
        detail=f'{len(suites)} suite(s): {", ".join(suites)}' if suites
               else 'none — nothing proves a constraint can fire',
        severity='' if declared else 'warning',
        defined_at=f'{where}:1' if where and os.path.isdir(where) else ''))

    node = ProjectNode(kind='group', label='Contents',
                       detail=f'{shapes} shape(s) · {entities} entity(s) · '
                              f'{len(declared)} case(s)')
    node.children = rows
    return node
