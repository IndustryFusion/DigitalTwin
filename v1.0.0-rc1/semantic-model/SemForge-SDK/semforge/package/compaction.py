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

"""The compacted form of a package (openspec gh-1153-kms-compaction).

A package's knowledge holds far more than its validation reads: an OPC UA
package carries the descriptions, node ids and display names of every type of
its companion specifications. The compacted form keeps the knowledge triples
validation can read, and nothing else:

* every `rdf:type` and `rdfs:subClassOf` triple -- targets and class checks
  read them, and the `rdf` table's transitive closure is built from them
  (and from the `owl:TransitiveProperty` declarations, which are types);
* every triple whose predicate a target or a triple rule names; and every
  triple whose predicate a path or a property-pair constraint names, from a
  node a path can start at: an IRI, or a blank node a kept triple names (a
  path is followed from a focus node or a value node, never from a blank node
  nothing kept points at);
* every triple whose predicate is an IRI written in a SPARQL query of the
  shapes (taking every IRI of the query keeps more than needed, and is easy
  to prove);
* the two facts the shacl2flink compile reads about the shapes' own terms:
  the `rdfs:label` of a severity, the `rdfs:domain` of a
  `sh:targetSubjectsOf` predicate.

All triples of a kept predicate stay, so whatever is read through one --
including the closure of a transitive one -- is what it was. What a package
reads without naming a predicate cannot be bounded: a variable predicate over
the knowledge, a negated path, a closed shape. Those are refused, as is a
SPARQL query that does not parse. The one variable predicate allowed is the
NGSI-LD attribute pattern, `$this ?attribute [ ngsi-ld:hasValue ?v ]`: its
object is an attribute node of an entity, which the knowledge does not hold
-- checked, by refusing a knowledge with NGSI-LD triples when such a pattern
is used.

The rule is the design; `compact` checks it on the package's own models
before it writes anything.
"""

import os
import shutil
import tempfile
from dataclasses import dataclass, field

import rdflib
from rdflib import RDF, RDFS, BNode, Literal, URIRef, Variable
from rdflib.namespace import OWL, SH
from rdflib.paths import AlternativePath, InvPath, MulPath, NegatedPath, Path, SequencePath

from ..errors import PackageError

NGSILD = 'https://uri.etsi.org/ngsi-ld/'
KNOWLEDGE_DOCUMENT = 'knowledge/knowledge.ttl'

# Predicates whose value names a predicate the shape reads in every triple: targets select from all
# of them, and a triple rule's predicate is what it writes.
_SCANNING = (SH.targetSubjectsOf, SH.targetObjectsOf, SH.predicate)
# Predicates whose value names a predicate read from a focus or value node, like a path.
_FROM_NODES = (SH.equals, SH.disjoint, SH.lessThan, SH.lessThanOrEquals)
_QUERIES = (SH.select, SH.ask, SH.construct)
# A path expression: the predicates of a blank-node path.
_PATH_FORMS = (SH.inversePath, SH.alternativePath, SH.zeroOrMorePath, SH.oneOrMorePath,
               SH.zeroOrOnePath)
# What pySHACL puts in place of $PATH: the path of the shape using the component, kept anyway.
_PATH_STANDIN = URIRef('urn:semforge:compaction:path')


class CompactionRefused(PackageError):
    """The package reads its knowledge in a way the compaction cannot bound."""


@dataclass
class Selection:
    kept: rdflib.Graph
    predicates: set
    before: int
    unreached: int = 0       # kept blank nodes no IRI reaches: a query reads them (see compact)

    @property
    def after(self):
        return len(self.kept)


@dataclass
class Compacted:
    path: str
    name: str
    version: str
    digest: str
    source_digest: str
    before: int
    after: int
    models: int
    packed: object = None
    differences: list = field(default_factory=list)
    unreached: int = 0


# --- What is kept ---------------------------------------------------------------------------------

def _name(graph, node):
    if isinstance(node, URIRef):
        try:
            return graph.namespace_manager.normalizeUri(node)
        except Exception:  # pragma: no cover - a name rdflib cannot shorten
            return str(node)
    return str(node)


def _owner(graph, node):
    """The shape (or constraint component) a SPARQL node belongs to: the first named node above it."""
    seen = set()
    todo = [node]
    while todo:
        here = todo.pop(0)
        if isinstance(here, URIRef):
            return here
        if here in seen:
            continue
        seen.add(here)
        todo.extend(graph.subjects(None, here))
    return node


