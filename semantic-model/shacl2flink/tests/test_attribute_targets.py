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
"""SPARQL constraints whose target is an attribute: sh:targetSubjectsOf <sub-attribute>.

The focus nodes are the attributes which carry the sub-attribute, an attribute of an entity as well as a
sub-attribute of one. As in test_sparql_subattributes, what rdflib answers with SHACL's focus nodes, each
mapped to the entity that holds it, is what the SQL answers in SQLite.
"""
import json
import os
import re
import sqlite3
import subprocess
import sys

import pytest
import rdflib

import lib.utils as utils
from lib import shacl_properties_to_sql, shacl_sparql_to_sql, sparql_ladder
from lib.jsonld_numbers import read_jsonld
from lib.sparql_to_sql import translate_sparql

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, 'pyshacl-compare'))
import ifn_functions  # noqa: E402

ifn_functions.install()

EX = 'https://example.org/'
PREFIXES = f'''PREFIX ex: <{EX}>
PREFIX ngsild: <https://uri.etsi.org/ngsi-ld/>
PREFIX ifn: <https://industry-fusion.com/functions/v0.9/>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
'''
CONTEXT = {'@context': [{'ex': {'@id': EX, '@prefix': True},
                         'xsd': {'@id': 'http://www.w3.org/2001/XMLSchema#', '@prefix': True},
                         'ngsi-ld': {'@id': 'https://uri.etsi.org/ngsi-ld/', '@prefix': True},
                         'id': '@id', 'type': '@type', 'value': 'ngsi-ld:hasValue',
                         'object': {'@id': 'ngsi-ld:hasObject', '@type': '@id'},
                         'json': {'@id': 'ngsi-ld:hasJSON', '@type': '@json'},
                         'Property': 'ngsi-ld:Property', 'Relationship': 'ngsi-ld:Relationship',
                         'JsonProperty': 'ngsi-ld:JsonProperty'}]}
TURTLE = f'''@prefix ex: <{EX}> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
'''
SHAPE_PREFIXES = {'sh': rdflib.Namespace('http://www.w3.org/ns/shacl#'),
                  'rdfs': rdflib.Namespace('http://www.w3.org/2000/01/rdf-schema#')}
# what the translation of property shapes reads besides, as create_sql_checks_from_shacl derives it from a context
PROPERTY_PREFIXES = dict(SHAPE_PREFIXES, **{'ngsi-ld': rdflib.Namespace('https://uri.etsi.org/ngsi-ld/'),
                                            'base': rdflib.Namespace('https://example.org/base/'),
                                            'ex': rdflib.Namespace(EX)})
SHAPES = TURTLE + 'ex:MachineShape a sh:NodeShape ; sh:targetClass ex:Machine .\n'
KNOWLEDGE = f'''@prefix ex: <{EX}> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex:Machine a owl:Class .
ex:Pump a owl:Class ; rdfs:subClassOf ex:Machine .
ex:Other a owl:Class .
'''


def prop(value, **subs):
    return dict({'type': 'Property', 'value': value}, **{f'ex:{name}': sub for name, sub in subs.items()})


def range_of(low=None, high=None):
    rng = {key: value for key, value in (('xsd:Low', low), ('xsd:High', high)) if value is not None}
    return {'type': 'JsonProperty', 'json': {'xsd:Body': {'xsd:Range': rng}}}


def entity(number, cls='Machine', **attributes):
    return dict({'id': f'urn:m:{number}', 'type': f'ex:{cls}'},
                **{f'ex:{name}': value for name, value in attributes.items()})


