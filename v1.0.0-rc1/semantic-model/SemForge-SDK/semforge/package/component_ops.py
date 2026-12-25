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

"""Adding, updating and removing components; declaring overrides (PoC).

Everything here edits `kms.yaml` the way config.py does: the block it changes
is rewritten, every other line -- and every comment -- stays as it was.

Updating is the point of components, so it reports what the new version does
to the package built on it, from the two versions side by side:

  * the semantic changes of the component's shapes (diff/model.py);
  * stale overrides: one that matches nothing any more, or whose constraint
    upstream changed since -- you replaced 100, upstream now says 110;
  * dangling references: a class, shape or property the package's own files
    name, that the old version declared and the new one does not.
"""

import os
import shutil
import tempfile
from dataclasses import dataclass, field

from rdflib import Graph, URIRef
from rdflib.namespace import RDF, RDFS, SH

from ..errors import PackageError
from . import components as comp
from .conformance import DESCRIPTOR, check


@dataclass
class UpdateReport:
    name: str
    old_version: str
    new_version: str
    old_digest: str
    new_digest: str
    changes: list = field(default_factory=list)         # diff Change
    stale: list = field(default_factory=list)           # str
    dangling: list = field(default_factory=list)        # str
    version: tuple = ()                                  # (old, new) of the package
    shapes: object = None                                # the new shapes, for display
    step: str = ''               # patch | minor | major | same | older | identical
    refused: str = ''            # why the update is not an update (nothing written)
    broken_rules: list = field(default_factory=list)    # str: own SPARQL naming what went
    broken_entities: list = field(default_factory=list)  # str: extended entities that went
    regressions: list = field(default_factory=list)     # str: examples that broke
    applied: bool = False
    offer: str = ''              # what would take it after all: downgrade | switch
    added_rules: list = field(default_factory=list)     # str: SPARQL rule shapes it adds
    removed_rules: list = field(default_factory=list)   # str: SPARQL rule shapes it drops

    @property
    def breaks(self):
        """What of the package's own layer no longer fits the new version."""
        return self.stale + self.dangling + self.broken_rules + self.broken_entities


# -- kms.yaml blocks ----------------------------------------------------------

def _descriptor_path(root):
    return os.path.join(root, DESCRIPTOR)


def _render(key, value):
    from io import StringIO

    from ruamel.yaml import YAML

    writer = YAML()
    writer.default_flow_style = False
    writer.width = 4096
    writer.indent(mapping=2, sequence=4, offset=2)
    out = StringIO()
    writer.dump({key: value}, out)
    return out.getvalue()


def write_block(root, key, value):
    """Replace the top-level `key:` block of kms.yaml (or append it); an empty
    value removes it."""
    where = _descriptor_path(root)
    with open(where, encoding='utf-8') as handle:
        lines = handle.read().splitlines(True)
    start = next((i for i, line in enumerate(lines)
                  if line.startswith(f'{key}:')), None)
    block = _render(key, value) if value else ''
    if start is None:
        if not block:
            return
        if lines and not lines[-1].endswith('\n'):
            lines[-1] += '\n'
        lines.append('\n' + block)
    else:
        end = start + 1
        while end < len(lines) and (not lines[end].strip() or lines[end][0] in ' \t-'):
            end += 1
        # Keep a blank line that separated the block from the next key.
        while end > start + 1 and not lines[end - 1].strip():
            end -= 1
        lines[start:end] = [block] if block else []
    with open(where, 'w', encoding='utf-8') as handle:
        handle.write(''.join(lines))


def _set_format(root, value):
    import re

    where = _descriptor_path(root)
    with open(where, encoding='utf-8') as handle:
        text = handle.read()
    if re.search(r'^format:', text, re.M):
        text = re.sub(r'^format:.*$', f'format: {value}', text, count=1, flags=re.M)
    else:
        text = text.rstrip('\n') + f'\nformat: {value}\n'
    with open(where, 'w', encoding='utf-8') as handle:
        handle.write(text)


