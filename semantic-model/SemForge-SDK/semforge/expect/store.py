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

"""The expectation file.

ruamel.yaml in round-trip mode on purpose: expectation files are human-edited
and `semforge accept` rewrites them in place, so comments and key order have to
survive. pyyaml would destroy every comment in the file on the first accept.
"""

import json
import os
from dataclasses import dataclass, field

from ruamel.yaml import YAML

from ..errors import PackageError

# One file per good/ or bad/ directory, sitting with the cases it declares.
#
# A central list means every new case edits one shared file, so two people
# adding a test to different shapes collide over it. Declaring a case next to
# itself makes a suite something you can add, move or delete on its own.
EXPECTATIONS = 'expectations.yaml'
# The suite of test cases: tests/ from 1.0 on; examples/, the name of earlier packages, stays
# readable (openspec gh-1575-semforge-command-line). A package holds one of them.
SUITES = ('tests', 'examples')


def examples_root(package_path):
    """Where the test cases live.

    `model/tests/` if the package groups its data under `model/`, else `tests/`
    beside the artifacts; `model/examples/` and `examples/` for a package of an
    earlier release. Both are the same thing said twice: the
    suite and the scratchpad are two kinds of data about the same model, so they
    belong at the same level -- under `model/` when a package says so, and at
    the root for the layout the kms already has.
    """
    for name in SUITES:
        for candidate in (os.path.join(package_path, 'model', name),
                          os.path.join(package_path, name)):
            if os.path.isdir(candidate):
                return candidate
    grouped = os.path.join(package_path, 'model')
    return os.path.join(grouped if os.path.isdir(grouped) else package_path, SUITES[0])


def _yaml():
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


@dataclass
class Example:
    path: str
    expect: str = 'valid'            # valid | invalid
    asserts: list = field(default_factory=list)
    residue: str = ''
    conformance: str = ''            # 'full' requires empty residue
    include: list = field(default_factory=list)
    description: str = ''
    source: str = ''           # the expectations.yaml that declares it
    suite: str = ''            # the test_<Shape> directory it belongs to

    @property
    def group(self):
        """good, bad, or '' when the suite draws no such distinction.

        Folder names group and select; they decide nothing. What an example is
        FOR comes from `expect` and `asserts` -- a file under bad/ that asserts
        nothing is an unfinished test, not a passing one.
        """
        parts = self.path.replace('\\', '/').split('/')
        return parts[-2] if len(parts) > 1 and parts[-2] in GROUPS else ''

    @property
    def requires_full_conformance(self):
        return self.conformance == 'full'

    def asserted_keys(self):
        """The (resource, constraint reference) pairs this example is about."""
        return {(a.get('resource', ''), a['constraint']) for a in self.asserts}


@dataclass
class Expectations:
    path: str
    examples: list = field(default_factory=list)
    raw: object = None

    def for_path(self, example_path):
        for example in self.examples:
            if example.path == example_path:
                return example
        return None


def expectation_files(package_path):
    """Every expectations.yaml under examples/, deepest path first."""
    root = examples_root(package_path)
    found = []
    for current, _, names in os.walk(root):
        if EXPECTATIONS in names:
            found.append(os.path.join(current, EXPECTATIONS))
    return sorted(found)


def load_expectations(package_path):
    """Every case declared anywhere under examples/.

    A case's `path` is relative to the file that declares it, so a suite can be
    moved or renamed without editing anything inside it. Includes stay relative
    to examples/, because a subobject is shared and does not belong to the
    suite that happens to use it.
    """
    root = examples_root(package_path)
    examples = []
    raw_by_file = {}

    for path in expectation_files(package_path):
        directory = os.path.dirname(path)
        with open(path) as handle:
            raw = _yaml().load(handle) or {}
        raw_by_file[path] = raw

        for entry in raw.get('examples', []) or []:
            if 'path' not in entry:
                raise PackageError(f'{path}: an example entry has no "path"')
            relative = os.path.relpath(
                os.path.join(directory, entry['path']), root)
            # A case outside good/ or bad/ is assumed to conform. That is the
            # weaker position and it is worth naming: a suite with no bad case
            # cannot tell a constraint that is satisfied from one that could
            # never fire, which is what `semforge test --coverage` reports.
            examples.append(Example(
                path=relative,
                expect=entry.get('expect', 'valid'),
                asserts=list(entry.get('asserts', []) or []),
                residue=entry.get('residue', ''),
                conformance=entry.get('conformance', ''),
                include=list(entry.get('include', []) or []),
                description=entry.get('description', ''),
                source=path,
                suite=_suite_of(relative)))

    return Expectations(path=root, examples=examples, raw=raw_by_file)


