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
"""The rule-set check (openspec change gh-1300-opcua-rulesets).

    python3 check_rulesets.py [--base-ref origin/main | --base DIR] [--no-tests] [RULESETS_DIR]

For every rule set listed in catalog.yaml, and every directory beside it:

  * the form of each rule: one document per rule in shacl/, one named node
    shape in the rule set's namespace with exactly one sh:sparql, a message and
    a severity on it, the same severity on the shape, and a dcterms:source;
  * the catalogue's version is the one the rule set's kms.yaml declares;
  * the examples: `semforge verify --tests` passes, and every rule has a firing
    and a conforming example (`semforge test --coverage --fail-on …`);
  * the version against the rule sets of a base (the main branch): MAJOR for a
    changed query, target or severity or a removed rule, at least MINOR for an
    added rule, at least PATCH for any other change. Queries are compared
    parsed, so whitespace and prefix spelling do not count.

Exits 1 naming each rule set and rule that fails.
"""
import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile

from rdflib import Graph, BNode, Literal
from rdflib.compare import to_canonical_graph
from rdflib.namespace import DCTERMS, RDF, SH

NAMESPACE = 'https://industry-fusion.com/rulesets/{abbreviation}/'
TARGETS = (SH.targetClass, SH.targetNode, SH.targetSubjectsOf, SH.targetObjectsOf, SH.target)
HERE = os.path.dirname(os.path.abspath(__file__))
LEVELS = ('none', 'patch', 'minor', 'major')
UNREADABLE = 'is no valid Turtle'
QUERIES = (SH.select, SH.ask)


def semver(version):
    match = re.match(r'^(\d+)\.(\d+)\.(\d+)$', str(version))
    return tuple(int(part) for part in match.groups()) if match else None


def step(old, new):
    """The level by which `new` raises `old`: none, patch, minor or major."""
    a, b = semver(old), semver(new)
    if a is None or b is None or b <= a:
        return 'none'
    if b[0] != a[0]:
        return 'major'
    return 'minor' if b[1] != a[1] else 'patch'


def lowest(version, level):
    """The lowest version above `version` (MAJOR.MINOR.PATCH) at `level`."""
    major, minor, patch = semver(version)
    return {'major': f'{major + 1}.0.0', 'minor': f'{major}.{minor + 1}.0',
            'patch': f'{major}.{minor}.{patch + 1}'}[level]


def read_yaml(path):
    from ruamel.yaml import YAML                    # the SemForge SDK's YAML library

    with open(path, encoding='utf-8') as handle:
        return YAML(typ='safe').load(handle) or {}


def rulesets_of(directory):
    """{abbreviation: path} of the rule sets in `directory`."""
    found = {}
    if not os.path.isdir(directory):
        return found
    for entry in sorted(os.listdir(directory)):
        path = os.path.join(directory, entry)
        if os.path.isfile(os.path.join(path, 'kms.yaml')):
            found[entry] = path
    return found


def canonical_query(text):
    """The parsed form of a SPARQL query: whitespace and prefixes do not count.
    Blank nodes are numbered in the order they appear, as each parse names them anew."""
    from rdflib.plugins.sparql import prepareQuery

    algebra = str(prepareQuery(text).algebra)
    names = {}
    return re.sub(r"BNode\('([^']*)'\)",
                  lambda m: f"BNode('b{names.setdefault(m.group(1), len(names))}')", algebra)


def _prefix_declarations(graph, node):
    """The PREFIX lines of the sh:prefixes of the SPARQL-based `node`."""
    lines = set()
    for prefixes in graph.objects(node, SH.prefixes):
        for declaration in graph.objects(prefixes, SH.declare):
            prefix, namespace = graph.value(declaration, SH.prefix), graph.value(declaration, SH.namespace)
            if prefix is not None and namespace is not None:
                lines.add(f'PREFIX {prefix}: <{namespace}>')
    return '\n'.join(sorted(lines))


def canonical_target(graph, target):
    """The form of a target to compare: an IRI as it is; a blank node, e.g. [ a sh:SPARQLTarget ; sh:select … ],
    by the triples reachable from it, blank nodes labelled canonically and queries parsed (see canonical_query),
    so that the labels a parse gives, whitespace and prefix spelling do not count."""
    if not isinstance(target, BNode):
        return str(target)
    subgraph = Graph()
    seen = {target}
    todo = [target]
    while todo:
        node = todo.pop()
        prefixes = _prefix_declarations(graph, node)
        for predicate, value in graph.predicate_objects(node):
            if predicate == SH.prefixes:
                continue                            # folded into the queries
            if predicate in QUERIES:
                try:
                    value = Literal(canonical_query(f'{prefixes}\n{value}'))
                except Exception as exc:             # noqa: BLE001 -- compared as written
                    value = Literal(f'unparsable: {exc}: {value}')
            subgraph.add((node, predicate, value))
            if isinstance(value, BNode) and value not in seen:
                seen.add(value)
                todo.append(value)
    lines = to_canonical_graph(subgraph).serialize(format='nt').splitlines()
    return '\n'.join(sorted(line for line in lines if line.strip()))


