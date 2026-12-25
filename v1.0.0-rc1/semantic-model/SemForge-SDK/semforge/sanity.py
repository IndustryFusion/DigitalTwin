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

"""Sanity: references that point at nothing, and declarations nothing uses.

Every artifact of a package names terms the others are supposed to define, and
each of those links can break without anything failing. A `sh:path` to an
attribute the knowledge no longer declares still parses, still validates, and
still selects whatever data happens to carry the key -- it has simply stopped
meaning anything the package can explain. A SPARQL body that reads a removed
attribute matches nothing, which reads exactly like a rule that is satisfied.
An expectation that asserts a constraint which no longer exists fails, but it
says "did not fire", which sends the reader looking for a data problem.

So this is the cross-artifact check, one finding per broken link, placed on the
line that holds it:

  undeclared-path    sh:path names an attribute the knowledge does not declare
  undeclared-class   sh:class / sh:targetClass names an undeclared class
  sparql-undeclared  a SPARQL body names an undeclared term of the package's
                     own namespaces (a warning: a query is checked by token,
                     not by meaning)
  message-variable   a SPARQL constraint's sh:message names a variable its
                     query does not select (a warning): it stays as text, and
                     the platform's SQL reads a column that is not there
  message-apostrophe an apostrophe in it (a warning): it ends the text in
                     the SQL the platform compiles
  message-missing    a SPARQL constraint without sh:message (a warning): the
                     platform compiles only one that has a message
  stale-assert       an expectation names a constraint no shape declares
  severity-unknown   an sh:severity that is no severity level: not SHACL's
                     violation/warning/info, nor an individual of sh:Severity
                     or a class derived from it
  severity-unlinked  a class whose individuals are used as severities but which
                     is not declared a kind of sh:Severity (information)
  unused-attribute   a declared attribute nothing uses (information)
  count-impossible   a property shape whose sh:minCount is above its
                     sh:maxCount: no data can ever satisfy it, so every
                     entity it judges fails -- for a reason no data can fix
  json-never-holds   sh:datatype rdf:JSON anywhere but a JsonProperty's json
                     (a warning): a JSON object elsewhere is read as nodes,
                     so no NGSI-LD data satisfies it
  id-not-iri         an entity id in the data that is not an absolute IRI:
                     NGSI-LD requires one, and every reader resolves a
                     relative id against a base of its own
  dataset-not-iri    a datasetId in the data that is not an IRI: the context
                     reads it as one, so a plain word silently becomes another
  dataset-none       an explicit "datasetId": "@none" -- the platform's name
                     for the default instance, which in the data is the one
                     WITHOUT a datasetId; written, it is a different instance
  dataset-unregistered  a datasetId in no namespace the package registers:
                     it has no attribute[prefix:name] to be read by
  unit-unknown       a unitCode in the data that is neither one of the curated
                     UN/CEFACT Rec 20 codes nor a unit of the package's own
  observed-at-invalid   an observedAt that is no timestamp: the platform reads
                     it as none -- the instance counts as now
  observed-at-format    an observedAt that is a timestamp but not in the kms
                     form (YYYY-MM-DDTHH:mm:ss.SSSZ), in which text order is
                     time order
  observed-at-mixed     one datasetId with stamped and unstamped instances: the
                     unstamped one counts as now and supersedes every stamp
  observed-at-order     the observations of one datasetId out of time order in
                     the file: Scorpio and the bridge take the LAST one, the
                     attribute view the latest -- they would disagree
  dataset-duplicate  two instances of one attribute share a datasetId and an
                     observedAt (or both carry none): one update, written
                     twice -- the platform keeps only the last, so a count
                     over them tests what it never sees

Undeclared keys in the DATA are expect.vocabulary's, which predates this and
already places them; `check` reports both.

Each finding carries a `fix` -- what a quick fix needs to act on it -- so the
editor can offer "Declare it", "Remove this use" or "Delete attribute" without
recomputing anything.
"""

import os
from dataclasses import dataclass, field

from rdflib import BNode, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, RDF, RDFS, SH, XSD

STANDARD = (str(RDF), str(RDFS), str(OWL), str(XSD), str(SH))
# The predicates whose object is (part of) a property path, so the term right
# after one of them is a path use -- `sh:path X`, `[ sh:inversePath X ]`.
PATH_PREDICATES = {str(SH.path), str(SH.inversePath), str(SH.alternativePath),
                   str(SH.zeroOrMorePath), str(SH.oneOrMorePath),
                   str(SH.zeroOrOnePath)}
NGSILD = 'https://uri.etsi.org/ngsi-ld/'