GROUPS = ('good', 'bad')


def _suite_of(relative):
    """The directory a case belongs to.

    Any name will do -- test_<Shape> reads well but nothing depends on it. What
    a suite IS, is a directory holding good/ and bad/; the suite is whatever
    sits above them.
    """
    parts = relative.replace('\\', '/').split('/')
    for index, part in enumerate(parts[:-1]):
        if part in GROUPS:
            return '/'.join(parts[:index]) if index else ''
    return '/'.join(parts[:-1])


def save_expectations(expectations):
    """Write each case back to the file that declares it.

    Accept has to land in the right suite: writing every residue into one file
    would undo the point of distributing them.
    """
    raw_by_file = expectations.raw if isinstance(expectations.raw, dict) else {}
    if not raw_by_file and expectations.examples:
        # Nothing declared anything yet -- the package is being described for
        # the first time, so put it where a reader will look.
        os.makedirs(expectations.path, exist_ok=True)
        source = os.path.join(expectations.path, EXPECTATIONS)
        raw_by_file = {source: {'examples': [
            {'path': e.path, 'expect': e.expect, 'residue': e.residue}
            for e in expectations.examples]}}
        for example in expectations.examples:
            example.source = source
    for source, raw in raw_by_file.items():
        directory = os.path.dirname(source)
        mine = {e.path: e for e in expectations.examples if e.source == source}
        for entry in raw.get('examples') or []:
            relative = os.path.relpath(
                os.path.join(directory, entry.get('path', '')),
                expectations.path)
            example = mine.get(relative)
            if example is not None and example.residue:
                entry['residue'] = example.residue
        with open(source, 'w') as handle:
            _yaml().dump(raw, handle)


def compose(package, example):
    """The data graph for one example: its own file plus what it includes.

    Subobjects exist so a case can say what it is about. "A cutter running
    while its filter is off" needs a filter, a cartridge and a workpiece to be
    a well-formed entity at all, and repeating them in every case makes the
    difference between two cases hard to see and easy to get wrong.

    Includes are composed BEFORE the example, but that does NOT make the
    example win: everything is parsed into one graph, so two definitions of the
    same id MERGE -- an include saying `hasState ON` and a case saying OFF
    produce an entity with both. Measured, in test_identity.py. To vary an
    entity between cases, include a different subobject, which is what
    bad/filter-off does; `semforge test` reports a shared id inside one case as
    an error.
    """
    import os

    from rdflib import Graph

    from ..package.context import context_config, resolve_model_document

    config = context_config(package.path)
    graph = Graph()
    for relative in list(example.include) + [example.path]:
        path = os.path.join(examples_root(package.path), relative) \
            if not os.path.isabs(relative) else relative
        if not os.path.exists(path):
            path = os.path.join(package.path, relative)
        if not os.path.exists(path):
            raise PackageError(
                f'{example.path}: cannot find {relative}')
        _inside_the_package(package, example, relative, path)
        document, _ = resolve_model_document(package.path, path, config)
        if getattr(package, 'components', None):
            # A case may name a component's context: answered from its file.
            from ..package.components import component_contexts, inline_document
            inline_document(document, component_contexts(package.components))
        from ..rdfio.relative import BASE, for_rdflib
        from ..package.loader import hoist_context
        graph.parse(data=json.dumps(hoist_context(for_rdflib(document, path))), format='json-ld',
                    base=BASE)
    return graph