class Rule:
    def __init__(self, shape, document, graph):
        self.shape = shape
        self.document = document
        sparql = list(graph.objects(shape, SH.sparql))
        self.sparql = sparql
        node = sparql[0] if len(sparql) == 1 else None
        self.message = sorted(str(m) for m in graph.objects(node, SH.message)) if node is not None else []
        self.severity = sorted(str(s) for s in graph.objects(node, SH.severity)) if node is not None else []
        self.shape_severity = sorted(str(s) for s in graph.objects(shape, SH.severity))
        self.select = [str(q) for q in graph.objects(node, SH.select)] if node is not None else []
        self.targets = sorted((str(p), canonical_target(graph, o)) for p in TARGETS for o in graph.objects(shape, p))
        self.sources = sorted(str(s) for s in graph.objects(shape, DCTERMS.source))

    def query(self):
        try:
            return canonical_query(self.select[0]) if self.select else ''
        except Exception as exc:                     # noqa: BLE001 -- reported as a form problem
            return f'unparsable: {exc}'


def read_rules(path, abbreviation, problems=None):
    """{shape IRI: Rule} of the rule set at `path`; form problems appended."""
    problems = [] if problems is None else problems
    rules = {}
    shacl = os.path.join(path, 'shacl')
    if not os.path.isdir(shacl):
        problems.append('the shacl role is no directory shacl/ with one document per rule')
        return rules
    namespace = NAMESPACE.format(abbreviation=abbreviation)
    for name in sorted(os.listdir(shacl)):
        document = os.path.join(shacl, name)
        if not name.endswith('.ttl'):
            problems.append(f'shacl/{name}: only rule documents (.ttl) belong in shacl/')
            continue
        try:
            graph = Graph().parse(document, format='turtle')
        except Exception as exc:                     # noqa: BLE001 -- e.g. BadSyntax: reported, not raised
            detail = ' '.join(str(exc).split())
            problems.append(f'shacl/{name}: {UNREADABLE}: {detail[:300]}')
            continue
        shapes = set(graph.subjects(RDF.type, SH.NodeShape)) | set(graph.subjects(SH.sparql, None))
        if len(shapes) != 1:
            problems.append(f'shacl/{name}: holds {len(shapes)} node shapes; a rule document holds one')
            continue
        shape = shapes.pop()
        if isinstance(shape, BNode) or not str(shape).startswith(namespace):
            problems.append(f'shacl/{name}: the rule\'s shape must have an IRI in {namespace}')
            continue
        rule = Rule(shape, f'shacl/{name}', graph)
        what = f'{rule.document} ({shape})'
        if len(rule.sparql) != 1:
            problems.append(f'{what}: has {len(rule.sparql)} sh:sparql constraints; a rule has one')
        else:
            if not rule.select:
                problems.append(f'{what}: its sh:sparql has no sh:select')
            elif rule.query().startswith('unparsable'):
                problems.append(f'{what}: its query does not parse')
            if not rule.message:
                problems.append(f'{what}: its sh:sparql has no sh:message')
            if len(rule.severity) != 1 or rule.severity != rule.shape_severity:
                problems.append(f'{what}: needs one sh:severity on its sh:sparql and the same on '
                                f'the shape (sh:sparql {rule.severity or "none"}, shape '
                                f'{rule.shape_severity or "none"})')
        if not rule.sources:
            problems.append(f'{what}: has no dcterms:source naming the clause it implements')
        rules[str(shape)] = rule
    return rules