@dataclass
class SanityFinding:
    file: str
    line: int
    severity: str               # error | warning | information
    code: str                   # undeclared-path | ...
    message: str
    subject: str = ''           # the term the finding is about
    fix: dict = field(default_factory=dict)


# --- what the package declares --------------------------------------------------

def _declared(package):
    """Every IRI the knowledge or the NGSI-LD vocabulary declares."""
    from .rdfio.frozen import derived

    return derived(package.knowledge, 'declared', lambda: frozenset(_declare(package)),
                   depends=(package.vocabulary,))


def _declare(package):
    found = {str(s) for s in package.knowledge.subjects(None, None)
             if isinstance(s, URIRef)}
    try:
        found |= {str(s) for s in package.vocabulary.subjects(None, None)
                  if isinstance(s, URIRef)}
    except Exception:                              # noqa: BLE001
        pass
    return found


def _is_standard(iri):
    return iri.startswith(STANDARD) or iri == NGSILD


def _own_namespaces(package):
    """Namespaces the knowledge declares terms in -- the package's own words.

    A SPARQL body is full of IRIs; only those in the package's own namespaces
    are claims about the package. `schema:` or `ex:` in a query is somebody
    else's business.
    """
    from .cooked.knowledge import _namespace_of

    return {_namespace_of(s) for s in package.knowledge.subjects(RDF.type, None)
            if isinstance(s, URIRef)} - {str(n) for n in (RDF, RDFS, OWL, XSD, SH)}


def _path_iris(graph, node, seen=None):
    """Every IRI in a property path: plain, inverse, sequence, alternative."""
    seen = seen if seen is not None else set()
    if isinstance(node, URIRef):
        return {str(node)}
    if not isinstance(node, BNode) or node in seen:
        return set()
    seen.add(node)
    found = set()
    if (node, RDF.first, None) in graph:
        for item in Collection(graph, node):
            found |= _path_iris(graph, item, seen)
        return found
    for predicate in (SH.inversePath, SH.alternativePath, SH.zeroOrMorePath,
                      SH.oneOrMorePath, SH.zeroOrOnePath):
        for inner in graph.objects(node, predicate):
            found |= _path_iris(graph, inner, seen)
    return found


# --- the shapes -----------------------------------------------------------------

def _shape_checks(package, declared):
    """undeclared-path, undeclared-class and sparql-undeclared, placed on the
    exact term in the file that writes it."""
    from .rdfio import terms

    # The paths of the data. A parameter's sh:path (of a constraint component,
    # a function, a target type) names the parameter, not an attribute.
    parameters = set(package.shapes.objects(None, SH.parameter))
    path_iris = set()
    for holder, path in package.shapes.subject_objects(SH.path):
        if holder not in parameters:
            path_iris |= _path_iris(package.shapes, path)
    class_iris = {str(o) for p in (SH['class'], SH.targetClass)
                  for o in package.shapes.objects(None, p) if isinstance(o, URIRef)}
    own = _own_namespaces(package)
    shapes = {str(s) for s in package.shapes.subjects(RDF.type, SH.NodeShape)}

    out = []
    for path in package.files('shapes'):
        if not os.path.isfile(path):
            continue
        with open(path, encoding='utf-8') as handle:
            text = handle.read()
        found = terms(text)
        reported = set()
        for index, term in enumerate(found):
            iri = term.iri
            resolved = '://' in iri or iri.startswith('urn:')
            if not resolved or _is_standard(iri) or iri in declared:
                continue
            previous = found[index - 1].iri if index else ''
            key = (iri, term.line)
            if key in reported:
                continue
            if term.quoted:
                if any(iri.startswith(n) for n in own) and iri not in shapes:
                    reported.add(key)
                    out.append(SanityFinding(
                        file=os.path.abspath(path), line=term.line,
                        severity='warning', code='sparql-undeclared',
                        subject=iri,
                        message=f'{term.raw} is read by this query but the '
                                f'knowledge does not declare it. A query that '
                                f'names a term nothing defines matches nothing '
                                f'-- which reads exactly like a rule that is '
                                f'satisfied.',
                        fix={'declare': iri}))
                continue
            if iri in path_iris and previous in PATH_PREDICATES:
                reported.add(key)
                out.append(SanityFinding(
                    file=os.path.abspath(path), line=term.line,
                    severity='error', code='undeclared-path', subject=iri,
                    message=f'sh:path {term.raw} names an attribute the '
                            f'knowledge does not declare. The constraint still '
                            f'selects whatever data carries the key, but '
                            f'nothing says what it means -- declare it, or '
                            f'remove this property shape.',
                    fix={'declare': iri, 'remove': 'property',
                         'file': os.path.abspath(path), 'offset': term.start}))
            elif iri in class_iris and previous in (str(SH['class']),
                                                    str(SH.targetClass)):
                reported.add(key)
                which = 'sh:targetClass' if previous == str(SH.targetClass) \
                    else 'sh:class'
                out.append(SanityFinding(
                    file=os.path.abspath(path), line=term.line,
                    severity='error', code='undeclared-class', subject=iri,
                    message=f'{which} {term.raw} names a class the knowledge '
                            f'does not declare, so no entity can be typed as '
                            f'it from the model -- '
                            + ('the shape judges nothing.'
                               if which == 'sh:targetClass'
                               else 'the constraint can never be satisfied.')))
    return out