def _inside_the_package(package, example, relative, path):
    """While a package's tests run (package/offline.py), an example and its
    includes are read only from inside the package: an absolute path or `..`
    would make an archive's tests read what the archive does not hold."""
    from ..package.offline import active

    if active() is None:
        return
    # By the path as written, made absolute and normalised: `..` and absolute
    # paths leave the package. A symbolic link inside the package is its
    # author's (tests/corpus/kms links its examples into kms/example); an
    # archive holds none, its integrity check refuses links.
    root = os.path.abspath(package.path)
    if os.path.commonpath([os.path.abspath(path), root]) != root:
        raise PackageError(f'{example.path}: {relative} is outside the package')


def discover(package_path, folder=None):
    """Every .jsonld under examples/, as relative paths.

    Used to notice a file nobody declared -- an example that exists and is
    never run is worse than no example, because the directory listing suggests
    coverage that the suite does not have.
    """
    import os

    root = os.path.join(package_path, folder) if folder \
        else examples_root(package_path)
    found = []
    for current, _, names in os.walk(root):
        for name in sorted(names):
            if name.endswith(('.jsonld', '.json')):
                found.append(os.path.relpath(os.path.join(current, name), root))
    return sorted(found)


def _judging(package, example):
    """Every constraint the validation judged this case by, whatever it is."""
    from ..validate.orchestrator import validate_graphs
    from .runner import constraint_ref

    report = validate_graphs(compose(package, example), package.shapes, package.knowledge,
                             strict=False)
    return {constraint_ref(result) for result in report.evaluated}


def add_assert(package, case, constraint, resource=''):
    """Assert that `constraint` fires on `resource` in one case.

    What the case page's "Assert it" does: a firing the case did not claim
    becomes one it does, so `semforge test` fails the day it stops -- an
    unasserted firing is checked by nothing unless a residue is pinned.

    The entry is found in the expectations.yaml that declares the case and
    extended in place, comments and layout kept. Refused: a constraint no
    shape declares (it could never hold), and an assert the case already
    makes. Returns {'file', 'note'}; the note says when a pinned residue now
    has to be accepted again, because an asserted result leaves the residue.
    """
    from ..sanity import known_constraints

    example = next((e for e in load_expectations(package.path).examples
                    if e.path == case or os.path.abspath(
                        os.path.join(examples_root(package.path), e.path))
                    == os.path.abspath(case)), None)
    if example is None:
        raise PackageError(f'{case} is not a declared test case')
    if constraint not in known_constraints(package) and \
            constraint not in _judging(package, example):
        raise PackageError(f'{constraint} is a constraint no shape declares; '
                           f'an assert on it could never hold')
    if (resource, constraint) in example.asserted_keys():
        raise PackageError(f'{os.path.basename(example.path)} already asserts '
                           f'{constraint}' + (f' on {resource}' if resource else ''))

    source = example.source
    written = os.path.relpath(
        os.path.join(examples_root(package.path), example.path),
        os.path.dirname(source))
    with open(source, encoding='utf-8') as handle:
        raw = _yaml().load(handle) or {}
    entry = next((e for e in raw.get('examples') or []
                  if os.path.normpath(e.get('path', '')) == os.path.normpath(written)),
                 None)
    if entry is None:
        raise PackageError(f'{os.path.basename(source)} no longer declares '
                           f'{written}; the file has changed')
    from ruamel.yaml.comments import CommentedMap, CommentedSeq

    item = CommentedMap()
    item['constraint'] = constraint
    if resource:
        item['resource'] = resource
    if not entry.get('asserts'):
        entry['asserts'] = CommentedSeq()
    entry['asserts'].append(item)
    with open(source, 'w', encoding='utf-8') as handle:
        _yaml().dump(raw, handle)
    note = (f'{os.path.basename(example.path)} pins a residue, and an asserted '
            f'result leaves it: run `semforge accept` to pin the new one'
            if entry.get('residue') else '')
    return {'file': source, 'note': note}