MODEL = [
    # a variable out of its range
    entity(1, temperature=prop(500, range=range_of(0, 400))),
    # in range
    entity(2, temperature=prop(5, range=range_of(0, 400))),
    # the variable of a variable out of its range, the variable in
    entity(3, temperature=prop(5, range=range_of(0, 400), pressure=prop(9, range=range_of(0, 8)))),
    # only the variable of a variable has a range
    entity(4, temperature=prop(5000, pressure=prop(-1, range=range_of(0, 8)))),
    # both out, of an entity of any type -- the target is no class
    entity(5, 'Other', temperature=prop(401, range=range_of(0, 400), pressure=prop(9, range=range_of(0, 8)))),
    # of a subclass, the variable of a variable in
    entity(6, 'Pump', temperature=prop(401, range=range_of(high=400), pressure=prop(1, range=range_of(0, 8)))),
    # no range
    entity(7, temperature=prop(5000)),
    # a relationship with a sub-attribute out of range
    entity(8, hasPart={'type': 'Relationship', 'object': 'urn:m:1', 'ex:level': prop(9, range=range_of(0, 8))}),
    # above 400 at depth 2 without a range, the variable with one in range
    entity(9, temperature=prop(5, range=range_of(0, 400), pressure=prop(900))),
    # above 400 at depth 1 without a range, at depth 2 with one, in range
    entity(10, temperature=prop(5000, pressure=prop(450, range=range_of(0, 1000)))),
    # attributes and sub-attributes, none with a range: no focus node
    entity(11, 'Other', speed=prop(9000, level=prop(9000))),
]
ENTITIES = [f'urn:m:{n}' for n in range(1, len(MODEL) + 1)]

EURANGE = '''?owner ?attribute $this .
    $this ngsild:hasValue ?value .
    $this ex:range [ ngsild:hasJSON ?j ] .
    BIND(xsd:double(?value) AS ?v)
    BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:Low") AS ?low)
    BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:High") AS ?high)
    FILTER(!(BOUND(?low) && BOUND(?high) && ?low > ?high))
    FILTER((BOUND(?low) && ?v < ?low) || (BOUND(?high) && ?v > ?high))
    BIND(CONCAT(STR(?attribute), " not in [", IF(BOUND(?low), STR(?low), "-INF"), ", ",
                IF(BOUND(?high), STR(?high), "INF"), "]") AS ?text)'''


def select(where, projection='$this'):
    return f'{PREFIXES}SELECT {projection} WHERE {{ {where} }}'


@pytest.fixture(scope='module')
def platform(tmp_path_factory):
    """(graph the query is written against, graph it is compiled with, database)."""
    root = str(tmp_path_factory.mktemp('platform'))

    def write(name, text):
        with open(os.path.join(root, name), 'w') as handle:
            handle.write(text)
    write('shacl.ttl', SHAPES)
    write('knowledge.ttl', KNOWLEDGE)
    write('model.jsonld', json.dumps([dict(e, **CONTEXT) for e in MODEL]))
    os.makedirs(os.path.join(root, 'output'))
    for script, args in (('create_rdf_table.py', ['knowledge.ttl']), ('create_core_tables.py', []),
                         ('create_ngsild_tables.py', []),
                         ('create_ngsild_models.py', ['shacl.ttl', 'knowledge.ttl', 'model.jsonld'])):
        subprocess.run([sys.executable, os.path.join(TOOLS, script)] + args, cwd=root, check=True,
                       env=dict(os.environ, PYTHONPATH=TOOLS), capture_output=True)
    database = sqlite3.connect(':memory:')
    database.create_function('REGEXP', 2, lambda pattern, text: text is not None and
                             re.search(pattern, str(text)) is not None)
    for name in ('rdf', 'core', 'ngsild', 'ngsild-models'):
        with open(os.path.join(root, 'output', f'{name}.sqlite')) as handle:
            database.executescript(handle.read())
    written = rdflib.Graph()
    text, base = read_jsonld(os.path.join(root, 'model.jsonld'))
    written.parse(data=text, format='json-ld', publicID=base)
    knowledge = utils.load_graph(os.path.join(root, 'shacl.ttl'), os.path.join(root, 'knowledge.ttl'))
    return written, utils.transitive_closure(knowledge), database, root


def owner_entity(graph, node):
    """The entity that holds an attribute, at any depth."""
    while not isinstance(node, rdflib.URIRef):
        node = next(graph.subjects(None, node))
    return node