# --- the expectations -----------------------------------------------------------

class Known(set):
    """The constraints enumerated from the shapes -- what coverage counts --
    which also recognises, `in`, the ones that cannot be listed beforehand
    because they are named by what they fire on: sh:closed by the attribute
    that should not be there, a query by its property shape. They are judged,
    fire and are asserted like any other."""

    # sh: parameter -> the component it makes fire.
    UNLISTED = {'closed': 'Closed', 'languageIn': 'LanguageIn', 'uniqueLang': 'UniqueLang',
                'equals': 'Equals', 'disjoint': 'Disjoint', 'lessThan': 'LessThan',
                'lessThanOrEquals': 'LessThanOrEquals', 'qualifiedMinCount': 'QualifiedMinCount',
                'qualifiedMaxCount': 'QualifiedMaxCount', 'sparql': 'SPARQL',
                'expression': 'Expression'}

    def __init__(self, listed, shapes, names):
        from .validate.normalise import local

        super().__init__(listed)
        # A property shape with a target of its own is also named by its path.
        self._by_path = {f'{name}/{local(path)}/{reference.rsplit("/", 1)[-1]}'
                         for name, shape in names.items()
                         for path in shapes.objects(shape, SH.path) if isinstance(path, URIRef)
                         for reference in listed if reference.startswith(f'{name}/')}
        self._shapes, self._names, self._declared = shapes, names, {}

    def __contains__(self, reference):
        if super().__contains__(reference) or reference in self._by_path:
            return True
        name, _, rest = str(reference).partition('/')
        shape = self._names.get(name)
        if shape is None or not rest:
            return False
        if name not in self._declared:
            found = {str(p).rsplit('#', 1)[-1] for _, p, _ in self._shapes.cbd(shape)
                     if str(p).startswith(str(SH))}
            self._declared[name] = {component + 'ConstraintComponent' for parameter, component
                                    in self.UNLISTED.items() if parameter in found}
        return rest.rsplit('/', 1)[-1] in self._declared[name]


def known_constraints(package):
    """Every constraint reference an expectation may name."""
    from .validate.applicable import constraints_of_shape
    from .validate.normalise import curie
    from .validate.shapes import targeted_shapes

    out, names = set(), {}
    for shape in targeted_shapes(package.shapes):
        name = curie(package.shapes, shape)
        names[name] = shape
        for attribute, component in constraints_of_shape(shape, package.shapes):
            out.add(f'{name}/{attribute}/{component}' if attribute
                    else f'{name}/{component}')
    return Known(out, package.shapes, names)


def _assert_lines(source):
    """[(entry path, assert index, line, constraint)] from one expectations
    file, with the line each `constraint:` sits on."""
    from .expect.store import _yaml

    with open(source, encoding='utf-8') as handle:
        raw = _yaml().load(handle) or {}
    out = []
    for entry in raw.get('examples') or []:
        for position, item in enumerate(entry.get('asserts') or []):
            try:
                line = item.lc.line + 1
            except Exception:                      # noqa: BLE001
                line = 1
            out.append((entry.get('path', ''), position, line,
                        str(item.get('constraint', ''))))
    return out


def _expectation_checks(package):
    from .expect.stale import suggestion
    from .expect.store import expectation_files

    known = known_constraints(package)
    out = []
    for source in expectation_files(package.path):
        for path, position, line, constraint in _assert_lines(source):
            if constraint in known:
                continue
            shape = constraint.split('/')[0]
            # What the shape does declare -- of the same constraint type first:
            # the likeliest meant.
            kind = constraint.rsplit('/', 1)[-1]
            near = sorted((k for k in known if k.startswith(shape + '/')),
                          key=lambda k: (not k.endswith('/' + kind), k))
            meant = suggestion(constraint, known)
            hint = (f' {shape} declares: {", ".join(near[:4])}'
                    + (' …' if len(near) > 4 else '')) if near else \
                f' No shape is called {shape}.'
            if meant:
                hint += f' Renamed? {meant} declares the same constraint.'
            out.append(SanityFinding(
                file=os.path.abspath(source), line=line, severity='error',
                code='stale-assert', subject=constraint,
                message=f'{path} asserts {constraint}, a constraint no shape '
                        f'declares -- it can never fire, so this case fails for '
                        f'a reason that has nothing to do with its data.' + hint,
                fix={'remove': 'assert', 'file': os.path.abspath(source),
                     'case': path, 'index': position, 'suggest': meant}))
    return out