def required_level(old_path, new_path, abbreviation):
    """(level, [reasons], [unreadable]) the change from `old_path` to `new_path` requires; `unreadable` names
    the rule documents of either side which do not parse, the level is None then: nothing can be compared."""
    old_problems, new_problems = [], []
    old, new = read_rules(old_path, abbreviation, old_problems), read_rules(new_path, abbreviation, new_problems)
    unreadable = [f'the base\'s {problem}' for problem in old_problems if UNREADABLE in problem] + \
        [problem for problem in new_problems if UNREADABLE in problem]
    if unreadable:
        return None, [], unreadable
    reasons = []
    level = 'none'

    def need(at, why):
        nonlocal level
        reasons.append((at, why))
        if LEVELS.index(at) > LEVELS.index(level):
            level = at

    for shape in sorted(set(old) - set(new)):
        need('major', f'{shape} is removed')
    for shape in sorted(set(new) - set(old)):
        need('minor', f'{shape} is added')
    for shape in sorted(set(old) & set(new)):
        a, b = old[shape], new[shape]
        if a.query() != b.query():
            need('major', f'the query of {shape} changed')
        if a.targets != b.targets:
            need('major', f'the target of {shape} changed')
        if a.severity != b.severity or a.shape_severity != b.shape_severity:
            need('major', f'the severity of {shape} changed')
        if a.message != b.message or a.sources != b.sources:
            need('patch', f'the message or source of {shape} changed')
    if level == 'none' and _files(old_path) != _files(new_path):
        need('patch', 'its documents or examples changed')
    return level, reasons, []


def _files(path):
    """{relative name: bytes} of a rule set, without the descriptor's version line and without .semforge/,
    SemForge's local cache, which git ignores."""
    found = {}
    for directory, subdirectories, names in os.walk(path):
        subdirectories[:] = [name for name in subdirectories if name != '.semforge']
        for name in names:
            full = os.path.join(directory, name)
            with open(full, 'rb') as handle:
                data = handle.read()
            relative = os.path.relpath(full, path)
            if relative == 'kms.yaml':
                data = re.sub(rb'(?m)^version:.*$', b'', data)
            found[relative] = data
    return found


def check_version(abbreviation, path, base):
    """Problems of the version of the rule set at `path` against `base` (its
    rule set on the main branch, or None when the main branch has none)."""
    if base is None:
        return []
    old_version = read_yaml(os.path.join(base, 'kms.yaml')).get('version')
    new_version = read_yaml(os.path.join(path, 'kms.yaml')).get('version')
    if semver(old_version) is None:
        return [f'the base\'s version {old_version!r} is no MAJOR.MINOR.PATCH: the version cannot be checked']
    if semver(new_version) is None:
        return [f'version {new_version!r} is no MAJOR.MINOR.PATCH']
    level, reasons, unreadable = required_level(base, path, abbreviation)
    if unreadable:
        # the rule set's own unreadable documents are reported by its form check
        return [problem for problem in unreadable if problem.startswith('the base')]
    if level == 'none':
        return [] if step(old_version, new_version) != 'none' or old_version == new_version else \
            [f'version {new_version} is below {old_version} on the base']
    taken = step(old_version, new_version)
    if LEVELS.index(taken) >= LEVELS.index(level):
        return []
    why = '; '.join(reason for at, reason in reasons if at == level)
    return [f'{why}: {old_version} -> {new_version} is not enough, at least '
            f'{lowest(old_version, level)} is required']


def check_catalog(directory):
    """Problems of catalog.yaml against the rule sets in `directory`."""
    problems = []
    path = os.path.join(directory, 'catalog.yaml')
    if not os.path.isfile(path):
        return ['catalog.yaml is missing']
    entries = read_yaml(path).get('rulesets') or []
    present = rulesets_of(directory)
    for entry in entries:
        abbreviation = str(entry.get('ruleset', ''))
        if abbreviation not in present:
            problems.append(f'catalog.yaml names {abbreviation!r}, which is no rule set here')
            continue
        declared = str(read_yaml(os.path.join(present[abbreviation], 'kms.yaml')).get('version'))
        if str(entry.get('version')) != declared:
            problems.append(f'uarules-{abbreviation}: the catalogue says {entry.get("version")}, '
                            f'its kms.yaml {declared}')
        for supported in entry.get('supports') or []:
            if not re.match(r'^\d+\.\d+$', str(supported)):
                problems.append(f'uarules-{abbreviation}: supported version {supported!r} is no '
                                f'MAJOR.MINOR')
        if not str(entry.get('namespace', '')).startswith(('http://', 'https://', 'urn:')):
            problems.append(f'uarules-{abbreviation}: no namespace URI in the catalogue')
    for abbreviation in sorted(set(present) - {str(e.get('ruleset')) for e in entries}):
        problems.append(f'uarules-{abbreviation} is not in catalog.yaml')
    return problems