def _path_predicates(graph, node, out, inverse=False, seen=None):
    """The IRIs of a SHACL path expression, each with the direction it is followed in: `out` gets
    (predicate, False) for subject to object, (predicate, True) under an odd number of sh:inversePath."""
    seen = set() if seen is None else seen
    if isinstance(node, URIRef):
        out.add((node, inverse))
        return
    if (node, inverse) in seen or not isinstance(node, BNode):
        return
    seen.add((node, inverse))
    if (node, RDF.first, None) in graph:
        for item in rdflib.collection.Collection(graph, node):
            _path_predicates(graph, item, out, inverse, seen)
        return
    for form in _PATH_FORMS:
        for value in graph.objects(node, form):
            _path_predicates(graph, value, out, inverse != (form == SH.inversePath), seen)


def _query_text(graph, node, text):
    from ..validate.prefixes import lines

    return '\n'.join(lines(graph, node) + [text.replace('$PATH', f'<{_PATH_STANDIN}>')])


def _all_prefixes(graph):
    found = {(graph.value(d, SH.prefix), graph.value(d, SH.namespace))
             for d in graph.objects(None, SH.declare)}
    return [f'PREFIX {p}: <{n}>' for p, n in sorted(found, key=str) if p is not None and n is not None]


def _parse(graph, node, text):
    """The algebra of a query, with the prefixes it declares -- or, as pySHACL reads a query whose
    sh:prefixes names no ontology, those of the whole shapes graph."""
    from rdflib.plugins.sparql import prepareQuery
    from rdflib.plugins.sparql.parser import parseUpdate
    from rdflib.plugins.sparql.algebra import translateUpdate

    attempts = [_query_text(graph, node, text),
                '\n'.join(_all_prefixes(graph) + [text.replace('$PATH', f'<{_PATH_STANDIN}>')])]
    error = None
    for attempt in attempts:
        try:
            return prepareQuery(attempt).algebra
        except Exception as exc:  # noqa: BLE001 - any parser error means: does not parse
            error = exc
        try:
            return translateUpdate(parseUpdate(attempt))
        except Exception:  # noqa: BLE001
            pass
    raise error


def _path_iris(path, out, negated):
    if isinstance(path, URIRef):
        out.add(path)
    elif isinstance(path, NegatedPath):
        negated.append(path)
    elif isinstance(path, (SequencePath, AlternativePath)):
        for arg in path.args:
            _path_iris(arg, out, negated)
    elif isinstance(path, MulPath):
        _path_iris(path.path, out, negated)
    elif isinstance(path, InvPath):
        _path_iris(path.arg, out, negated)


def _walk(node, iris, variables, negated, seen):
    """Every IRI of a query's algebra; the variable-predicate patterns of its BGPs, each with
    whether an NGSI-LD predicate anchors its object in the same BGP."""
    if id(node) in seen:
        return
    if isinstance(node, (dict, list, tuple, set)) or hasattr(node, 'items'):
        seen.add(id(node))
    if hasattr(node, 'name') and getattr(node, 'name', None) == 'BGP':
        triples = node.get('triples') or []
        anchored = {s for s, p, _ in triples if isinstance(p, URIRef) and str(p).startswith(NGSILD)}
        for s, p, o in triples:
            for term in (s, o):
                if isinstance(term, URIRef):
                    iris.add(term)
            if isinstance(p, URIRef):
                iris.add(p)
            elif isinstance(p, Variable):
                variables.append(((s, p, o), o in anchored))
            elif isinstance(p, Path):
                _path_iris(p, iris, negated)
        return
    if isinstance(node, Path):
        _path_iris(node, iris, negated)
    elif isinstance(node, URIRef):
        iris.add(node)
    elif isinstance(node, dict) or hasattr(node, 'items'):
        for value in node.values():
            _walk(value, iris, variables, negated, seen)
    elif isinstance(node, (list, tuple, set)):
        for value in node:
            _walk(value, iris, variables, negated, seen)


def _closed(graph):
    return sorted((s for s, o in graph.subject_objects(SH.closed)
                   if isinstance(o, Literal) and o.toPython() is True), key=str)