# --- declared and unused --------------------------------------------------------

def _unused_attributes(package):
    """Declared NGSI-LD attributes that no shape, query or document names."""
    from .cooked.choices import attribute_terms
    from .editor.references import used_iris

    used = used_iris(package)
    out = []
    index = package.index('knowledge')
    for entry in attribute_terms(package):
        if not entry.ngsild or entry.iri in used:
            continue
        where, block = index.block_for(URIRef(entry.iri))
        if block is None:
            continue
        out.append(SanityFinding(
            file=os.path.abspath(where), line=block.start_line,
            severity='information', code='unused-attribute', subject=entry.iri,
            message=f'{entry.term} is declared but no shape, query or document '
                    f'uses it. Delete it, or constrain it on the type that '
                    f'carries it.',
            fix={'delete': entry.iri}))
    return out


def _severity_checks(package):
    """Severities that are not levels, and classes of levels not linked to
    sh:Severity -- the vocabulary SemForge reads them in."""
    from .cooked.severity import levels, severity_classes
    from .validate.normalise import curie

    def owner(node):
        # Up from a constraint's blank node -- through sh:property, sh:sparql,
        # a list -- to the named shape whose statement holds it.
        seen = set()
        while not isinstance(node, URIRef) and node not in seen:
            seen.add(node)
            node = next(iter(package.shapes.subjects(None, node)), None)
            if node is None:
                return None
        return node

    known = {level['iri'] for level in levels(package)}
    shapes_index = package.index('shapes')
    out = []
    for node, value in sorted(package.shapes.subject_objects(SH.severity), key=str):
        if str(value) in known:
            continue
        shape = owner(node)
        at = shapes_index.locator(str(shape)) if shape is not None else ''
        file, _, line = at.rpartition(':') if at else ('', '', '1')
        name = curie(package.shapes, URIRef(str(value)))
        out.append(SanityFinding(
            file=file or package.files('shapes')[0], line=int(line or 1),
            severity='warning', code='severity-unknown', subject=str(value),
            message=f'{curie(package.shapes, shape) if shape is not None else "a shape"} '
                    f'uses {name} as a severity, which is no severity level: not SHACL\'s '
                    f'violation, warning or info, nor an individual of sh:Severity or of '
                    f'a class derived from it. Declare it as one, or pick a level.'))
    knowledge_index = package.index('knowledge')
    for cls in severity_classes(package):
        if cls['linked']:
            continue
        at = knowledge_index.locator(cls['iri'])
        if not at:
            continue
        file, _, line = at.rpartition(':')
        out.append(SanityFinding(
            file=file, line=int(line), severity='information', code='severity-unlinked',
            subject=cls['iri'],
            message=f'{cls["term"]} holds the severity levels this package uses, but is not '
                    f'declared a kind of sh:Severity -- the class SHACL gives severities.',
            fix={'link': cls['iri']}))
    return out


# --- the messages of SPARQL constraints -----------------------------------------

def _message_checks(package):
    """message-variable, message-apostrophe, message-missing: what is wrong in
    the sh:message of a SPARQL constraint, on the line that holds it."""
    from .cooked.sparqlbench import _bodies, _literal, _messages, _prefix_lines
    from .sparql.message import check, variables
    from .validate.normalise import curie

    graph, out = package.shapes, []
    for shape in sorted({s for s in graph.subjects(SH.sparql, None) if isinstance(s, URIRef)}):
        wrong = []                                 # [(query, message or None, problem)]
        for node in graph.objects(shape, SH.sparql):
            query = graph.value(node, SH.select)
            if query is None:
                continue
            messages = [str(m) for m in graph.objects(node, SH.message)]
            # Only a shape with a target class is compiled at all.
            if not messages and (shape, SH.targetClass, None) in graph:
                messages = ['']
            for message in messages:
                known = variables(str(query), _prefix_lines(package, node)) \
                    if '{' in message else None
                wrong += [(str(query), message, problem) for problem in check(message, known)]
        if not wrong:
            continue
        try:
            bodies = _bodies(package, shape)
        except Exception:                          # noqa: BLE001 -- not written in this package
            continue
        index = package.index('shapes')
        first = index.block_for(shape)[0]
        for query, message, problem in wrong:
            at, text, path = None, index.source_of(first), first
            for kind, body, text_of, path_of in bodies:
                if kind == 'constraint' and _literal(body.parameter('sh:select')[2]) == query:
                    text, path = text_of, path_of
                    at = next((start for start, _, token in _messages(text, body)
                               if token and _literal(token) == message),
                              body.parameter('sh:select')[0] if not message else None)
                    if at is not None:
                        break
            line = text.count('\n', 0, at) + 1 if at is not None else \
                int(package.index('shapes').locator(str(shape)).rpartition(':')[2] or 1)
            out.append(SanityFinding(
                file=os.path.abspath(path), line=line, severity='warning', code=problem.code,
                subject=str(shape), message=(
                    f'{curie(graph, shape)}: ' + (f'in the message "{message}", ' if message else
                                                  'a SPARQL constraint: ') + problem.message)))
    return out