def _entries(components):
    return [{'name': c.name, 'version': c.version, 'digest': c.digest, 'source': c.source}
            for c in components]


def _override_entry(o):
    entry = {'shape': o.shape}
    if o.path:
        entry['path'] = o.path
    if o.constraint:
        entry['constraint'] = o.constraint
    if o.deactivate:
        entry['deactivate'] = True
    elif o.remove:
        entry['remove'] = True
    else:
        entry['value'] = o.value
    if o.reason:
        entry['reason'] = o.reason
    return entry


# -- the own layer ----------------------------------------------------------

SCAFFOLD = {
    'knowledge.ttl': '# The package\'s own knowledge, on top of its components.\n'
                     '@prefix owl: <http://www.w3.org/2002/07/owl#> .\n'
                     '@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n',
    'shacl.ttl': '# The package\'s own shapes, on top of its components.\n'
                 '@prefix sh: <http://www.w3.org/ns/shacl#> .\n',
    'model-instance.jsonld': '[]\n',
}


def _scaffold(root):
    """Own role files where the package has none: new things are written there."""
    from .discover import has_role

    made = []
    for role, name in (('knowledge', 'knowledge.ttl'), ('shapes', 'shacl.ttl'),
                       ('model', 'model-instance.jsonld')):
        if not has_role(root, role):
            with open(os.path.join(root, name), 'w', encoding='utf-8') as handle:
                handle.write(SCAFFOLD[name])
            made.append(name)
    return made


def _archive_descriptor(archive):
    """The kms.yaml inside a verified archive, as a mapping."""
    import zipfile

    from ruamel.yaml import YAML

    with zipfile.ZipFile(archive) as packed:
        try:
            data = YAML(typ='safe').load(packed.read('kms.yaml')) or {}
        except KeyError:
            return {}
    return data if isinstance(data, dict) else {}


def _verified(archive):
    from .archive import verify

    result = verify(archive)
    if not result.ok:
        raise PackageError(f'{archive} does not verify: ' +
                           '; '.join(str(p) for p in result.problems[:3]))
    return result


# -- operations -------------------------------------------------------------

def _as_archive(source, scratch):
    """`source` itself when it is an archive; a package directory -- what the
    OPC UA tools write -- packed into `scratch` first."""
    from .archive import pack

    if not os.path.isdir(source):
        return source
    report = check(source)
    if not report.ok:
        raise PackageError(f'{source} is not a valid package: ' +
                           '; '.join(str(p) for p in report.problems[:3]))
    if comp._descriptor(source).get('components'):
        raise PackageError(f'{source} has components itself; add its assembled form')
    return pack(source, output=os.path.join(
        scratch, f'{report.name}-{report.version}.kms.zip')).path