def _unreached(graph):
    """The blank nodes of `graph` that no IRI and no typed blank node points at, directly or along
    other blank nodes: the untyped cells of a list whose owner's triple is gone, kept because a
    query reads their predicate in every triple."""
    pointed = {}
    blanks = set()
    starts = set()
    for s, p, o in graph:
        blanks.update(t for t in (s, o) if isinstance(t, BNode))
        if p == RDF.type or not isinstance(s, BNode):
            starts.add(s)
        if isinstance(o, BNode):
            pointed.setdefault(s, set()).add(o)
    seen = set(starts)
    todo = list(starts)
    while todo:
        for other in pointed.get(todo.pop(), ()):
            if other not in seen:
                seen.add(other)
                todo.append(other)
    return len(blanks - seen)


def select(shapes, knowledge):
    """The knowledge triples validation can read under `shapes`. Raises CompactionRefused."""
    closed = _closed(shapes)
    if closed:
        raise CompactionRefused(
            f'the shape {_name(shapes, _owner(shapes, closed[0]))} is closed (sh:closed true): it reports '
            f'every predicate its focus nodes have, so no knowledge triple can be dropped')

    predicates = {RDF.type, RDFS.subClassOf}
    for naming in _SCANNING:
        predicates.update(o for o in shapes.objects(None, naming) if isinstance(o, URIRef))
    directed = set()         # (predicate, inverse) a path follows
    for value in shapes.objects(None, SH.path):
        _path_predicates(shapes, value, directed)
    for naming in _FROM_NODES:
        directed.update((o, False) for o in shapes.objects(None, naming) if isinstance(o, URIRef))

    attribute_patterns = []
    for kind in _QUERIES:
        for node, text in sorted(shapes.subject_objects(kind), key=lambda pair: str(pair[1])):
            owner = _name(shapes, _owner(shapes, node))
            try:
                algebra = _parse(shapes, node, str(text))
            except Exception as exc:  # noqa: BLE001
                raise CompactionRefused(f'the SPARQL query of {owner} does not parse ({exc}); '
                                        f'what it reads cannot be bounded') from exc
            iris, variables, negated = set(), [], []
            _walk(algebra, iris, variables, negated, set())
            if negated:
                raise CompactionRefused(f'the SPARQL query of {owner} has a negated property path '
                                        f'({negated[0].n3()}): it reads every other predicate')
            for pattern, anchored in variables:
                if not anchored:
                    shown = ' '.join(t.n3() for t in pattern)
                    raise CompactionRefused(
                        f'the SPARQL query of {owner} has a variable predicate ({shown}): a variable '
                        f'predicate can read any knowledge triple. Only the NGSI-LD attribute pattern '
                        f'($this ?attribute [ ngsi-ld:hasValue ?value ], in one group) is allowed')
                attribute_patterns.append(owner)
            predicates.update(iris - {_PATH_STANDIN})

    if attribute_patterns:
        for s, p, o in knowledge:
            if str(p).startswith(NGSILD):
                raise CompactionRefused(
                    f'{attribute_patterns[0]} reads entity attributes with a variable predicate, and the '
                    f'knowledge holds the NGSI-LD triple {s.n3()} {p.n3()} {o.n3()}: that pattern could '
                    f'read it')

    severities = set(shapes.objects(None, SH.severity))
    subjects_of = set(shapes.objects(None, SH.targetSubjectsOf))
    # A transitive property's closure (the rdf table's) is built from all its triples: kept whole.
    transitive = set(knowledge.subjects(RDF.type, OWL.TransitiveProperty))
    predicates |= {p for p, _ in directed} & transitive
    forward = {p for p, inverse in directed if not inverse} - predicates
    backward = {p for p, inverse in directed if inverse} - predicates
    kept = rdflib.Graph()
    reached = set()          # the blank nodes a kept triple names
    by_subject = {}          # predicates followed forward, from the subject
    by_object = {}           # predicates followed under sh:inversePath, from the object
    for s, p, o in knowledge:
        if p in predicates or (p == RDFS.label and s in severities) or \
                (p == RDFS.domain and s in subjects_of):
            kept.add((s, p, o))
            reached.update(t for t in (s, o) if isinstance(t, BNode))
            continue
        if p in forward:
            by_subject.setdefault(s, []).append((p, o))
        if p in backward:
            by_object.setdefault(o, []).append((s, p))
    # A path is followed from a focus or value node: from an IRI, or from a blank node a kept triple
    # names, forward from a triple's subject, backward (sh:inversePath) from its object. A blank
    # node only a dropped triple names cannot be reached (the cells of a list whose owner's predicate
    # no shape reads).
    todo = [n for n in list(by_subject) + list(by_object) if not isinstance(n, BNode) or n in reached]
    done = set()
    while todo:
        node = todo.pop()
        if node in done:
            continue
        done.add(node)
        for p, o in by_subject.get(node, ()):
            kept.add((node, p, o))
            if isinstance(o, BNode) and o not in reached:
                reached.add(o)
                todo.append(o)
        for s, p in by_object.get(node, ()):
            kept.add((s, p, node))
            if isinstance(s, BNode) and s not in reached:
                reached.add(s)
                todo.append(s)
    return Selection(kept=kept, predicates=predicates | forward | backward, before=len(knowledge),
                     unreached=_unreached(kept))