# --- counts no data can satisfy --------------------------------------------------

# A shapes file's text -> its impossible counts: parsing it again after every
# validation cost 1.3 s on the OPC UA pump shapes.
_IMPOSSIBLE = {}


def _impossible(text, compute):
    if text not in _IMPOSSIBLE:
        if len(_IMPOSSIBLE) > 16:
            _IMPOSSIBLE.clear()
        _IMPOSSIBLE[text] = compute()
    return _IMPOSSIBLE[text]


RDF_JSON = URIRef(str(RDF) + 'JSON')
CLIMB = (SH['or'], SH['and'], SH.xone, SH['not'], RDF.first, RDF.rest)


def _judged(graph, node, through=CLIMB):
    """(the node that says sh:path, its path) for conditions at `node`, out
    through sh:or / sh:and / sh:xone / sh:not and their lists -- or (None, None)."""
    seen, todo = set(), [node]
    while todo:
        current = todo.pop()
        if current in seen:
            continue
        seen.add(current)
        path = graph.value(current, SH.path)
        if path is not None:
            return current, path
        todo.extend(s for s, p in graph.subject_predicates(current) if p in through)
    return None, None


def _json_checks(package):
    """json-never-holds: sh:datatype rdf:JSON where no NGSI-LD data can have it.

    rdf:JSON is what a JsonProperty's `json` is -- JSON-LD's "@json". A JSON
    object in a Property's `value`, or as an item of a ListProperty's
    `valueList`, is expanded into nodes; a number or a text, into an xsd:
    literal. The OPC UA tools write "a list of rdf:JSON values" for JSON
    Variables: that form can never hold.
    """
    from .ngsild.kinds import NGSILD, payload_of
    from .rdfio import terms

    graph = package.shapes
    said = {}
    for node in set(graph.subjects(SH.datatype, RDF_JSON)):
        holder, path = _judged(graph, node)
        if path is None or str(path) == NGSILD + 'hasJSON':
            continue
        if isinstance(path, BNode):
            where = 'on each item of a list'
        elif payload_of(str(path)):
            where = f'on its {payload_of(str(path))}'
        else:
            where = 'on the attribute node itself'
        # The attribute it belongs to: up through sh:property as well, past
        # the value layers and the list's member shape.
        attribute, current = path, holder
        while attribute is None or isinstance(attribute, BNode) or payload_of(str(attribute)):
            parents = [s for s, p in graph.subject_predicates(current)
                       if p in CLIMB + (SH.property,)]
            if not parents:
                break
            current = parents[0]
            attribute = graph.value(current, SH.path)
        if attribute is None or isinstance(attribute, BNode) or payload_of(str(attribute)):
            continue
        said.setdefault(str(attribute), where)

    out = []
    for path in package.files('shapes'):
        if not os.path.isfile(path) or not said:
            continue
        with open(path, encoding='utf-8') as handle:
            found = terms(handle.read())
        for index, term in enumerate(found):
            where = said.get(term.iri)
            if where is None or not index or found[index - 1].iri != str(SH.path):
                continue
            name = term.iri.rsplit('/', 1)[-1].rsplit('#', 1)[-1]
            out.append(SanityFinding(
                file=os.path.abspath(path), line=term.line, severity='warning',
                code='json-never-holds', subject=term.iri,
                message=f'{name} says sh:datatype rdf:JSON {where}. Only a JsonProperty\'s '
                        f'json is an rdf:JSON literal: a JSON object anywhere else is '
                        f'read as nodes, a number or text as an xsd: literal -- so no '
                        f'NGSI-LD data satisfies this. Make it a JsonProperty.'))
            del said[term.iri]
    return out