def add(root, source):
    """Vendor `source` -- a .kms.zip, or a package directory, packed first."""
    scratch = tempfile.mkdtemp(prefix='kms-component-')
    try:
        return _add(root, _as_archive(source, scratch))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _add(root, archive):
    """Vendor `archive` as a component of the package at `root`.

    Creates kms.yaml (name: the directory, version 0.1.0) and empty own role
    files when the directory has none. Returns (Component, [files made]).
    """
    root = os.path.abspath(root)
    result = _verified(archive)
    inner = _archive_descriptor(archive)
    if inner.get('components'):
        raise PackageError(f'{result.name} has components itself; components do not nest -- '
                           f'add its assembled form')
    existing = comp._descriptor(root) if os.path.isdir(root) else {}
    own_name = str(existing.get('name') or os.path.basename(root))
    if result.name == own_name:
        raise PackageError(f'{result.name} is the name of this package itself; a component '
                           f'needs a name of its own')
    os.makedirs(root, exist_ok=True)
    where = _descriptor_path(root)
    made = []
    if not os.path.isfile(where):
        name = os.path.basename(root)
        with open(where, 'w', encoding='utf-8') as handle:
            handle.write(f'name: {name}\nversion: 0.1.0\nformat: {comp.FORMAT}\n')
        made.append(DESCRIPTOR)
    declared, overrides, problems = comp.declared(root)
    if problems:
        raise PackageError('kms.yaml: ' + '; '.join(problems))
    present = next((c for c in declared if c.name == result.name), None)
    if present is not None:
        if _semver(present.version)[0] != _semver(result.version)[0]:
            raise PackageError(
                f'{identity(present.name, present.version)} is a component; one major of a '
                f'model at a time -- switch to {identity(result.name, result.version)} '
                f'deliberately (`semforge component switch {result.name} <archive>`)')
        raise PackageError(f'{result.name} is already a component; use '
                           f'`semforge component update {result.name} <archive>`')
    source = f'{comp.COMPONENTS_DIR}/{result.name}-{result.version}.kms.zip'
    os.makedirs(os.path.join(root, comp.COMPONENTS_DIR), exist_ok=True)
    shutil.copyfile(archive, os.path.join(root, source))
    component = comp.Component(name=result.name, version=result.version,
                               digest=result.digest, source=source)
    _set_format(root, comp.FORMAT)
    write_block(root, 'components', _entries(declared + [component]))
    made += _scaffold(root)
    comp.extract(root, component)
    return component, made


def remove(root, name):
    declared, overrides, _ = comp.declared(root)
    found = next((c for c in declared if c.name == name), None)
    if found is None:
        raise PackageError(f'{name} is not a component of {root}')
    rest = [c for c in declared if c.name != name]
    write_block(root, 'components', _entries(rest))
    archive = os.path.join(root, found.source)
    if os.path.isfile(archive):
        os.remove(archive)
    comp.prune(root, found)
    comp.remove_tree(comp.cache_dir(root, found))
    return found


def _own_graph(root, role):
    graph = Graph()
    for rel in check(root, parse=False).roles.get(role, []):
        graph.parse(os.path.join(root, rel), format='turtle')
    return graph


def _component_graphs(tree):
    roles = check(tree, parse=False).roles
    knowledge, shapes = Graph(), Graph()
    for rel in roles.get('knowledge', []):
        knowledge.parse(os.path.join(tree, rel), format='turtle')
    for rel in roles.get('shacl', []):
        shapes.parse(os.path.join(tree, rel), format='turtle')
    return knowledge, shapes


def _named_by_own(root):
    """IRIs the package's own files point at: (iri, how it is named)."""
    named = []
    shapes = _own_graph(root, 'shacl')
    for predicate, how in ((SH.targetClass, 'sh:targetClass'), (SH['class'], 'sh:class'),
                           (SH.node, 'sh:node'), (SH.path, 'sh:path')):
        for obj in shapes.objects(None, predicate):
            if isinstance(obj, URIRef):
                named.append((obj, how))
    knowledge = _own_graph(root, 'knowledge')
    for predicate, how in ((RDFS.subClassOf, 'rdfs:subClassOf'), (RDF.type, 'rdf:type'),
                           (RDFS.domain, 'rdfs:domain'), (RDFS.range, 'rdfs:range')):
        for obj in knowledge.objects(None, predicate):
            if isinstance(obj, URIRef):
                named.append((obj, how))
    return named


def _declared_in(*graphs):
    found = set()
    for graph in graphs:
        found |= {s for s in graph.subjects() if isinstance(s, URIRef)}
        found |= {o for o in graph.objects(None, SH.path) if isinstance(o, URIRef)}
    return found