# --- The compacted form ---------------------------------------------------------------------------

def _knowledge_of(root, report):
    """The knowledge role, parsed as the package check parses it: documents in role order."""
    graph = rdflib.Graph()
    for rel in report.roles['knowledge']:
        graph.parse(os.path.join(root, rel), format='turtle')
    return graph


def _blank_labels(graph):
    """A label for every blank node of `graph` that depends on the graph only, not on how it was
    parsed: each node's signature is refined from its neighbours until the partition is stable
    (Weisfeiler-Lehman). The knowledge's blank nodes are trees below IRIs -- lists, restrictions --
    where that tells apart every two nodes that are not interchangeable; interchangeable ones give
    the same text whichever label each gets."""
    import hashlib

    blanks = set()
    out_edges, in_edges = {}, {}
    for s, p, o in graph:
        if isinstance(s, BNode):
            blanks.add(s)
            out_edges.setdefault(s, []).append((p, o))
        if isinstance(o, BNode):
            blanks.add(o)
            in_edges.setdefault(o, []).append((s, p))
    signature = {b: '' for b in blanks}

    def shown(term):
        return signature[term] if isinstance(term, BNode) else term.n3()

    # The blank nodes joined through other blank nodes: a signature depends only on its own tree,
    # since IRIs and literals are the same for every node.
    tree = {b: b for b in blanks}

    def root(b):
        while tree[b] != b:
            tree[b] = tree[tree[b]]
            b = tree[b]
        return b

    for b, edges in out_edges.items():
        for _, o in edges:
            if isinstance(o, BNode):
                tree[root(o)] = root(b)
    members = {}
    for b in blanks:
        members.setdefault(root(b), []).append(b)

    def refine(scope):
        classes = len({signature[b] for b in scope})
        while True:
            refined = {}
            for b in scope:
                parts = [signature[b]] + \
                    sorted(f'>{p.n3()} {shown(o)}' for p, o in out_edges.get(b, ())) + \
                    sorted(f'<{shown(s)} {p.n3()}' for s, p in in_edges.get(b, ()))
                refined[b] = hashlib.sha256('\n'.join(parts).encode('utf-8')).hexdigest()
            signature.update(refined)
            count = len({signature[b] for b in scope})
            if count == classes:
                return
            classes = count

    refine(list(blanks))
    # Nodes still alike are interchangeable: single one out, and refine again, so that what hangs
    # below it is told apart consistently with it (two equal lists of one subject).
    while True:
        groups = {}
        for b in blanks:
            groups.setdefault(signature[b], []).append(b)
        tied = sorted(key for key, members in groups.items() if len(members) > 1)
        if not tied:
            break
        chosen = min(groups[tied[0]], key=str)
        signature[chosen] = hashlib.sha256((signature[chosen] + '*').encode('utf-8')).hexdigest()
        refine([b for r in {root(m) for m in groups[tied[0]]} for b in members[r]])
    ordered = sorted(blanks, key=lambda b: signature[b])
    return {b: BNode(f'b{i}') for i, b in enumerate(ordered)}


def _write_knowledge(path, kept):
    """Sorted N-Triples (valid Turtle) with canonical blank-node labels: the same package gives
    the same bytes."""
    labels = _blank_labels(kept)
    out = rdflib.Graph()
    for s, p, o in kept:
        out.add((labels.get(s, s), p, labels.get(o, o)))
    text = out.serialize(format='nt', encoding='utf-8').decode('utf-8')
    lines = sorted(line for line in text.splitlines() if line.strip())
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write('# The compacted knowledge: what the package\'s validation reads '
                     '(`semforge compact`).\n')
        handle.write('\n'.join(lines) + '\n')