def _count_checks(package):
    """count-impossible, on the sh:path of the property shape that says it."""
    from rdflib import Graph

    from .cooked.tree import impossible_counts
    from .rdfio import terms

    out = []
    for path in package.files('shapes'):
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding='utf-8') as handle:
                text = handle.read()
            impossible = _impossible(text, lambda: impossible_counts(
                Graph().parse(data=text, format='turtle')))
        except Exception:                          # noqa: BLE001
            continue
        if not impossible:
            continue
        found = terms(text)
        used = set()
        for attribute, least, most in impossible:
            line = next((term.line for index, term in enumerate(found)
                         if term.iri == attribute and index and
                         found[index - 1].iri == str(SH.path) and term.line not in used), 1)
            used.add(line)
            name = attribute.rsplit('/', 1)[-1].rsplit('#', 1)[-1]
            out.append(SanityFinding(
                file=os.path.abspath(path), line=line, severity='error',
                code='count-impossible', subject=attribute,
                message=f'{name} needs at least {least} and at most {most} instances. '
                        f'No data can satisfy that: every entity this shape judges '
                        f'fails, for a reason no data can fix.'))
    return out


# --- multi-instance attributes in the data ---------------------------------------

def _attribute_instances(document):
    """Every NGSI-LD attribute in a document, nested ones included:
    (entity id, attribute path as the editor addresses it, JSON trail of the
    attribute, [instance trail or None-for-bare, instance])."""
    from .expect.vocabulary import RESERVED

    entities = document if isinstance(document, list) else [document]
    lead = [] if not isinstance(document, list) else None

    def walk(entity_id, holder, trail, path):
        for key, value in holder.items():
            if key in RESERVED or key.startswith('@'):
                continue
            listed = isinstance(value, list)
            instances = value if listed else [value]
            if not all(isinstance(i, dict) for i in instances):
                continue
            members = [(trail + [key] + ([position] if listed else []), instance)
                       for position, instance in enumerate(instances)]
            yield entity_id, path + [key], trail + [key], members
            for position, (inner, instance) in enumerate(members):
                yield from walk(entity_id, instance, inner, path + [key, position])

    for position, entity in enumerate(entities):
        if isinstance(entity, dict):
            start = [] if lead is not None else [position]
            yield from walk(str(entity.get('id') or entity.get('@id') or ''), entity,
                            start, [])


def _id_checks(package):
    """id-not-iri: an entity whose id is not an absolute IRI."""
    import json

    from .cooked.examples import DATASET_IRI
    from .cooked.jsonloc import locate
    from .expect.identity import example_files

    out = []
    for source in example_files(package):
        try:
            with open(source, encoding='utf-8') as handle:
                raw = handle.read()
            document = json.loads(raw)
            lines = locate(raw)
        except Exception:                          # noqa: BLE001
            continue
        entities = document if isinstance(document, list) else [document]
        bad = []
        for position, entity in enumerate(entities):
            if not isinstance(entity, dict):
                continue
            identifier = entity.get('id', entity.get('@id'))
            if identifier is None or DATASET_IRI.match(str(identifier).strip()):
                continue
            bad.append((lines.get((position, 'id')) or lines.get((position, '@id')) or
                        lines.get((position,)) or 1, str(identifier)))
        if not bad:
            continue
        # One finding per file: a generator writes every id the same way, and
        # twenty identical errors would bury what else the file has.
        shown = ', '.join(i if len(i) <= 24 else i[:21] + '...' for _, i in bad[:2])
        said = (f'"{bad[0][1]}" is not an IRI' if len(bad) == 1 else
                f'{len(bad)} entity ids in this file are not IRIs ({shown}'
                f'{", ..." if len(bad) > 2 else ""})')
        out.append(SanityFinding(
            file=source, line=bad[0][0], severity='error', code='id-not-iri',
            subject=bad[0][1],
            message=f'{said}. NGSI-LD requires an entity id to be an absolute URI '
                    f'(urn:..., https://...); a relative one is resolved against wherever it '
                    f'is read, so the platform and every tool see a different entity.'))
    return out