def in_sparql(graph, where, projection='$this ?text'):
    """SHACL: every subject of ex:range is a focus node; the solutions are reported for the entity holding it."""
    focus_nodes = set(graph.subjects(rdflib.URIRef(EX + 'range'), None))
    found = set()
    for node in focus_nodes:
        for row in graph.query(select(where, projection), initBindings={'this': node}):
            found.add((str(owner_entity(graph, node)),) + tuple(str(term) for term in row[1:]))
    return sorted(found, key=str)


def in_sql(platform, where, projection='$this ?text'):
    query, focus = shacl_sparql_to_sql.attribute_focus(select(where, projection), EX + 'range')
    sql, _ = translate_sparql(None, None, query, None, platform[1], focus=focus)
    utils.process_sql_dialect(sql, False)                       # what Flink gets is complete, too
    rows = platform[2].execute(utils.process_sql_dialect(sql, True)).fetchall()
    return sorted({(row[0],) + tuple(str(term)[1:-1] for term in row[1:]) for row in rows}, key=str)


def test_the_eurange_rule_at_any_depth(platform):
    expected = in_sparql(platform[0], EURANGE)
    assert in_sql(platform, EURANGE) == expected == [
        ('urn:m:1', EX + 'temperature not in [0.0, 400.0]'),
        ('urn:m:3', EX + 'pressure not in [0.0, 8.0]'),
        ('urn:m:4', EX + 'pressure not in [0.0, 8.0]'),
        ('urn:m:5', EX + 'pressure not in [0.0, 8.0]'),
        ('urn:m:5', EX + 'temperature not in [0.0, 400.0]'),
        ('urn:m:6', EX + 'temperature not in [-INF, 400.0]'),
        ('urn:m:8', EX + 'level not in [0.0, 8.0]')]


def test_without_a_name_for_the_attribute(platform):
    """`?owner ?attribute $this` may be left out: $this is still an attribute with the sub-attribute."""
    where = '$this ngsild:hasValue ?value . $this ex:range [ ngsild:hasJSON ?j ] . ' \
            'BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:High") AS ?high) FILTER(?value > ?high)'
    expected = [(row[0],) for row in in_sparql(platform[0], where, '$this')]
    assert expected == [('urn:m:1',), ('urn:m:3',), ('urn:m:5',), ('urn:m:6',), ('urn:m:8',)]
    assert in_sql(platform, where, '$this') == expected


def test_the_alerts_are_about_the_entities_that_hold_a_focus_node(platform):
    """The whole constraint as the build writes it: an alert for each entity, of any type, that holds an
    attribute with the sub-attribute, ok where nothing is out of range (urn:m:2, urn:m:9, urn:m:10), one text
    that lists every attribute. An entity without such an attribute has no focus node and no result in SHACL,
    and no row: urn:m:7 and urn:m:11 have attributes, none with a range."""
    shacl = os.path.join(platform[3], 'eurange.ttl')
    with open(shacl, 'w') as handle:
        handle.write(TURTLE + f'''ex:EURange a sh:NodeShape ; sh:targetSubjectsOf ex:range ;
    sh:sparql [ a sh:SPARQLConstraint ; sh:message "{{?text}}" ; sh:select """{select(EURANGE, '$this ?text')}""" ] .
''')
    sqlite, (flink, tables, views) = shacl_sparql_to_sql.translate(
        shacl, os.path.join(platform[3], 'knowledge.ttl'), SHAPE_PREFIXES)
    assert len(flink) == 1 and '`type` =' not in flink[0]
    database = platform[2]
    database.executescript('DROP TABLE IF EXISTS alerts_bulk; CREATE TABLE alerts_bulk(resource, event, '
                           'environment, service, severity, customer, `text`, ts, PRIMARY KEY(resource, event));')
    database.executescript(utils.process_sql_dialect(sqlite, True))
    alerts = dict(((r, (s, t)) for r, s, t in database.execute('SELECT resource, severity, `text` FROM alerts_bulk')))
    assert alerts == {
        'urn:m:1': ('warning', EX + 'temperature not in [0.0, 400.0]'),
        'urn:m:2': ('ok', 'All ok'),
        'urn:m:3': ('warning', EX + 'pressure not in [0.0, 8.0]'),
        'urn:m:4': ('warning', EX + 'pressure not in [0.0, 8.0]'),
        'urn:m:5': ('warning', f'{EX}pressure not in [0.0, 8.0]; {EX}temperature not in [0.0, 400.0]'),
        'urn:m:6': ('warning', EX + 'temperature not in [-INF, 400.0]'),
        'urn:m:8': ('warning', EX + 'level not in [0.0, 8.0]'),
        'urn:m:9': ('ok', 'All ok'),
        'urn:m:10': ('ok', 'All ok')}