def _write_descriptor(source, target, record):
    from ruamel.yaml import YAML

    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.width = 4096
    with open(source, encoding='utf-8') as handle:
        data = yaml.load(handle)
    data['compactedFrom'] = record
    with open(target, 'w', encoding='utf-8') as handle:
        handle.write('# Compacted by `semforge compact`: the knowledge holds what validation reads. '
                     'Do not edit:\n# change the source package and compact it again.\n')
        yaml.dump(data, handle)


def _results(report):
    return sorted((r.key(), r.status.name, r.value, r.value_datatype, r.message) for r in report.results)


def _differences(package, full, compacted, model_name='model-instance.jsonld'):
    """[(model, first result that differs)] between validating with the full and the compacted
    knowledge, for the main model and every example; and the number of models compared."""
    from ..expect import load_expectations
    from ..expect.store import compose
    from ..validate.orchestrator import validate_graphs

    models = [(model_name, package.model)]
    for example in load_expectations(package.path).examples:
        models.append((example.path, compose(package, example)))
    differences = []
    for name, data in models:
        one = _results(validate_graphs(data, package.shapes, full, strict=False))
        two = _results(validate_graphs(data, package.shapes, compacted, strict=False))
        if one != two:
            first = next((a, b) for a, b in zip(one + [None] * len(two), two + [None] * len(one))
                         if a != b)
            differences.append((name, first))
    return differences, len(models)


def compact(root, out, check_validation=True, record_digest=None):
    """Write the compacted form of the format 1 package at `root` into `out`. Returns Compacted.

    `record_digest`: the digest compactedFrom records instead of the package's own, for a package
    assembled from one with components (`semforge compact` records that one)."""
    import semforge

    from . import components as comp
    from .conformance import check
    from .loader import load

    root = os.path.abspath(root)
    out = os.path.abspath(out)
    if comp.declares_components(root):
        raise CompactionRefused('the package declares components: assemble it and compact '
                                'the assembled form (`semforge compact` does both)')
    report = check(root)
    if not report.ok:
        raise PackageError('the package does not verify:\n' +
                           '\n'.join(f'  - {p}' for p in report.problems))
    if os.path.exists(out) and (not os.path.isdir(out) or os.listdir(out)):
        raise PackageError(f'{out} exists and is not empty')

    package = load(root)
    knowledge = _knowledge_of(root, report)
    selection = select(package.shapes, knowledge)

    differences, models = [], 0
    if check_validation:
        differences, models = _differences(package, knowledge, selection.kept,
                                           ', '.join(report.roles['model-instance']))
        if differences:
            name, (full, compacted) = differences[0]
            raise PackageError(
                f'the compacted knowledge validates differently, nothing written: {len(differences)} '
                f'model(s) differ, first {name}: with the full knowledge {full}, compacted {compacted}')

    parent = os.path.dirname(out)
    os.makedirs(parent, exist_ok=True)
    staging = tempfile.mkdtemp(prefix='.compact-', dir=parent)
    try:
        knowledge_documents = set(report.roles['knowledge'])
        for rel in report.members:
            if rel in knowledge_documents or rel == report.descriptor:
                continue
            target = os.path.join(staging, *rel.split('/'))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(root, *rel.split('/')), target)
        _write_knowledge(os.path.join(staging, *KNOWLEDGE_DOCUMENT.split('/')), selection.kept)
        _write_descriptor(os.path.join(root, report.descriptor), os.path.join(staging, 'kms.yaml'), {
            'digest': record_digest or report.digest,
            'semforge': semforge.__version__,
            'knowledge': {'before': selection.before, 'after': selection.after},
        })
        written = check(staging)
        if not written.ok:
            raise PackageError('the compacted form does not verify:\n' +
                               '\n'.join(f'  - {p}' for p in written.problems))
        if os.path.isdir(out):
            os.rmdir(out)
        os.replace(staging, out)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    final = check(out, parse=False)
    return Compacted(path=out, name=final.name, version=final.version, digest=final.digest,
                     source_digest=record_digest or report.digest, before=selection.before,
                     after=selection.after,
                     models=models, unreached=selection.unreached)


def compacted_from(root):
    """The `compactedFrom` record of a package's descriptor, or None."""
    from . import components as comp

    record = comp._descriptor(root).get('compactedFrom')
    return record if isinstance(record, dict) else None