def _stale(root, overrides, old_shapes, new_shapes):
    """What changed for the overrides that apply to this component: one that
    names what only another component's prefixes can name is not its."""
    prefixes = comp.declared_prefixes(root)
    pairs = []
    for override in overrides:
        try:
            old = comp.apply_overrides(old_shapes, [override], prefixes)[0]
        except PackageError:
            continue
        try:
            new = comp.apply_overrides(new_shapes, [override], prefixes)[0]
        except PackageError:
            # The new version no longer declares the prefix: it matches nothing.
            new = comp.Applied(override=override)
        pairs.append((old, new))
    stale = []
    for old, new in pairs:
        what = old.override.describe()
        if old.matched and not new.matched:
            stale.append(f'{what}: matches nothing in the new version -- remove it, or '
                         f'point it at what replaced the constraint')
        elif new.matched and sorted(map(str, old.before)) != sorted(map(str, new.before)):
            stale.append(f'{what}: upstream changed what it replaces, from '
                         f'{", ".join(map(str, old.before)) or "nothing"} to '
                         f'{", ".join(map(str, new.before)) or "nothing"} -- review it')
    return stale


def update(root, name, source, force=False, check_only=False, downgrade=False):
    """Replace component `name` by a newer PATCH or MINOR version of it:
    `source` an archive or a package directory (the OPC UA tools write one).

    Checked before anything is written: the archive verifies, it is the same
    package, and it is a newer patch or minor version -- the same version with
    other content, an older one or a new major version are refused. Then
    whether the package's own layer still fits it: overrides that no longer
    match or replace what changed, own statements and SPARQL naming what the
    new version no longer declares, entities extended that it no longer has.
    Anything that breaks stops the update unless `force`. Applied, the
    package's examples are run before and after and what broke is reported.
    Returns an UpdateReport (`applied` says whether it was replaced).

    An older version of the same major line is taken only with `downgrade`:
    a downgrade is said, never the side effect of an update.
    """
    scratch = tempfile.mkdtemp(prefix='kms-component-')
    try:
        return _update(root, name, _as_archive(source, scratch), force, check_only,
                       'downgrade' if downgrade else 'update')
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def switch(root, name, source, force=False, check_only=False):
    """Replace component `name` by ANOTHER MAJOR version of it.

    A new major version is a new model, not an update: a package has one major
    of a model at a time, and moving to another is this one deliberate step --
    the package's own layer checked against it (the same report as an update),
    and, unless something breaks or `force`, the old major replaced.
    """
    scratch = tempfile.mkdtemp(prefix='kms-component-')
    try:
        return _update(root, name, _as_archive(source, scratch), force, check_only, 'switch')
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def identity(name, version):
    """A model's identity in a package: its name and major version, `pumps@2`."""
    return f'{name}@{_semver(version)[0]}'


def _semver(version):
    import re
    match = re.match(r'^(\d+)\.(\d+)\.(\d+)', str(version))
    return tuple(int(part) for part in match.groups()) if match else (0, 0, 0)


def _step(old, new):
    a, b = _semver(old), _semver(new)
    if b == a:
        return 'same'
    if b < a:
        return 'older'
    if b[0] != a[0]:
        return 'major'
    return 'minor' if b[1] != a[1] else 'patch'