def test_a_deleted_attribute_is_no_focus_node_though_its_range_row_lives(platform):
    """The attribute of urn:m:2 deleted (a newer version with deleted = true), the row of its sub-attribute
    ex:range left as it was: urn:m:2 holds no focus node and gets no row, not ok."""
    shacl = os.path.join(platform[3], 'eurange-deleted.ttl')
    with open(shacl, 'w') as handle:
        handle.write(TURTLE + RANGE_SHAPE)
    sqlite, _ = shacl_sparql_to_sql.translate(shacl, os.path.join(platform[3], 'knowledge.ttl'), SHAPE_PREFIXES)
    database = sqlite3.connect(':memory:')
    database.create_function('REGEXP', 2, lambda pattern, text: text is not None and
                             re.search(pattern, str(text)) is not None)
    platform[2].backup(database)
    database.execute("INSERT INTO attributes SELECT id, parentId, entityId, name, nodeType, valueType, `type`, "
                     "attributeValue, datasetId, unitCode, lang, 1, synced, '2999-01-01 00:00:00.000', ts "
                     "FROM attributes WHERE entityId = 'urn:m:2' AND name = ? AND parentId IS NULL",
                     (EX + 'temperature',))
    assert database.execute("SELECT COUNT(*) FROM attributes_view WHERE entityId = 'urn:m:2' AND name = ?",
                            (EX + 'range',)).fetchone()[0] == 1
    database.executescript('DROP TABLE IF EXISTS alerts_bulk; CREATE TABLE alerts_bulk(resource, event, '
                           'environment, service, severity, customer, `text`, ts, PRIMARY KEY(resource, event));')
    database.executescript(utils.process_sql_dialect(sqlite, True))
    alerts = {r for (r,) in database.execute('SELECT resource FROM alerts_bulk')}
    assert 'urn:m:2' not in alerts and {'urn:m:1', 'urn:m:9'} <= alerts


@pytest.mark.parametrize('where', [
    '?owner ?attribute $this . $this ngsild:hasValue ?v . FILTER(?v > 400)',
    '$this ngsild:hasValue ?v . FILTER(?v > 400)',
])
def test_only_an_attribute_with_the_sub_attribute_is_a_focus_node(platform, where):
    """The query need not read the sub-attribute: an attribute above 400 without ex:range, at depth 1 (urn:m:4,
    urn:m:7, urn:m:10) or 2 (urn:m:9), is no focus node, in SHACL as in SQL."""
    expected = [(row[0],) for row in in_sparql(platform[0], where, '$this')]
    assert expected == [('urn:m:1',), ('urn:m:10',), ('urn:m:5',), ('urn:m:6',)]
    assert in_sql(platform, where, '$this') == expected


HIGH = '$this ngsild:hasValue ?value . $this ex:range [ ngsild:hasJSON ?j ] . ' \
    'BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:High") AS ?high) FILTER(?value > ?high) '