def _dataset_checks(package):
    import json

    from .cooked.examples import (DEFAULT_DATASET, dataset_id_problem, dataset_name,
                                  dataset_names)
    from .cooked.jsonloc import locate
    from .expect.identity import example_files

    from .cooked.units import units

    from .ngsild.timestamps import normalised

    names = dataset_names(package)
    known_units = {u['code'] for u in units(package)}
    out = []
    for source in example_files(package):
        try:
            with open(source, encoding='utf-8') as handle:
                raw = handle.read()
            document = json.loads(raw)
            lines = locate(raw)
        except Exception:                          # noqa: BLE001
            continue
        for entity, path, trail, members in _attribute_instances(document):
            name = path[-1].split(':')[-1].rsplit('/', 1)[-1]
            unstamped = {}
            for position, (inner, instance) in enumerate(members):
                fix = {'entity': entity, 'attributePath': path, 'file': source,
                       'index': position}
                at = lines.get(tuple(inner + ['datasetId'])) or \
                    lines.get(tuple(inner)) or lines.get(tuple(trail)) or 1
                dataset = instance.get('datasetId')
                if dataset is not None and str(dataset) == DEFAULT_DATASET:
                    out.append(SanityFinding(
                        file=source, line=at, severity='warning', code='dataset-none',
                        subject=entity,
                        message=f'{entity}: {name} names "@none" as its datasetId. That is '
                                f'the platform\'s name for the default instance; in the data '
                                f'the default instance is the one without a datasetId, and '
                                f'written out "@none" reads as another instance.',
                        fix=dict(fix, old=DEFAULT_DATASET)))
                elif dataset is not None and dataset_id_problem(dataset):
                    out.append(SanityFinding(
                        file=source, line=at, severity='error', code='dataset-not-iri',
                        subject=entity,
                        message=f'{entity}: {name} has datasetId "{dataset}", which is '
                                f'not an IRI. The context reads a datasetId as one, so it '
                                f'silently becomes another id; use e.g. urn:sensor:left.',
                        fix=dict(fix, old=str(dataset))))
                elif dataset is not None and dataset_name(names, str(dataset)) is None:
                    text = str(dataset)
                    cut = max(text.rfind('/'), text.rfind('#'), text.rfind(':'))
                    out.append(SanityFinding(
                        file=source, line=at, severity='warning',
                        code='dataset-unregistered', subject=entity,
                        message=f'{entity}: {name} has datasetId {text}, in no namespace '
                                f'this package registers -- it has no {name}[prefix:name] '
                                f'to be read by. Register its namespace, or change the '
                                f'datasetId to one in a registered namespace.',
                        fix=dict(fix, old=text, namespace=text[:cut + 1])))
                code = instance.get('unitCode')
                if code is not None and str(code) not in known_units:
                    out.append(SanityFinding(
                        file=source, severity='warning', code='unit-unknown', subject=entity,
                        line=lines.get(tuple(inner + ['unitCode'])) or at,
                        message=f'{entity}: {name} says unitCode "{code}", which is neither '
                                f'one of the curated UN/CEFACT codes nor a unit of this '
                                f'package -- a reader cannot tell what it measures. Choose '
                                f'the unit, or add {code} as one of the package\'s own.',
                        fix=dict(fix, datasetId='' if dataset is None else str(dataset),
                                 unit=str(code))))
                stamp = instance.get('observedAt')
                if stamp is not None:
                    written = normalised(stamp)
                    where = lines.get(tuple(inner + ['observedAt'])) or at
                    if written is None:
                        out.append(SanityFinding(
                            file=source, line=where, severity='error',
                            code='observed-at-invalid', subject=entity,
                            message=f'{entity}: {name} says observedAt "{stamp}", which is '
                                    f'no timestamp. The platform reads it as none: this '
                                    f'instance counts as now and supersedes every other of '
                                    f'its datasetId.', fix=dict(fix)))
                    elif written != stamp:
                        out.append(SanityFinding(
                            file=source, line=where, severity='warning',
                            code='observed-at-format', subject=entity,
                            message=f'{entity}: {name} says observedAt "{stamp}" -- '
                                    f'{written} in the kms form (YYYY-MM-DDTHH:mm:ss.SSSZ), '
                                    f'the one in which text order is time order.',
                            fix=dict(fix, observedAt=written)))
                key = (DEFAULT_DATASET if dataset is None else str(dataset),
                       normalised(stamp) or str(stamp) if stamp is not None else None)
                unstamped.setdefault(key, []).append((position, inner))
            for (dataset, stamp), found in unstamped.items():
                for position, inner in found[1:]:
                    at = lines.get(tuple(inner)) or lines.get(tuple(trail)) or 1
                    shown = 'the default instance' if dataset == DEFAULT_DATASET \
                        else f'datasetId {dataset}'
                    when = f'observed at the same {stamp}' if stamp else 'without observedAt'
                    out.append(SanityFinding(
                        file=source, line=at, severity='warning', code='dataset-duplicate',
                        subject=entity,
                        message=f'{entity}: {name} has {len(found)} instances of {shown} '
                                f'{when}. One datasetId is one instance and these are one '
                                f'update written twice: the platform keeps only the last, '
                                f'so a count over them tests what it never sees. Give this '
                                f'one its own datasetId, or a later observedAt if it is a '
                                f'later observation.',
                        fix={'entity': entity, 'attributePath': path, 'file': source,
                             'index': position, 'old': dataset}))
            out += _stamp_findings(source, lines, entity, path, trail, name, members)
    return out