def _update(root, name, archive, force, check_only, mode='update'):
    """Check, then (unless refused, broken and not forced) replace."""
    from ..diff import semantic_diff
    from .releases import raise_version, released

    root = os.path.abspath(root)
    declared, overrides, problems = comp.declared(root)
    if problems:
        raise PackageError('kms.yaml: ' + '; '.join(problems))
    old = next((c for c in declared if c.name == name), None)
    if old is None:
        raise PackageError(f'{name} is not a component of {root}')
    comp.extract(root, old)

    scratch = tempfile.mkdtemp(prefix='kms-component-')
    try:
        from .archive import verify
        result = verify(archive, into=os.path.join(scratch, 'new'))
        if not result.ok:
            raise PackageError(f'{archive} does not verify: ' +
                               '; '.join(str(p) for p in result.problems[:3]))
        if result.name != name:
            raise PackageError(f'{archive} is {result.name}, not {name}: a component is '
                               f'replaced by a version of the same package')
        report = UpdateReport(name=name, old_version=old.version,
                              new_version=result.version, old_digest=old.digest,
                              new_digest=result.digest)
        if result.digest == old.digest:
            report.step = 'identical'
            return report
        report.step = _step(old.version, result.version)
        report.refused = _refusal(name, old, result, report.step, mode) or \
            _assembled_major_refusal(name, old.root, result.tree, result.version, mode)
        if report.refused:
            # What the editor may offer instead, deliberately.
            report.offer = 'switch' if 'Switch to it deliberately' in report.refused else \
                'downgrade' if '`--downgrade`' in report.refused else ''
            return report

        old_knowledge, old_shapes = _component_graphs(old.root)
        new_knowledge, new_shapes = _component_graphs(result.tree)
        report.shapes = new_shapes
        report.changes = semantic_diff(old_shapes, new_shapes)
        report.stale = _stale(root, overrides, _copy(old_shapes), _copy(new_shapes))
        old_rules, new_rules = _rules(old_shapes), _rules(new_shapes)
        short = new_shapes.namespace_manager.normalizeUri
        report.added_rules = sorted(short(r) for r in new_rules - old_rules)
        report.removed_rules = sorted(short(r) for r in old_rules - new_rules)
        gone = _declared_in(old_knowledge, old_shapes) - _declared_in(new_knowledge, new_shapes)
        name_of = new_shapes.namespace_manager.normalizeUri
        seen = set()
        for iri, how in _named_by_own(root):
            if iri in gone and (iri, how) not in seen:
                seen.add((iri, how))
                report.dangling.append(f'{name_of(iri)} ({how}): declared by {name} '
                                       f'{old.version}, not by {result.version}')
        for shape, iri in _named_in_own_sparql(root):
            if iri in gone:
                report.broken_rules.append(f'SPARQL of {name_of(shape)} names {name_of(iri)}, '
                                           f'which {result.version} no longer declares')
        old_ids, new_ids = _entity_ids(old.root), _entity_ids(result.tree)
        for entity in sorted(_own_entity_ids(root) & (old_ids - new_ids)):
            report.broken_entities.append(f'{entity}: extended by this package, no longer '
                                          f'in {name} {result.version}')
        if check_only or (report.breaks and not force):
            return report

        before = _test_failures(root)
        source = f'{comp.COMPONENTS_DIR}/{name}-{result.version}.kms.zip'
        old_archive = os.path.join(root, old.source)
        shutil.copyfile(archive, os.path.join(root, source + '.partial'))
        os.replace(os.path.join(root, source + '.partial'), os.path.join(root, source))
        if os.path.abspath(old_archive) != os.path.abspath(os.path.join(root, source)) \
                and os.path.isfile(old_archive):
            os.remove(old_archive)
        new = comp.Component(name=name, version=result.version, digest=result.digest,
                             source=source)
        write_block(root, 'components',
                    _entries([new if c.name == name else c for c in declared]))
        comp.extract(root, new)
        comp.prune(root, new)
        report.applied = True
        # A published version is immutable: the update makes a new draft.
        version = str(check(root, parse=False).version or '')
        if version and released(root, version):
            report.version = raise_version(root, 'patch')
        after = _test_failures(root)
        report.regressions = sorted(after - before)
        return report
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _refusal(name, old, result, step, mode):
    """Why `result` does not replace `old` in this `mode`, or ''."""
    same_major = _semver(old.version)[0] == _semver(result.version)[0]
    if step == 'same':
        return (f'{name} {result.version} is already the component with other content '
                f'({old.digest[:19]}… here, {result.digest[:19]}… there): a changed package '
                f'needs a new version')
    if mode == 'switch':
        return '' if not same_major else \
            (f'{result.version} is of the same major line as {old.version}: that is an '
             f'update, not a switch')
    if not same_major:
        return (f'{old.version} -> {result.version} is another major version: a new model, '
                f'not an update. Switch to it deliberately (Switch major…, '
                f'`semforge component switch`)')
    if step == 'older' and mode != 'downgrade':
        return (f'{result.version} is older than {old.version}: a downgrade is taken only '
                f'when asked for (`--downgrade`)')
    if step != 'older' and mode == 'downgrade':
        return f'{result.version} is not older than {old.version}: that is an update'
    return ''