@pytest.mark.parametrize('where, projection', [
    # $this, ?this and a variable that starts like the compiler's own, in a string, an IRI and a comment
    ('?owner ?attribute $this . ' + HIGH + 'BIND(CONCAT("$this ?this ", STR(?attribute)) AS ?text)', '$this ?text'),
    ("?owner ?attribute $this . " + HIGH + "BIND(CONCAT('''{ $this }''', STR(?attribute)) AS ?text)",
     '$this ?text'),
    ('?owner ?attribute $this . # ?owner ?attribute $this\n' + HIGH +
     'FILTER(?attribute != <urn:x:$this>) BIND(STR(?attribute) AS ?text)', '$this ?text'),
    ('$owner ?attribute $this . ' + HIGH + 'BIND(STR(?attribute) AS ?text)', '$this ?text'),
    ('?owner $attribute ?this . ' + HIGH + 'BIND(STR($attribute) AS ?text)', '?this ?text'),
    ('?owner ?attribute $this . $this ex:range ?focusrange . ?focusrange ngsild:hasJSON ?j . '
     '$this ngsild:hasValue ?value . BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:High") AS ?high) '
     'FILTER(?value > ?high) BIND(STR(?attribute) AS ?text)', '$this ?text'),
])
def test_the_rewrite_reads_only_code(platform, where, projection):
    expected = in_sparql(platform[0], where, projection)
    assert expected and in_sql(platform, where, projection) == expected


def test_a_query_without_the_where_keyword(platform):
    query, focus = shacl_sparql_to_sql.attribute_focus(f'{PREFIXES}SELECT $this {{ {HIGH} }}', EX + 'range')
    sql, _ = translate_sparql(None, None, query, None, platform[1], focus=focus)
    rows = platform[2].execute(utils.process_sql_dialect(sql, True)).fetchall()
    assert sorted({(row[0],) for row in rows}) == [(row[0],) for row in in_sparql(platform[0], HIGH, '$this')]


NESTED = r'\$this is an attribute, which the query may read only in the triple patterns of its top-level group'
SPLIT = r'the triple patterns of \$this .* are split by a BIND, an OPTIONAL or a \{ \} group'
OWNER_ELSEWHERE = r'\?owner holds the attribute \$this and is read elsewhere'


@pytest.mark.parametrize('where, problem', [
    ('?owner ?attribute $this . ?owner ex:other [ ngsild:hasValue ?x ] . $this ngsild:hasValue ?v', OWNER_ELSEWHERE),
    ('?owner ?attribute $this . $owner ex:other [ ngsild:hasValue ?x ] . $this ngsild:hasValue ?v', OWNER_ELSEWHERE),
    ('?owner ?attribute $this ; ex:foo ?z . ' + HIGH, OWNER_ELSEWHERE),
    ('?owner ?attribute $this, ?z . ' + HIGH, OWNER_ELSEWHERE),
    ('?owner ?attribute ?z, $this . ' + HIGH, OWNER_ELSEWHERE),
    ('?owner ?attribute $this . ' + HIGH + 'FILTER EXISTS { ?owner ?n ?z }', OWNER_ELSEWHERE),
    ('?owner ?attribute $this . ?other ?name $this . $this ngsild:hasValue ?v', r'\$this is named twice'),
    ('?owner ex:temperature $this . ' + HIGH, r'must be a variable: a constant name is not supported'),
    ('[] ?attribute $this . ' + HIGH, r'the holder of \$this .* must be a variable'),
    ('?owner ?attribute $this . ?x ?attribute ?y . ' + HIGH, r'\?attribute names the attribute \$this and is read'),
    ('?x $this ?y . ' + HIGH, r'cannot be a predicate'),
    ('$this ex:range [ ngsild:observedAt ?t ] . ' + HIGH,
     r'reads its sub-attribute <https://example.org/range> in two'),
    # the compiler reads the patterns of an attribute in one block: a BIND or a { } group ends it
    ('?owner ?attribute $this . BIND(400 AS ?h) $this ngsild:hasValue ?v . FILTER(?v > ?h)', SPLIT),
    ('$this ngsild:hasValue ?v . BIND(1 AS ?one) $this ex:range [ ngsild:hasJSON ?j ]', SPLIT),
    ('{ ?owner ?attribute $this . } $this ngsild:hasValue ?v', SPLIT),
    ('$this ex:range [ ex:deeper [ ngsild:hasValue ?x ] ]',
     r'reads <https://example.org/deeper> of the sub-attribute <https://example.org/range> of \$this: a sub-attribute '
     r'of a sub-attribute'),
    (HIGH + 'FILTER NOT EXISTS { $this ex:other [ ngsild:hasValue 1 ] }', NESTED + r'\. It reads it in: FILTER'),
    (HIGH + 'FILTER EXISTS { ?o ?n $this }', NESTED + r'\. It reads it in: FILTER'),
    ('?owner ?attribute $this . ' + HIGH + 'OPTIONAL { $this ex:other [ ngsild:observedAt ?t ] }',
     NESTED + r'\. It reads it in: OPTIONAL'),
    (HIGH + 'MINUS { $this ex:other [ ngsild:hasValue ?x ] }', NESTED + r'\. It reads it in: MINUS'),
    (HIGH + '{ SELECT $this WHERE { $this ngsild:hasValue ?w } }', NESTED + r'\. It reads it in: a sub-select'),
    ('{ ' + HIGH + '} UNION { $this ngsild:hasValue ?w }', NESTED + r'\. It reads it in: UNION'),
    (HIGH + 'FILTER(isBlank($this))', NESTED + r'\. It reads it in: FILTER'),
    (HIGH + 'BIND(STR($this) AS ?s)', NESTED + r'\. It reads it in: BIND or a projection expression'),
    ('SELECT', r'does not parse'),
])
def test_what_an_attribute_target_cannot_read(where, problem):
    with pytest.raises(utils.SparqlValidationFailed, match=problem):
        shacl_sparql_to_sql.attribute_focus(select(where), EX + 'range')