def check_tests(path, semforge):
    """Problems of the examples: they meet their expectations, and every rule
    has a firing and a conforming example."""
    problems = []
    command = shlex.split(semforge) if isinstance(semforge, str) else list(semforge)
    runs = ((command + ['verify', '--tests', path], 'the examples do not verify'),
            (command + ['test', path, '--coverage', '--fail-on', 'no-firing-example'],
             'a rule has no example in which it fires'),
            (command + ['test', path, '--coverage', '--fail-on', 'no-conforming-example'],
             'a rule has no example in which it holds'))
    for command, why in runs:
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            detail = [line.strip() for line in (result.stdout + result.stderr).splitlines()
                      if line.strip().startswith(('!!', '..')) or 'does not' in line]
            problems.append(why + (': ' + '; '.join(detail[:5]) if detail else ''))
    return problems


def extract_base(ref, directory):
    """(scratch, path): the rule sets of git `ref` extracted below `scratch`; `path`
    does not exist when `ref` has no rule sets yet. An unknown `ref` raises
    CalledProcessError, any other failure of git RuntimeError."""
    top = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=directory,
                         capture_output=True, text=True, check=True).stdout.strip()
    relative = os.path.relpath(directory, top)
    subprocess.run(['git', 'rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}'], cwd=top,
                   capture_output=True, check=True)         # an unknown ref fails, loudly
    scratch = tempfile.mkdtemp(prefix='rulesets-base-')
    tree = ref if relative == os.curdir else f'{ref}:{relative.replace(os.sep, "/")}'
    present = subprocess.run(['git', 'cat-file', '-e', tree], cwd=top, capture_output=True)
    if present.returncode != 0:
        return scratch, os.path.join(scratch, relative)       # nothing there yet
    archive = subprocess.run(['git', 'archive', '--format=tar', ref, '--', relative], cwd=top,
                             capture_output=True)
    if archive.returncode != 0:
        shutil.rmtree(scratch, ignore_errors=True)
        error = archive.stderr.decode(errors='replace').strip()
        raise RuntimeError(f'git archive of {relative} at {ref} failed: {error}')
    path = os.path.join(scratch, 'base.tar')
    with open(path, 'wb') as handle:
        handle.write(archive.stdout)
    with tarfile.open(path) as tar:
        tar.extractall(scratch, filter='data') if hasattr(tarfile, 'data_filter') else tar.extractall(scratch)
    return scratch, os.path.join(scratch, relative)


def check(directory, base=None, semforge='semforge', tests=True):
    """{name: [problems]} of the rule sets in `directory`."""
    report = {}
    catalog = check_catalog(directory)
    if catalog:
        report['catalog.yaml'] = catalog
    base_sets = rulesets_of(base) if base else {}
    for abbreviation, path in rulesets_of(directory).items():
        name = f'uarules-{abbreviation}'
        problems = []
        descriptor = read_yaml(os.path.join(path, 'kms.yaml'))
        if descriptor.get('name') != name:
            problems.append(f'kms.yaml names {descriptor.get("name")!r}, not {name}')
        tests_block = descriptor.get('tests') or {}
        if float(tests_block.get('coverage', 0) or 0) != 100:
            problems.append('kms.yaml must declare tests.coverage: 100')
        read_rules(path, abbreviation, problems)
        problems += check_version(abbreviation, path, base_sets.get(abbreviation))
        if tests:
            problems += check_tests(path, semforge)
        if problems:
            report[name] = problems
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('directory', nargs='?', default=HERE, help='the rule sets (default: here)')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--base', help='a directory with the rule sets to compare the versions with')
    group.add_argument('--base-ref', help='a git ref whose rule sets the versions are compared with')
    parser.add_argument('--semforge', default='semforge',
                        help='the semforge command line, e.g. "venv/bin/python -m semforge"')
    parser.add_argument('--no-tests', action='store_true', help='skip the examples')
    args = parser.parse_args(argv)
    scratch = None
    base = args.base
    if base is not None and not os.path.isdir(base):
        print(f'--base {base} is no directory; nothing was checked', file=sys.stderr)
        return 2
    if args.base_ref:
        try:
            scratch, base = extract_base(args.base_ref, os.path.abspath(args.directory))
        except subprocess.CalledProcessError:
            print(f'{args.base_ref} is no ref of this repository; nothing was checked',
                  file=sys.stderr)
            return 2
        except RuntimeError as exc:
            print(f'{exc}; nothing was checked', file=sys.stderr)
            return 2
    try:
        report = check(os.path.abspath(args.directory), base, args.semforge, not args.no_tests)
    finally:
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)
    for name, problems in report.items():
        for problem in problems:
            print(f'{name}: {problem}')
    if not report:
        print('rule sets: ok')
    return 1 if report else 0


if __name__ == '__main__':
    sys.exit(main())