def _rules(shapes):
    """The named shapes with a SPARQL constraint: the rules of a package."""
    from rdflib import URIRef
    from rdflib.namespace import SH as _SH

    return {shape for shape in shapes.subjects(_SH.sparql, None) if isinstance(shape, URIRef)}


def _assembled_from(tree):
    """{name: version} of the packages a package was assembled from, or {}. The version is None where
    an entry names none."""
    from ruamel.yaml import YAML

    try:
        with open(os.path.join(tree, DESCRIPTOR), encoding='utf-8') as handle:
            data = YAML(typ='safe').load(handle) or {}
    except OSError:
        return {}
    assembled = data.get('assembledFrom') or {}
    return {str(c['name']): None if c.get('version') is None else str(c['version'])
            for c in assembled.get('components') or [] if isinstance(c, dict) and c.get('name') is not None}


def _major(version):
    """The major version of a semantic version, or None for none or one that is not."""
    import re

    match = re.match(r'^(\d+)\.\d+\.\d+', version or '')
    return int(match.group(1)) if match else None


def _assembled_major_refusal(name, old_tree, new_tree, new_version, mode):
    """Why a version of the same major line may not replace the old one: a package
    it was assembled from changed its major version or went -- a new model inside
    what looks like an update -- or ''. A switch takes it. A version that is not
    named on either side has no major version to compare: it refuses nothing."""
    if mode == 'switch':
        return ''
    before, after = _assembled_from(old_tree), _assembled_from(new_tree)
    changed = []
    for part, version in sorted(before.items()):
        if part not in after:
            changed.append(f'{part} is no longer in it')
        elif None not in (_major(version), _major(after[part])) and _major(version) != _major(after[part]):
            changed.append(f'{part} {version} -> {after[part]}')
    if not changed:
        return ''
    if mode == 'downgrade':
        return (f'{name} {new_version} was assembled from another major version of what it holds '
                f'({"; ".join(changed)}): a downgrade does not go back across a major version of '
                f'what {name} holds')
    return (f'{name} {new_version} was assembled from another major version of what it holds '
            f'({"; ".join(changed)}): that needs a new major version of {name}, not an update')


def _test_failures(root):
    """The package's failing examples, by what they say -- or why none ran."""
    from .releases import run_tests

    try:
        return set(run_tests(root).failing)
    except Exception as exc:                       # noqa: BLE001 -- reported, not raised
        return {f'the tests do not run: {exc}'}


def _named_in_own_sparql(root):
    """(shape, IRI) for every IRI a SPARQL query of the package's own names."""
    import re
    from rdflib.namespace import SH as _SH

    graph = _own_graph(root, 'shacl')
    names = {p: str(n) for p, n in graph.namespaces()}
    found = []
    for shape, holder in graph.subject_objects(_SH.sparql):
        for predicate in (_SH.select, _SH.ask, _SH.construct):
            for query in graph.objects(holder, predicate):
                text = str(query)
                prefixes = dict(names)
                prefixes.update({p: n for p, n in re.findall(
                    r'PREFIX\s+([\w.-]*):\s*<([^>]*)>', text, re.I)})
                body = re.sub(r'PREFIX\s+[\w.-]*:\s*<[^>]*>', ' ', text, flags=re.I)
                body = re.sub(r'"(?:[^"\\]|\\.)*"', ' ', body)
                for iri in re.findall(r'<([^>\s]+)>', body):
                    found.append((shape, URIRef(iri)))
                for prefix, local_name in re.findall(r'(?<![\w?$])([A-Za-z][\w.-]*):'
                                                     r'([A-Za-z_][\w-]*)', body):
                    if prefix in prefixes:
                        found.append((shape, URIRef(prefixes[prefix] + local_name)))
    return found