@pytest.mark.parametrize('query, kind', [
    (f'{PREFIXES}SELECT $this WHERE {{ {HIGH} }} ORDER BY $this', 'ORDER BY'),
    (f'{PREFIXES}SELECT $this (COUNT(?value) AS ?n) WHERE {{ {HIGH} }} GROUP BY $this', 'GROUP BY'),
    (f'{PREFIXES}SELECT $this (STR($this) AS ?s) WHERE {{ {HIGH} }}', 'BIND or a projection expression'),
])
def test_this_outside_the_where_clause_is_refused_by_its_form(query, kind):
    with pytest.raises(utils.SparqlValidationFailed, match=NESTED + r'\. It reads it in: .*' + re.escape(kind)):
        shacl_sparql_to_sql.attribute_focus(query, EX + 'range')


@pytest.mark.parametrize('where', [
    # the patterns of $this after a BIND, or in a { } group: the compiler's patterns join that block
    'BIND(400 AS ?h) ?owner ?attribute $this . $this ngsild:hasValue ?v . FILTER(?v > ?h)',
    'BIND(400 AS ?h) $this ngsild:hasValue ?v . FILTER(?v > ?h)',
    '{ ?owner ?attribute $this . $this ngsild:hasValue ?v . FILTER(?v > 400) }',
])
def test_the_patterns_of_this_after_a_bind(platform, where):
    expected = [(row[0],) for row in in_sparql(platform[0], where, '$this')]
    assert expected == [('urn:m:1',), ('urn:m:10',), ('urn:m:5',), ('urn:m:6',)]
    assert in_sql(platform, where, '$this') == expected


def test_no_message_names_a_variable_of_the_compiler(platform):
    """Every refusal above names what the author wrote: no ?focus... of the rewrite."""
    for where in ('?owner ?attribute $this . BIND(400 AS ?h) $this ngsild:hasValue ?v . FILTER(?v > ?h)',
                  '{ ?owner ?attribute $this . } $this ngsild:hasValue ?v',
                  '$this ex:range [ ex:deeper [ ngsild:hasValue ?x ] ]'):
        with pytest.raises(utils.SparqlValidationFailed) as err:
            in_sql(platform, where, '$this')
        assert '?focus' not in str(err.value) and 'is no attribute' not in str(err.value), str(err.value)