def _stamp_findings(source, lines, entity, path, trail, name, members):
    """observed-at-mixed and observed-at-order, per datasetId of one attribute."""
    from .cooked.examples import DEFAULT_DATASET
    from .ngsild.timestamps import NOW, key, parse

    groups = {}
    for position, (inner, instance) in enumerate(members):
        dataset = instance.get('datasetId')
        groups.setdefault(DEFAULT_DATASET if dataset is None else str(dataset), []).append(
            (position, inner, instance))
    out = []
    for dataset, group in groups.items():
        if len(group) < 2:
            continue
        shown = 'the default instance' if dataset == DEFAULT_DATASET else f'datasetId {dataset}'
        stamped = [g for g in group if parse(g[2].get('observedAt'))]
        # No observedAt at all; one that does not parse is observed-at-invalid's.
        bare = [g for g in group if 'observedAt' not in g[2]]
        if stamped and bare:
            for position, inner, _ in bare:
                out.append(SanityFinding(
                    file=source, line=lines.get(tuple(inner)) or lines.get(tuple(trail)) or 1,
                    severity='warning', code='observed-at-mixed', subject=entity,
                    message=f'{entity}: {name} ({shown}) has observations with a time and '
                            f'this one without. On the platform it takes the time it '
                            f'arrives -- now -- and supersedes them all; validation does '
                            f'the same. Give it its time.',
                    fix={'entity': entity, 'attributePath': path, 'file': source,
                         'index': position}))
        moments = [key(instance) for _, _, instance in group]
        out_of_order = any(later < earlier for earlier, later in zip(moments, moments[1:]))
        if out_of_order and any(m != NOW for m in moments):
            last = group[-1][2].get('observedAt') or 'no time (now)'
            latest = max(group, key=lambda g: key(g[2]))[2].get('observedAt') or 'now'
            out.append(SanityFinding(
                file=source, line=lines.get(tuple(trail)) or 1, severity='warning',
                code='observed-at-order', subject=entity,
                message=f'{entity}: {name} ({shown}) is not in time order. Scorpio and the '
                        f'bridge take the last one in the file ({last}), validation and the '
                        f'attribute view the latest ({latest}): they would disagree. Sort '
                        f'them by time.',
                fix={'entity': entity, 'attributePath': path, 'file': source,
                     'datasetId': '' if dataset == DEFAULT_DATASET else dataset}))
    return out


def _vocabulary_checks(package):
    """Where the NGSI-LD vocabulary comes from, when that needs saying.

    ngsild-unavailable: it did not load (missing file, offline, hash mismatch),
    so no NGSI-LD term is declared. ngsild-unpinned: a remote one without a
    sha256 is whatever the url serves today. ngsild-undeclared: kms.yaml
    names none, so the default applies (said only where a kms.yaml exists
    to name one in).
    """
    from .ngsild.vocabulary import source_for
    from .package.config import locate, path_for

    source = source_for(package.path)
    config = path_for(package.path)
    configured = os.path.isfile(config)
    if configured:
        where, line = os.path.abspath(config), locate(package.path, 'ngsild') or 1
    else:
        where, line = os.path.abspath(package.artifact('knowledge') or config), 1

    def finding(severity, code, message):
        return SanityFinding(file=where, line=line, severity=severity, code=code,
                             subject=source.source, message=message)

    if package.vocabulary_error:
        return [finding('error', 'ngsild-unavailable',
                        f'The NGSI-LD vocabulary did not load, so no NGSI-LD term '
                        f'is declared: {package.vocabulary_error}')]
    if not source.declared:
        if not configured:
            return []           # no kms.yaml to declare it in: ad hoc
        return [finding('information', 'ngsild-undeclared',
                        f'kms.yaml names no NGSI-LD vocabulary; the default '
                        f'applies: {source.source}. Declare `ngsild: {{source: …}}` '
                        f'to choose a local copy or pin the official one.')]
    if source.is_remote and not source.sha256:
        return [finding('warning', 'ngsild-unpinned',
                        f'The NGSI-LD vocabulary {source.source} is not pinned: '
                        f'add its sha256 so the package means the same thing '
                        f'tomorrow.')]
    return []


def sanity(package):
    """Every finding, sorted by file and line. Reads only; writes nothing."""
    declared = _declared(package)
    found = []
    for check in (lambda: _shape_checks(package, declared),
                  lambda: _expectation_checks(package),
                  lambda: _severity_checks(package),
                  lambda: _message_checks(package),
                  lambda: _dataset_checks(package),
                  lambda: _id_checks(package),
                  lambda: _count_checks(package),
                  lambda: _json_checks(package),
                  lambda: _vocabulary_checks(package),
                  lambda: _unused_attributes(package)):
        try:
            found += check()
        except Exception:                          # noqa: BLE001
            continue        # one broken artifact must not hide the others' findings
    return sorted(found, key=lambda f: (f.file, f.line, f.code))