def _entity_ids(tree):
    """The ids of the entities a package's model holds."""
    import json

    ids = set()
    for rel in check(tree, parse=False).roles.get('model-instance', []):
        try:
            with open(os.path.join(tree, rel), encoding='utf-8') as handle:
                document = json.load(handle)
        except (OSError, ValueError):
            continue
        for entity in document if isinstance(document, list) else [document]:
            if isinstance(entity, dict) and (entity.get('id') or entity.get('@id')):
                ids.add(str(entity.get('id') or entity.get('@id')))
    return ids


def _own_entity_ids(root):
    return _entity_ids(root)


def _copy(graph):
    copy = Graph()
    for prefix, namespace in graph.namespaces():
        copy.bind(prefix, namespace)
    for triple in graph:
        copy.add(triple)
    return copy


def add_override(root, shape, path='', constraint='', value=None, remove_=False,
                 deactivate=False, reason=''):
    """Declare an override; returns the Applied result (matched > 0) or raises."""
    root = os.path.abspath(root)
    declared, overrides, problems = comp.declared(root)
    if problems:
        raise PackageError('kms.yaml: ' + '; '.join(problems))
    if not declared:
        raise PackageError('the package has no components to override')
    override = comp.Override(shape=shape, path=path, constraint=constraint,
                             value=value, remove=remove_, deactivate=deactivate,
                             reason=reason, index=len(overrides))
    # The entry as kms.yaml will read it: what declared() refuses is never written.
    _, _, refused = comp.declared(root, {'overrides': [_override_entry(override)]})
    if refused:
        raise PackageError(refused[0].replace('overrides[0]', 'the override') +
                           '; nothing written')
    # Checked the way it will be applied: on the text of each component.
    applied = comp.Applied(override=override)
    prefixes = comp.declared_prefixes(root)
    for component in declared:
        comp.extract(root, component)
        for rel in check(component.root, parse=False).roles.get('shacl', []):
            with open(os.path.join(component.root, rel), encoding='utf-8') as handle:
                _, results = comp.apply_to_text(handle.read(), [override], prefixes)
            applied.matched += results[0][0]
            applied.before.extend(results[0][1])
    if not applied.matched:
        raise PackageError(f'override {override.describe()} matches nothing in the '
                           f'components\' shapes; nothing written')
    # The same target again replaces the earlier override: editing a replaced
    # value twice is one override, not two that contradict each other.
    kept = [o for o in overrides if not o.same_target(override)]
    write_block(root, 'overrides', [_override_entry(o) for o in kept + [override]])
    return applied


def remove_override(root, at):
    _, overrides, _ = comp.declared(root)
    if not 0 <= at < len(overrides):
        raise PackageError(f'there is no override {at}; the package has {len(overrides)}')
    gone = overrides.pop(at)
    write_block(root, 'overrides', [_override_entry(o) for o in overrides])
    return gone


def own_constraints(package, constraints):
    """The constraints of the package's own shapes: what its coverage counts.

    A component's constraints are tested where the component is published;
    the generated OPC UA package has none of its own examples, and counting
    them would hold every package built on it at a few percent.
    """
    if not package.components:
        return set(constraints)
    own = Graph()
    for document in package.files('shapes'):
        if package.component_of(document) is None:
            own.parse(document, format='turtle')
    subjects = {str(s) for s in own.subjects()}
    names = getattr(constraints, '_names', {})
    keep = set()
    for reference in constraints:
        shape = next((iri for name, iri in names.items()
                      if reference.startswith(f'{name}/')), None)
        if shape is not None and str(shape) in subjects:
            keep.add(reference)
    return keep