@pytest.mark.parametrize('extra, said', [
    ('sh:property [ sh:path ngsild:hasValue ; sh:maxInclusive 4 ]', 'sh:property'),
    ('sh:property [ sh:path ex:range ; sh:sparql [ a sh:SPARQLConstraint ; sh:select "SELECT $this WHERE {}" ] ]',
     'sh:property'),
    ('sh:class ex:Machine', 'sh:class'),
])
def test_an_attribute_target_holds_only_node_level_sparql_constraints(platform, extra, said):
    """Anything else of such a shape would be taken by no translation: the build fails by name."""
    shacl = os.path.join(platform[3], 'mixed.ttl')
    with open(shacl, 'w') as handle:
        handle.write(TURTLE + '@prefix ngsild: <https://uri.etsi.org/ngsi-ld/> .\n' +
                     RANGE_SHAPE.replace('sh:targetSubjectsOf ex:range ;', f'sh:targetSubjectsOf ex:range ; {extra} ;'))
    with pytest.raises(utils.UnsupportedShape, match=re.escape(
            f'the node shape <{EX}EURange> has the target sh:targetSubjectsOf and {said}')):
        shacl_properties_to_sql.translate(shacl, os.path.join(platform[3], "knowledge.ttl"), PROPERTY_PREFIXES)


def test_an_attribute_target_with_terms_that_validate_nothing(platform):
    shacl = os.path.join(platform[3], 'labelled.ttl')
    with open(shacl, 'w') as handle:
        handle.write(TURTLE + '@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n'
                     '@prefix dcterms: <http://purl.org/dc/terms/> .\n' + RANGE_SHAPE.replace(
                         'sh:targetSubjectsOf ex:range ;', 'sh:targetSubjectsOf ex:range ; rdfs:label "EURange" ; '
                         'dcterms:source "a spec" ; sh:severity sh:Warning ; sh:deactivated false ;'))
    shacl_properties_to_sql.translate(shacl, os.path.join(platform[3], "knowledge.ttl"), PROPERTY_PREFIXES)
    _, (flink, _, _) = shacl_sparql_to_sql.translate(shacl, os.path.join(platform[3], 'knowledge.ttl'),
                                                     SHAPE_PREFIXES)
    assert len(flink) == 1


@pytest.mark.parametrize('other', [
    'sh:targetClass ex:Machine', 'sh:targetNode <urn:m:1>', 'sh:targetSubjectsOf ex:level',
    'sh:targetObjectsOf ex:hasPart', 'sh:target [ a ex:Anything ]'])
def test_an_attribute_target_is_the_shape_s_only_target(platform, other):
    """Each target is a statement of its own, and two would write one alert of an entity and the shape."""
    shacl = os.path.join(platform[3], 'two-targets.ttl')
    with open(shacl, 'w') as handle:
        handle.write(TURTLE + f'''ex:EURange a sh:NodeShape ; sh:targetSubjectsOf ex:range ; {other} ;
    sh:sparql [ a sh:SPARQLConstraint ; sh:message "{{?text}}" ; sh:select """{select(EURANGE, '$this ?text')}""" ] .
''')
    with pytest.raises(utils.UnsupportedQueries) as err:
        shacl_sparql_to_sql.translate(shacl, os.path.join(platform[3], 'knowledge.ttl'), SHAPE_PREFIXES)
    assert err.value.problems
    for problem in err.value.problems:
        assert 'has the target sh:targetSubjectsOf and other targets' in problem.reason


RANGE_SHAPE = f'''ex:EURange a sh:NodeShape ; sh:targetSubjectsOf ex:range ;
    sh:sparql [ a sh:SPARQLConstraint ; sh:message "{{?text}}" ; sh:select """{select(EURANGE, '$this ?text')}""" ] .
'''


@pytest.mark.parametrize('shapes, knowledge, said', [
    # a property shape of a node shape with a target class has the sub-attribute as its path
    ('ex:MachineShape a sh:NodeShape ; sh:targetClass ex:Machine ; sh:property [ sh:path ex:range ] .\n', '',
     re.escape(f'the shape <{EX}MachineShape> has it as an attribute of an entity '
               f'(sh:property with sh:path <{EX}range>)')),
    # ... of a shape that is a class (an implicit target)
    ('ex:Pump a sh:NodeShape, rdfs:Class ; sh:property [ sh:path ex:range ; sh:minCount 1 ] .\n', '',
     re.escape(f'the shape <{EX}Pump> has it as an attribute of an entity')),
    # the knowledge declares it an attribute of an entity class
    ('', 'ex:range a owl:ObjectProperty ; rdfs:domain ex:Machine .\n',
     re.escape(f'the knowledge declares it an attribute of the entity class <{EX}Machine> (rdfs:domain)')),
])
def test_a_sub_attribute_that_an_entity_may_carry_is_refused(platform, shapes, knowledge, said):
    """pySHACL takes every subject of <s> as a focus node, an entity too; the compiled constraint is about
    attributes. Where the shapes or the knowledge say that an entity may carry <s>, the build fails by name."""
    shacl = os.path.join(platform[3], 'entity-range.ttl')
    with open(shacl, 'w') as handle:
        handle.write(TURTLE + '@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n' + RANGE_SHAPE + shapes)
    know = os.path.join(platform[3], 'entity-range-knowledge.ttl')
    with open(os.path.join(platform[3], 'knowledge.ttl')) as base, open(know, 'w') as handle:
        handle.write(base.read() + knowledge)
    with pytest.raises(utils.UnsupportedQueries) as err:
        shacl_sparql_to_sql.translate(shacl, know, SHAPE_PREFIXES)
    reasons = [problem.reason for problem in err.value.problems if problem.shape == EX + 'EURange']
    assert len(reasons) == 1 and re.search(said, reasons[0]), reasons
    assert f'The shape <{EX}EURange> has the target sh:targetSubjectsOf <{EX}range>' in reasons[0]


def test_a_sub_attribute_of_a_sub_attribute_shape_is_no_entity_attribute(platform):
    """The shapes of a package nest the sub-attribute in the property shape of its attribute: no refusal."""
    shacl = os.path.join(platform[3], 'nested-range.ttl')
    with open(shacl, 'w') as handle:
        handle.write(TURTLE + RANGE_SHAPE + 'ex:MachineShape2 a sh:NodeShape ; sh:targetClass ex:Machine ; '
                     'sh:property [ sh:path ex:temperature ; sh:property [ sh:path ex:range ] ] .\n')
    knowledge = os.path.join(platform[3], 'knowledge.ttl')
    sqlite, (flink, _, _) = shacl_sparql_to_sql.translate(shacl, knowledge, SHAPE_PREFIXES)
    assert len(flink) == 1


def test_the_eurange_rule_with_the_core_knowledge_compiles():
    """The rule of uarules-core with the knowledge of its rule set: opcua:hasEURange has no rdfs:domain and no
    shape makes it an attribute of an entity."""
    core = os.path.join(TOOLS, '..', 'opcua', 'rulesets', 'core')
    sqlite, (flink, _, _) = shacl_sparql_to_sql.translate(
        os.path.join(core, 'shacl', 'eurange.ttl'), os.path.join(core, 'knowledge', 'uarules-core.ttl'),
        SHAPE_PREFIXES)
    assert len(flink) == 1 and 'SPARQLConstraintComponent(EURange)' in flink[0]


def test_the_ladder_refuses_an_attribute_target(platform):
    shacl = os.path.join(platform[3], 'ladder.ttl')
    with open(shacl, 'w') as handle:
        handle.write(TURTLE + f'''ex:EURange a sh:NodeShape ; sh:targetSubjectsOf ex:range ;
    sh:sparql [ a sh:SPARQLConstraint ; sh:message "{{?text}}" ; sh:select """{select(EURANGE, '$this ?text')}""" ] .
''')
    graph = utils.load_graph(shacl, os.path.join(platform[3], 'knowledge.ttl'))
    with pytest.raises(sparql_ladder.UnsupportedQuery, match='sh:targetSubjectsOf') as err:
        sparql_ladder.constraint_rules(graph, SHAPE_PREFIXES, set())
    assert 'classic' in str(err.value)
